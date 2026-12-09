//! Gisa, the local AI (Ollama), inside Sarsa: curricula, quizzes, weekly reviews and plans from a page (port of ai.py).

use regex::Regex;
use sarsa_core::py;
use serde_json::{json, Map, Value};
use std::sync::LazyLock;

/// Not a message: what ai.py raises past its AIError handling (the route then answers 500, as Flask does).
pub const UNCAUGHT: &str = "\u{0}uncaught";

pub type AiResult<T> = Result<T, String>;

fn host() -> String {
    let h = std::env::var("OLLAMA_HOST").unwrap_or_else(|_| "http://127.0.0.1:11434".into());
    let h = h.trim_end_matches('/').to_string();
    if h.starts_with("http") {
        h
    } else {
        format!("http://{h}")
    }
}

fn model() -> String {
    std::env::var("SARSA_MODEL").unwrap_or_else(|_| "llama3.2".into())
}

const TEACHER: &str = "You are Gisa, a patient, rigorous tutor inside a personal learning app. Be concrete and brief. Never invent sources: only cite readings you were given.";

fn describe_error(e: ureq::Error) -> String {
    match e {
        ureq::Error::Status(404, _) => format!("The model isn't downloaded yet. Run:  ollama pull {}", model()),
        ureq::Error::Status(code, _) => format!("Ollama answered with an error ({code})."),
        ureq::Error::Transport(_) => format!("Gisa (Ollama) isn't running. Install it from https://ollama.com, then run:  ollama pull {}", model()),
    }
}

pub fn chat(
    prompt: &str,
    timeout: u64,
    fmt: Option<&str>,
    num_ctx: i64,
    max_tokens: i64,
) -> AiResult<String> {
    let mut opts = Map::new();
    opts.insert("temperature".into(), json!(0.3));
    if num_ctx != 0 {
        opts.insert("num_ctx".into(), json!(num_ctx));
    }
    if max_tokens != 0 {
        opts.insert("num_predict".into(), json!(max_tokens));
    }
    let mut body = json!({"model": model(), "stream": false, "options": opts, "keep_alive": "15m",
        "messages": [{"role": "system", "content": TEACHER}, {"role": "user", "content": prompt}]});
    if let Some(f) = fmt {
        body["format"] = json!(f);
    }
    let r = ureq::post(&format!("{}/api/chat", host()))
        .timeout(std::time::Duration::from_secs(timeout))
        .set("Content-Type", "application/json")
        .send_string(&py::dumps(
            &body,
            &py::Dumps {
                ensure_ascii: true,
                sort_keys: false,
                item_sep: ", ",
                key_sep: ": ",
            },
        ))
        .map_err(describe_error)?;
    let v: Value = r.into_json().map_err(|e| e.to_string())?;
    Ok(py::strip(
        v.get("message")
            .and_then(|m| m.get("content"))
            .and_then(Value::as_str)
            .unwrap_or(""),
    )
    .to_string())
}

/// Load the model in the background while a link is still being read.
pub fn warm() {
    let body = json!({"model": model(), "prompt": "", "keep_alive": "15m", "options": {"num_ctx": PLAN_CTX}});
    let url = format!("{}/api/generate", host());
    std::thread::spawn(move || {
        let _ = ureq::post(&url)
            .timeout(std::time::Duration::from_secs(120))
            .send_json(body);
    });
}

static FENCE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"```(?:json)?").unwrap());

/// The first JSON value in a reply.
fn first_json(text: &str) -> Option<Value> {
    let text = FENCE.replace_all(text, "").to_string();
    for (o, c) in [('{', '}'), ('[', ']')] {
        if let (Some(i), Some(j)) = (text.find(o), text.rfind(c)) {
            if j > i {
                if let Ok(v) = serde_json::from_str(&text[i..=j]) {
                    return Some(v);
                }
            }
        }
    }
    None
}

static H2: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^#{2,3}\s+\S").unwrap());
static H2P: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^#{2,3}\s+").unwrap());
static ITEM: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^([-*]|\d+[.)])\s+(\[[ xX]\]\s+)?\S").unwrap());
static ITEMP: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^([-*]|\d+[.)])\s+(\[[ xX]\]\s+)?").unwrap());
static MINS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\(~\s*\d").unwrap());
static BLANKS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\n{3,}").unwrap());
static WS: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\s+").unwrap());

fn token_hex3() -> String {
    let n = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.subsec_nanos())
        .unwrap_or(0);
    let mut x = n ^ 0x9e37_79b9u32.wrapping_mul(std::process::id());
    x ^= x << 13;
    x ^= x >> 17;
    format!("{:06x}", x & 0xff_ffff)
}

