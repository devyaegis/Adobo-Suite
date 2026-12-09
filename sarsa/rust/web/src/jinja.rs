//! The original Jinja templates, rendered by minijinja the way Flask renders them: Python's str() for printed
//! values, markupsafe escaping, Flask's `tojson`, and the filters and globals server.py registers.

use minijinja::value::{Kwargs, Rest, ValueKind};
use minijinja::{AutoEscape, Environment, Error, ErrorKind, Output, State, Value};
use sarsa_core::py;
use std::sync::OnceLock;

/// markupsafe.escape
pub fn escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&#34;"),
            '\'' => out.push_str("&#39;"),
            c => out.push(c),
        }
    }
    out
}

/// str(value) as Python prints it (Jinja's {{ }}).
pub fn py_str(v: &Value) -> String {
    match v.kind() {
        ValueKind::Undefined => String::new(),
        ValueKind::None => "None".into(),
        ValueKind::Bool => {
            if v.is_true() {
                "True".into()
            } else {
                "False".into()
            }
        }
        ValueKind::Number => {
            if v.is_integer() {
                v.to_string()
            } else {
                py::float_repr(f64::try_from(v.clone()).unwrap_or(0.0))
            }
        }
        ValueKind::String => v.as_str().unwrap_or("").to_string(),
        ValueKind::Seq | ValueKind::Iterable => {
            let items: Vec<String> = v
                .try_iter()
                .map(|it| it.map(|x| py_repr(&x)).collect())
                .unwrap_or_default();
            format!("[{}]", items.join(", "))
        }
        ValueKind::Map => {
            let mut parts = Vec::new();
            if let Ok(keys) = v.try_iter() {
                for k in keys {
                    let val = v.get_item(&k).unwrap_or_default();
                    parts.push(format!("{}: {}", py_repr(&k), py_repr(&val)));
                }
            }
            format!("{{{}}}", parts.join(", "))
        }
        _ => v.to_string(),
    }
}

fn py_repr(v: &Value) -> String {
    match v.as_str() {
        Some(s) => sarsa_core::py_repr(&serde_json::Value::String(s.to_string())),
        None => py_str(v),
    }
}

fn formatter(out: &mut Output, state: &State, v: &Value) -> Result<(), Error> {
    let s = py_str(v);
    if v.is_safe() || matches!(state.auto_escape(), AutoEscape::None) {
        out.write_str(&s)
            .map_err(|_| Error::from(ErrorKind::WriteFailure))
    } else {
        out.write_str(&escape(&s))
            .map_err(|_| Error::from(ErrorKind::WriteFailure))
    }
}

fn num_of(v: &Value) -> f64 {
    match v.kind() {
        ValueKind::Number => f64::try_from(v.clone()).unwrap_or(0.0),
        ValueKind::Bool => {
            if v.is_true() {
                1.0
            } else {
                0.0
            }
        }
        ValueKind::String => sarsa_core::parse_float(v.as_str().unwrap_or("")).unwrap_or(0.0),
        _ => 0.0,
    }
}

/// fmt_minutes: 75 -> "1h 15m", 60 -> "1h", 5 -> "5m".
pub fn fmt_minutes(m: f64) -> String {
    let m = py::round_int(m);
    let (h, mm) = (m.div_euclid(60), m.rem_euclid(60));
    if h != 0 {
        if mm != 0 {
            format!("{h}h {mm:02}m")
        } else {
            format!("{h}h")
        }
    } else {
        format!("{mm}m")
    }
}

/// fmt_num: whole numbers with thousands separators, else one decimal.
pub fn fmt_num(n: f64) -> String {
    if n >= 10.0 || n == n.trunc() {
        py::commas(&py::fixed(n, 0))
    } else {
        py::fixed(n, 1)
    }
}

/// os.path.basename(str(ref).rstrip("/\\")) or str(ref)
pub fn base(r: &str) -> String {
    let t = r.trim_end_matches(['/', '\\']);
    let b = t.rsplit(['/', '\\']).next().unwrap_or("");
    let b = if cfg!(windows) {
        b
    } else {
        t.rsplit('/').next().unwrap_or("")
    };
    if b.is_empty() {
        r.to_string()
    } else {
        b.to_string()
    }
}

/// Flask's tojson: sorted keys, ASCII, then <, >, & and ' as \u escapes.
pub fn tojson(v: &Value) -> String {
    let j: serde_json::Value = serde_json::to_value(v).unwrap_or(serde_json::Value::Null);
    py::dumps(&j, &py::FLASK_TOJSON)
        .replace('<', "\\u003c")
        .replace('>', "\\u003e")
        .replace('&', "\\u0026")
        .replace('\'', "\\u0027")
}

/// Jinja's urlencode for a string: quote(s, safe="/").
pub fn urlencode(s: &str) -> String {
    sarsa_core::graph::quote(s, "/")
}

fn round_filter(v: Value, precision: Option<i32>) -> Result<Value, Error> {
    if v.is_integer() || v.kind() == ValueKind::Bool {
        return Ok(v);
    }
    match v.kind() {
        ValueKind::Number => Ok(Value::from(py::round_to(
            f64::try_from(v).unwrap_or(0.0),
            precision.unwrap_or(0),
        ))),
        _ => Err(Error::new(
            ErrorKind::InvalidOperation,
            "cannot round value",
        )),
    }
}

/// '{:,}'.format(n) and the pycompat methods.
fn unknown_method(
    state: &State,
    value: &Value,
    method: &str,
    args: &[Value],
) -> Result<Value, Error> {
    if method == "format" && value.as_str() == Some("{:,}") && args.len() == 1 {
        return Ok(Value::from(py::commas(&py_str(&args[0]))));
    }
    minijinja_contrib::pycompat::unknown_method_callback(state, value, method, args)
}

pub const MOODS: [&str; 5] = ["Drained", "Tired", "Neutral", "Focused", "Energized"];

pub fn dial() -> serde_json::Value {
    let mut out = Vec::new();
    for (i, name) in MOODS.iter().enumerate() {
        let deg = -120 + 60 * i as i64;
        let a = (deg as f64).to_radians();
        let r1 = |x: f64| py::fnum(py::round_to(x, 1));
        out.push(serde_json::json!({"m": i + 1, "name": name, "deg": deg,
            "tx": r1(105.0 + 92.0 * a.sin()), "ty": r1(105.0 - 92.0 * a.cos()),
            "kx": r1(105.0 + 64.0 * a.sin()), "ky": r1(105.0 - 64.0 * a.cos())}));
    }
    serde_json::Value::Array(out)
}

pub const APP_NAMES: [(&str, &str); 8] = [
    ("sarsa", "Sarsa"),
    ("kulo", "Kulo"),
    ("hain", "Hain"),
    ("gisa", "Gisa"),
    ("git", "Git commits"),
    ("isip", "Sarsa"),
    ("pagbabasa", "Kulo"),
    ("sulat", "Hain"),
];

pub fn app_name(a: &str) -> String {
    APP_NAMES
        .iter()
        .find(|(k, _)| *k == a)
        .map(|(_, v)| v.to_string())
        .unwrap_or_else(|| a.to_string())
}

/// describe(e): one line for an event.
pub fn describe(e: &Value) -> String {
    let get = |k: &str| e.get_attr(k).unwrap_or_default();
    let s = |k: &str| {
        let v = get(k);
        if v.is_true() {
            py_str(&v)
        } else {
            String::new()
        }
    };
    let kind = py_str(&get("kind"));
    let a_val = get("amount");
    let a = if a_val.is_true() { num_of(&a_val) } else { 0.0 };
    let (note, r) = (s("note"), s("ref"));
    match kind.as_str() {
        "log" => {
            format!("Studied for {}", fmt_minutes(a))
                + &if note.is_empty() {
                    String::new()
                } else {
                    format!(": {note}")
                }
        }
        "lesson" => format!("Completed “{note}”"),
        "quiz" => format!("Quiz on “{note}”: {}%", py::round_int(a * 100.0)),
        "read" => format!("Read {} pages of {}", fmt_num(a), base(&r)),
        "highlight" => format!(
            "Made {} highlight{} in {}",
            fmt_num(a),
            if a != 1.0 { "s" } else { "" },
            base(&r)
        ),
        "write" => format!("Wrote {} words in {}", fmt_num(a), base(&r)),
        "source-note" => {
            format!("Source note for {}", base(&r))
                + &if note.is_empty() {
                    String::new()
                } else {
                    format!(" ({note})")
                }
        }
        "commit" => note,
        _ => {
            if note.is_empty() {
                kind
            } else {
                note
            }
        }
    }
}