/// Keep only "## Module" headings and "- [ ] Lesson (~Nm)" lines (plus short notes).
pub fn clean_curriculum(text: &str, title: &str) -> AiResult<String> {
    let mut out: Vec<String> = vec![format!("# {title}: curriculum"), String::new()];
    for raw in py::splitlines(text) {
        let line = py::rstrip(&raw).to_string();
        let s = py::strip(&line).to_string();
        if H2.is_match(&s) {
            out.push(String::new());
            out.push(format!(
                "## {}",
                py::strip_chars(&H2P.replace(&s, ""), "*: ")
            ));
        } else if ITEM.is_match(&s) && !(line.starts_with("    ") || line.starts_with('\t')) {
            let mut item = ITEMP.replace(&s, "").replace("**", "");
            if !MINS.is_match(&item) {
                item.push_str(" (~45m)");
            }
            out.push(format!("- [ ] {item} ^l-{}", token_hex3()));
        } else if !s.is_empty()
            && out.len() > 2
            && out.last().map(|l| l.starts_with("- [ ]")).unwrap_or(false)
            && s.chars().count() < 300
        {
            out.push(format!("  {}", s.trim_start_matches(['-', '*', ' '])));
        }
    }
    let text = py::strip(&out.join("\n")).to_string() + "\n";
    let text = BLANKS.replace_all(&text, "\n\n").to_string();
    if !text.contains("- [ ]") {
        return Err(
            "Gisa's draft had no lessons in it. Try again, or write a few lessons yourself.".into(),
        );
    }
    Ok(text)
}

/// f"{hours:g}"
fn g(x: f64) -> String {
    py::format_g(x)
}

pub fn draft_curriculum(
    title: &str,
    goal: &str,
    level: &str,
    hours: f64,
    sources: &[String],
    done: &[String],
) -> AiResult<String> {
    let src = sources
        .iter()
        .take(25)
        .map(|s| format!("- {s}"))
        .collect::<Vec<_>>()
        .join("\n");
    let src = if src.is_empty() {
        "(none yet)".into()
    } else {
        src
    };
    let known = done
        .iter()
        .take(40)
        .map(|d| format!("- {d}"))
        .collect::<Vec<_>>()
        .join("\n");
    let known = if known.is_empty() {
        "(nothing yet)".into()
    } else {
        known
    };
    let goal = if goal.is_empty() {
        format!("become solid in {title}")
    } else {
        goal.to_string()
    };
    let prompt = format!(
        "Design a curriculum for learning: {title}\nGoal: {goal}\nCurrent level: {level}. Time available: about {} hours per week.\nReadings the learner already has (use them where they fit, by exact title):\n{src}\nAlready completed (don't repeat):\n{known}\n\nWrite 4 to 7 modules that build on each other. Under each, 3 to 6 small lessons someone can finish in one sitting.\nFormat exactly like this, nothing else:\n## Module title\n- [ ] Lesson title: what to do, concretely (~45m)\n  Reading: <title from the list above, only if relevant>\nEnd each module with a practice or project lesson.",
        g(hours)
    );
    clean_curriculum(&chat(&prompt, 240, None, 0, 0)?, title)
}

pub const PLAN_CTX: i64 = 8192;

fn clean_list(v: Option<&Value>, limit: usize) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for x in v.and_then(Value::as_array).cloned().unwrap_or_default() {
        let raw = match &x {
            Value::Object(m) => m.get("title").map(sarsa_core::py_str).unwrap_or_default(),
            other => sarsa_core::py_str(other),
        };
        let x = py::strip_chars(&WS.replace_all(&raw, " "), " -*•.").to_string();
        if !x.is_empty()
            && x.chars().count() <= 80
            && !out.iter().any(|o| o.to_lowercase() == x.to_lowercase())
        {
            out.push(x);
        }
    }
    out.truncate(limit);
    out
}

fn trunc(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

pub fn plan_from_page(page_title: &str, url: &str, text: &str, role: &str) -> AiResult<Value> {
    let prompt = format!(
        "A learner saved this web page or video because it recommends how beginners should learn something.\nPage: {} ({})\n{}\n--- page text (or the video's description and what it says) ---\n{}\n--- end ---\n\nRead what the page or video (and any commenters) recommend most, then reply as JSON:\n{{\"skill\": \"the main skill to learn, a short name like SQL or Excel\",\n  \"goal\": \"one sentence: what the learner will be able to do\",\n  \"role\": \"the job the page is about, like Data analyst, or empty if none\",\n  \"key_skills\": [\"other skills or tools the page itself says are needed, one to three words each, not sentences\"],\n  \"modules\": [{{\"title\": \"module name\",\n               \"lessons\": [{{\"title\": \"a concrete step\",\n                            \"resource\": \"exact name of a book, course, site or tool the page recommends, or empty\"}}]}}]}}\nUse only what the page recommends; never invent resources or skills. Each lesson is a concrete step to study or practise\n(never a caption or greeting copied from the video). Give each resource the page names its own lesson, in the order\nthe page or video presents them; reels often list their resources as text on screen.\n3 to 6 modules that build on each other, 2 to 6 lessons each, ending with a small project.",
        if page_title.is_empty() { "(untitled)" } else { page_title },
        if url.is_empty() { "pasted text" } else { url },
        if role.is_empty() { String::new() } else { format!("The learner is working toward becoming: {role}") },
        trunc(text, 14000)
    );
    let data = first_json(&chat(&prompt, 420, Some("json"), PLAN_CTX, 1200)?);
    let Some(Value::Object(data)) = data else {
        return Err(
            "Gisa couldn't read a plan out of that page. Try again, or paste the most useful part."
                .into(),
        );
    };
    let sv = |k: &str| {
        data.get(k)
            .filter(|v| sarsa_core::truthy(v))
            .map(sarsa_core::py_str)
            .unwrap_or_default()
    };
    let mut skill = trunc(py::strip(&WS.replace_all(&sv("skill"), " ")), 80);
    if skill.is_empty() {
        skill = trunc(
            if page_title.is_empty() {
                "New skill"
            } else {
                page_title
            },
            80,
        );
    }
    let mut lines: Vec<String> = Vec::new();
    for m in data
        .get("modules")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default()
    {
        let Value::Object(m) = m else { continue };
        let mt = m.get("title").map(sarsa_core::py_str).unwrap_or_default();
        if py::strip(&mt).is_empty() {
            continue;
        }
        lines.push(format!("## {}", py::strip(&mt)));
        for lsn in m
            .get("lessons")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default()
        {
            let lsn = match lsn {
                Value::String(s) => {
                    let (step, res) = s.split_once('|').unwrap_or((&s, ""));
                    json!({"title": step, "resource": res})
                }
                other => other,
            };
            let Value::Object(lsn) = lsn else { continue };
            let lt = lsn.get("title").map(sarsa_core::py_str).unwrap_or_default();
            if py::strip(&lt).is_empty() {
                continue;
            }
            let mins = {
                let raw = lsn
                    .get("minutes")
                    .filter(|v| sarsa_core::truthy(v))
                    .cloned()
                    .unwrap_or(json!(45));
                match sarsa_core::py_float(Some(&raw)) {
                    Some(f) if f.is_finite() => (f.trunc() as i64).clamp(5, 480),
                    _ => 45,
                }
            };
            lines.push(format!("- [ ] {} (~{mins}m)", py::strip(&lt)));
            let res = lsn
                .get("resource")
                .filter(|v| sarsa_core::truthy(v))
                .map(sarsa_core::py_str)
                .unwrap_or_default();
            let res = py::strip(&res).to_string();
            if !res.is_empty()
                && !["empty", "none", "n/a", "leave out if none"]
                    .contains(&res.to_lowercase().trim_matches(['(', ')']))
            {
                lines.push(format!("  Resource: {res}"));
            }
        }
        lines.push(String::new());
    }
    let mut role_out = trunc(py::strip(&WS.replace_all(&sv("role"), " ")), 80);
    if ["empty", "none", "n/a", "null"].contains(&role_out.to_lowercase().as_str()) {
        role_out.clear();
    }
    let key_skills: Vec<String> = clean_list(data.get("key_skills"), 12)
        .into_iter()
        .filter(|k| k.to_lowercase() != skill.to_lowercase())
        .collect();
    let curriculum = clean_curriculum(&lines.join("\n"), &skill)?;
    Ok(
        json!({"skill": skill, "goal": trunc(py::strip(&sv("goal")), 240), "role": if role.is_empty() { role_out } else { role.to_string() },
              "key_skills": key_skills, "curriculum": curriculum}),
    )
}

pub fn make_quiz(skill: &str, lesson: &str, context: &str, n: usize) -> AiResult<Vec<String>> {
    let ctx = trunc(context, 6000);
    let prompt = format!(
        "Skill: {skill}\nLesson: {lesson}\nMaterial the learner studied (may be empty):\n{}\n\nWrite {n} short-answer questions that check real understanding of this lesson (explain, apply, compare;\nnot trivia). Reply as JSON: {{\"questions\": [\"...\", \"...\"]}}",
        if ctx.is_empty() { "(none)".to_string() } else { ctx }
    );
    let data = first_json(&chat(&prompt, 240, Some("json"), 0, 0)?);
    let qs = match &data {
        Some(Value::Object(m)) => m.get("questions").cloned(),
        Some(Value::Array(a)) => Some(Value::Array(a.clone())),
        _ => None,
    };
    let qs = qs.filter(sarsa_core::truthy);
    let Some(qs) = qs else {
        return Err("Gisa couldn't write a quiz this time. Try again.".into());
    };
    let list: Vec<Value> = match qs {
        Value::Array(a) => a,
        Value::String(s) => s.chars().map(|c| Value::String(c.to_string())).collect(),
        Value::Object(m) => m.keys().map(|k| Value::String(k.clone())).collect(),
        other => vec![other],
    };
    Ok(list
        .iter()
        .map(|q| py::strip(&sarsa_core::py_str(q)).to_string())
        .filter(|q| !q.is_empty())
        .take(n)
        .collect())
}

pub fn grade_quiz(
    skill: &str,
    lesson: &str,
    questions: &[String],
    answers: &[String],
    context: &str,
) -> AiResult<Value> {
    let qa = questions
        .iter()
        .zip(answers)
        .enumerate()
        .map(|(i, (q, a))| {
            format!(
                "Q{}: {q}\nA{}: {}",
                i + 1,
                i + 1,
                if a.is_empty() { "(no answer)" } else { a }
            )
        })
        .collect::<Vec<_>>()
        .join("\n");
    let ctx = trunc(context, 5000);
    let prompt = format!(
        "Skill: {skill}. Lesson: {lesson}.\nReference material (may be empty):\n{}\n\nGrade each answer from 0 to 2 (0 wrong or missing, 1 partly right, 2 right and well explained) and give one\nsentence of feedback each, then one sentence on what to review next.\n{qa}\n\nReply as JSON: {{\"grades\": [{{\"score\": 0, \"feedback\": \"...\"}}], \"next\": \"...\"}}",
        if ctx.is_empty() { "(none)".to_string() } else { ctx }
    );
    let data = first_json(&chat(&prompt, 240, Some("json"), 0, 0)?);
    let grades = match &data {
        Some(Value::Object(m)) => m
            .get("grades")
            .and_then(Value::as_array)
            .cloned()
            .filter(|g| !g.is_empty()),
        _ => None,
    };
    let Some(grades) = grades else {
        return Err("Gisa couldn't grade this attempt. Your answers are kept; try again.".into());
    };
    let mut items = Vec::new();
    for i in 0..questions.len() {
        let g = grades
            .get(i)
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default();
        let mut sc = match sarsa_core::py_float(Some(g.get("score").unwrap_or(&json!(0)))) {
            // int(float("inf")) is an OverflowError, which ai.py does not catch
            Some(f) if f.is_infinite() => return Err(UNCAUGHT.into()),
            Some(f) if f.is_finite() => (f.trunc() as i64).clamp(0, 2),
            _ => 0,
        };
        if py::strip(answers.get(i).map(String::as_str).unwrap_or("")).is_empty() {
            sc = 0;
        }
        let fb = g
            .get("feedback")
            .map(sarsa_core::py_str)
            .unwrap_or_default();
        items.push(json!({"score": sc, "feedback": py::strip(&fb)}));
    }
    let total: i64 = items.iter().map(|x| x["score"].as_i64().unwrap_or(0)).sum();
    let score = total as f64 / (2 * items.len().max(1)) as f64;
    let next = data
        .as_ref()
        .and_then(|d| d.get("next"))
        .map(sarsa_core::py_str)
        .unwrap_or_default();
    Ok(
        json!({"grades": items, "score": py::fnum(py::round_to(score, 2)), "next": py::strip(&next)}),
    )
}

pub fn weekly_review(stats: &str) -> AiResult<String> {
    let prompt = format!(
        "Here is one learner's week in numbers:\n{stats}\n\nWrite a short weekly review in Markdown with three sections:\n### What went well\n### What slipped\n### Next week\nBe specific to the numbers (name skills and lessons). Under \"Next week\", list exactly three lessons to do,\nchosen from the \"next up\" lessons given. Under 200 words."
    );
    chat(&prompt, 240, None, 0, 0)
}