/// ago(day, today)
pub fn ago(day: &str, today: chrono::NaiveDate) -> String {
    if day.is_empty() {
        return "no activity yet".into();
    }
    let Some(d) = sarsa_core::contrib::date(day) else {
        return format!("on {day}");
    };
    let n = (today - d).num_days();
    if n <= 0 {
        "today".into()
    } else if n == 1 {
        "yesterday".into()
    } else if n < 30 {
        format!("{n} days ago")
    } else {
        format!("on {day}")
    }
}

static NAME: OnceLock<String> = OnceLock::new();

/// git config --global user.name, else "You".
pub fn user_name() -> String {
    let n = NAME.get_or_init(|| {
        std::process::Command::new("git")
            .args(["config", "--global", "user.name"])
            .output()
            .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
            .unwrap_or_default()
    });
    if n.is_empty() {
        "You".into()
    } else {
        n.clone()
    }
}

pub fn templates_dir() -> std::path::PathBuf {
    crate::sarsa_dir().join("sarsa").join("templates")
}

pub fn env() -> &'static Environment<'static> {
    static ENV: OnceLock<Environment<'static>> = OnceLock::new();
    ENV.get_or_init(build_env)
}

fn build_env() -> Environment<'static> {
    let mut env = Environment::new();
    // Jinja turns every line ending into "\n" before parsing
    let dir = templates_dir();
    env.set_loader(move |name: &str| -> Result<Option<String>, Error> {
        if name.split(['/', '\\']).any(|p| p == "..") {
            return Ok(None);
        }
        match std::fs::read_to_string(dir.join(name)) {
            Ok(t) => Ok(Some(t.replace("\r\n", "\n").replace('\r', "\n"))),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => {
                Err(Error::new(ErrorKind::InvalidOperation, "cannot load template").with_source(e))
            }
        }
    });
    env.set_formatter(formatter);
    env.set_unknown_method_callback(unknown_method);
    env.set_keep_trailing_newline(false);
    env.add_filter("minutes", |v: Value| fmt_minutes(num_of(&v)));
    env.add_filter("num", |v: Value| fmt_num(num_of(&v)));
    env.add_filter("md", |v: Value| {
        Value::from_safe_string(crate::md::render(&py_str(&v)))
    });
    env.add_filter("base", |v: Value| base(&py_str(&v)));
    env.add_filter("round", round_filter);
    env.add_filter("tojson", |v: Value| Value::from_safe_string(tojson(&v)));
    env.add_filter("forceescape", |v: Value| {
        Value::from_safe_string(escape(&py_str(&v)))
    });
    env.add_filter("urlencode", |v: Value| urlencode(&py_str(&v)));
    let kinds: serde_json::Map<String, serde_json::Value> = sarsa_core::contrib::KIND_LABEL
        .iter()
        .map(|(k, v)| (k.to_string(), (*v).into()))
        .collect();
    env.add_global("KIND_LABEL", Value::from_serialize(&kinds));
    let apps: serde_json::Map<String, serde_json::Value> = APP_NAMES
        .iter()
        .map(|(k, v)| (k.to_string(), (*v).into()))
        .collect();
    env.add_global("APP_NAMES", Value::from_serialize(&apps));
    env.add_global("MOODS", Value::from_serialize(MOODS));
    env.add_global("DIAL", Value::from_serialize(dial()));
    env.add_function("describe", |e: Value| describe(&e));
    env.add_function("user_name", user_name);
    env.add_function("ago", |day: Value, today: Value| {
        let t = sarsa_core::contrib::date(&py_str(&today)).unwrap_or_default();
        ago(&py_str(&day), t)
    });
    env.add_function("raw_curriculum", |s: Value| {
        let slug = py_str(&s.get_attr("slug").unwrap_or_default());
        sarsa_core::store::load_skill(&slug)
            .map(|sk| sarsa_core::store::strip_ids(&sarsa_core::store::read_curriculum(&sk)))
            .unwrap_or_default()
    });
    env.add_function(
        "url_for",
        |endpoint: String, kw: Kwargs| -> Result<String, Error> {
            if endpoint == "static" {
                let f: String = kw.get("filename")?;
                return Ok(format!("/static/{f}"));
            }
            Err(Error::new(
                ErrorKind::InvalidOperation,
                format!("url_for({endpoint})"),
            ))
        },
    );
    env.add_function("range", |args: Rest<i64>| -> Vec<i64> {
        match args.as_slice() {
            [n] => (0..*n).collect(),
            [a, b] => (*a..*b).collect(),
            _ => vec![],
        }
    });
    env
}
