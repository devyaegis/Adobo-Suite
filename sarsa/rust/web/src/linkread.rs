//! Read a web page (a roadmap, a "how do I start learning X" thread, a course list) as plain text for Gisa
//! (port of sarsa/linkread.py).
//!
//! Headings and list items keep a Markdown marker so the model can see the page's structure. Reddit threads are read
//! through their JSON (the HTML is mostly script), with the most upvoted comments first: that's where the advice is.
//!
//! The page is read by a small tokenizer that behaves like Python's `html.parser.HTMLParser` fed once and never
//! closed (what linkread.py does): start/end tags with lowercased names, data with character references converted,
//! comments, declarations and processing instructions skipped, script/style read as raw text.

use regex::Regex;
use sarsa_core::py;
use serde_json::Value;
use std::io::Read;
use std::sync::OnceLock;
use std::time::Duration;

const UA: &str = "Sarsa/1.0 (personal learning app)";
const MAX_BYTES: usize = 3_000_000;
const TIMEOUT_S: u64 = 25;
const SKIP: &[&str] = &[
    "script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form", "button",
    "iframe", "template",
];
const BLOCK: &[&str] = &[
    "p",
    "div",
    "section",
    "article",
    "main",
    "li",
    "tr",
    "br",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "pre",
    "dd",
    "dt",
    "table",
    "ul",
    "ol",
];

macro_rules! re {
    ($p:expr) => {{
        static R: OnceLock<Regex> = OnceLock::new();
        R.get_or_init(|| Regex::new($p).expect("constant regex"))
    }};
}

// ------------------------------------------------------------------ the page as text
#[derive(Default)]
struct Text {
    out: String,
    skip: usize,
    title: String,
    in_title: bool,
}

impl Text {
    fn starttag(&mut self, tag: &str) {
        if SKIP.contains(&tag) {
            self.skip += 1;
        } else if tag == "title" {
            self.in_title = true;
        } else if self.skip == 0 && BLOCK.contains(&tag) {
            self.out.push('\n');
            if let Some(level) = tag.strip_prefix('h').and_then(|d| d.parse::<usize>().ok()) {
                self.out.push_str(&"#".repeat((level + 1).min(4)));
                self.out.push(' ');
            } else if tag == "li" {
                self.out.push_str("- ");
            }
        }
    }

    fn endtag(&mut self, tag: &str) {
        if SKIP.contains(&tag) {
            self.skip = self.skip.saturating_sub(1);
        } else if tag == "title" {
            self.in_title = false;
        } else if self.skip == 0 && BLOCK.contains(&tag) {
            self.out.push('\n');
        }
    }

    fn data(&mut self, data: &str) {
        if self.in_title {
            self.title.push_str(data);
        } else if self.skip == 0 {
            self.out.push_str(data);
        }
    }
}

/// (title, text) of an HTML page.
pub fn html_to_text(page: &str) -> (String, String) {
    let mut p = Text::default();
    Parser {
        s: page,
        cdata: None,
    }
    .feed(&mut p);
    let lines: Vec<String> = py::splitlines(&p.out)
        .iter()
        .map(|ln| py::strip(&re!("[ \t\u{a0}]+").replace_all(ln, " ")).to_string())
        .collect();
    let text = lines
        .iter()
        .filter(|ln| !ln.is_empty() && !["-", "#", "##", "###", "####"].contains(&ln.as_str()))
        .map(String::as_str)
        .collect::<Vec<_>>()
        .join("\n");
    let title = py::strip(&collapse_space(&p.title)).to_string();
    (
        title,
        re!(r"\n{3,}").replace_all(&text, "\n\n").into_owned(),
    )
}

/// re.sub(r"\s+", " ", s) with Python's idea of whitespace.
fn collapse_space(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    let mut in_space = false;
    for c in s.chars() {
        if py::is_space(c) {
            if !in_space {
                out.push(' ');
            }
            in_space = true;
        } else {
            out.push(c);
            in_space = false;
        }
    }
    out
}

// ------------------------------------------------------------------ HTMLParser
fn ch(s: &str, i: usize) -> Option<char> {
    s.get(i..).and_then(|r| r.chars().next())
}

fn prev_ch(s: &str, i: usize) -> Option<char> {
    s.get(..i).and_then(|r| r.chars().next_back())
}

fn ws(c: char) -> bool {
    py::is_space(c)
}

fn skip_ws(s: &str, mut i: usize) -> usize {
    while let Some(c) = ch(s, i) {
        if !ws(c) {
            break;
        }
        i += c.len_utf8();
    }
    i
}

/// `(?:\s|/(?!>))*`
fn skip_ws_slash(s: &str, mut i: usize) -> usize {
    while let Some(c) = ch(s, i) {
        if ws(c) || (c == '/' && !s[i + 1..].starts_with('>')) {
            i += c.len_utf8();
        } else {
            break;
        }
    }
    i
}

/// `[a-zA-Z][^\t\n\r\f />\x00]*` at i: the end of the name, or None.
fn tag_name(s: &str, i: usize) -> Option<usize> {
    if !s.as_bytes().get(i).is_some_and(|b| b.is_ascii_alphabetic()) {
        return None;
    }
    let mut j = i + 1;
    while let Some(c) = ch(s, j) {
        if matches!(c, '\t' | '\n' | '\r' | '\x0c' | ' ' | '/' | '>' | '\0') {
            break;
        }
        j += c.len_utf8();
    }
    Some(j)
}

/// `[^>\s]*`
fn bare_value(s: &str, mut i: usize) -> usize {
    while let Some(c) = ch(s, i) {
        if c == '>' || ws(c) {
            break;
        }
        i += c.len_utf8();
    }
    i
}

/// `\s*=+\s*('[^']*'|"[^"]*"|(?!['"])[^>\s]*)` at i, with the regex engine's backtracking order.
fn attr_value(s: &str, i: usize) -> Option<usize> {
    let a = skip_ws(s, i);
    let mut eq_end = a;
    while s.as_bytes().get(eq_end) == Some(&b'=') {
        eq_end += 1;
    }
    if eq_end == a {
        return None;
    }
    let b = skip_ws(s, eq_end);
    match ch(s, b) {
        Some(q @ ('\'' | '"')) => {
            if let Some(p) = s[b + 1..].find(q) {
                return Some(b + 1 + p + 1);
            }
        }
        _ => return Some(bare_value(s, b)),
    }
    // an unclosed quote: give back one space, or one '='
    if b > eq_end {
        return prev_ch(s, b).map(|c| b - c.len_utf8());
    }
    if eq_end - a >= 2 {
        return Some(bare_value(s, eq_end - 1));
    }
    None
}

/// One attribute: `(?<=['"\s/])[^\s/>][^\s/=>]*(VALUE)?(?:\s|/(?!>))*`
fn attribute(s: &str, i: usize) -> Option<usize> {
    let pc = prev_ch(s, i)?;
    if !(pc == '\'' || pc == '"' || pc == '/' || ws(pc)) {
        return None;
    }
    let c = ch(s, i)?;
    if ws(c) || c == '/' || c == '>' {
        return None;
    }
    let mut j = i + c.len_utf8();
    while let Some(c) = ch(s, j) {
        if ws(c) || matches!(c, '/' | '=' | '>') {
            break;
        }
        j += c.len_utf8();
    }
    if let Some(e) = attr_value(s, j) {
        j = e;
    }
    Some(skip_ws_slash(s, j))
}

/// `</\s*NAME\s*>` searched from i, NAME compared the way Python's re.IGNORECASE does.
fn find_cdata_end(s: &str, from: usize, name: &str) -> Option<usize> {
    fn fold(c: char) -> char {
        match c {
            '\u{130}' | '\u{131}' => 'i',
            '\u{17f}' => 's',
            '\u{212a}' => 'k',
            c => c.to_ascii_lowercase(),
        }
    }
    let mut at = from;
    while let Some(p) = s[at..].find("</") {
        let start = at + p;
        let mut j = skip_ws(s, start + 2);
        let mut ok = true;
        for want in name.chars() {
            match ch(s, j) {
                Some(c) if fold(c) == want => j += c.len_utf8(),
                _ => {
                    ok = false;
                    break;
                }
            }
        }
        if ok && ch(s, skip_ws(s, j)) == Some('>') {
            return Some(start);
        }
        at = start + 2;
    }
    None
}

struct Parser<'a> {
    s: &'a str,
    cdata: Option<String>,
}

impl Parser<'_> {
    /// HTMLParser.feed(page) without close(): an unfinished construct at the end is left unread. Python raises on a
    /// few malformed `<![...` sections; here reading just stops there.
    fn feed(&mut self, h: &mut Text) {
        let s = self.s;
        let n = s.len();
        let mut i = 0;
        while i < n {
            let j = match &self.cdata {
                None => match s[i..].find('<') {
                    Some(p) => i + p,
                    None => {
                        // a character reference may be cut in half at the end: Python waits for more text
                        let lo = s.char_indices().rev().nth(33).map_or(0, |(b, _)| b).max(i);
                        if let Some(amp) = s[lo..].rfind('&') {
                            if !s[lo + amp..].chars().any(|c| ws(c) || c == ';') {
                                break;
                            }
                        }
                        n
                    }
                },
                Some(name) => match find_cdata_end(s, i, name) {
                    Some(p) => p,
                    None => break,
                },
            };
            if i < j {
                if self.cdata.is_none() {
                    h.data(&unescape(&s[i..j]));
                } else {
                    h.data(&s[i..j]);
                }
            }
            i = j;
            if i == n {
                break;
            }
            let rest = &s[i..];
            let k = if rest
                .as_bytes()
                .get(1)
                .is_some_and(|b| b.is_ascii_alphabetic())
            {
                self.parse_starttag(i, h)
            } else if rest.starts_with("</") {
                self.parse_endtag(i, h)
            } else if rest.starts_with("<!--") {
                parse_comment(s, i)
            } else if rest.starts_with("<?") {
                s[i + 2..].find('>').map(|p| i + 2 + p + 1)
            } else if rest.starts_with("<!") {
                parse_html_declaration(s, i)
            } else if i + 1 < n {
                h.data("<");
                Some(i + 1)
            } else {
                None
            };
            match k {
                Some(k) => i = k,
                None => break,
            }
        }
    }

    fn check_for_whole_start_tag(&self, i: usize) -> Option<usize> {
        let s = self.s;
        let mut j = tag_name(s, i + 1)?;
        while let Some(c) = ch(s, j) {
            if ws(c) || c == '/' {
                j += c.len_utf8();
            } else {
                break;
            }
        }
        while let Some(e) = attribute(s, j) {
            j = e;
        }
        j = skip_ws(s, j);
        match ch(s, j) {
            Some('>') => Some(j + 1),
            Some('/') => s[j..].starts_with("/>").then_some(j + 2),
            None => None,
            Some(c) if c.is_ascii_alphabetic() || c == '=' => None,
            Some(_) => Some(if j > i { j } else { i + 1 }),
        }
    }

    fn parse_starttag(&mut self, i: usize, h: &mut Text) -> Option<usize> {
        let s = self.s;
        let endpos = self.check_for_whole_start_tag(i)?;
        let name_end = tag_name(s, i + 1)?;
        let tag = s[i + 1..name_end].to_lowercase();
        let mut k = skip_ws_slash(s, name_end);
        while k < endpos {
            match attribute(s, k) {
                Some(e) => k = e,
                None => break,
            }
        }
        let end = if k <= endpos {
            py::strip(&s[k..endpos])
        } else {
            ""
        };
        if end != ">" && end != "/>" {
            h.data(&s[i..endpos]);
            return Some(endpos);
        }
        h.starttag(&tag);
        if end.ends_with("/>") {
            h.endtag(&tag);
        } else if tag == "script" || tag == "style" {
            self.cdata = Some(tag);
        }
        Some(endpos)
    }

    fn parse_endtag(&mut self, i: usize, h: &mut Text) -> Option<usize> {
        let s = self.s;
        let gtpos = i + 1 + s[i + 1..].find('>')? + 1;
        // endtagfind: </\s*([a-zA-Z][-.a-zA-Z0-9:_]*)\s*>
        let found = {
            let a = skip_ws(s, i + 2);
            let b = s.as_bytes();
            if b.get(a).is_some_and(|c| c.is_ascii_alphabetic()) {
                let mut e = a + 1;
                while b.get(e).is_some_and(|c| {
                    c.is_ascii_alphanumeric() || matches!(c, b'-' | b'.' | b':' | b'_')
                }) {
                    e += 1;
                }
                (ch(s, skip_ws(s, e)) == Some('>')).then(|| s[a..e].to_lowercase())
            } else {
                None
            }
        };
        let Some(elem) = found else {
            if self.cdata.is_some() {
                h.data(&s[i..gtpos]);
                return Some(gtpos);
            }
            let Some(name_end) = tag_name(s, i + 2) else {
                if s[i..].starts_with("</>") {
                    return Some(i + 3);
                }
                return s[i + 2..].find('>').map(|p| i + 2 + p + 1);
            };
            let tagname = s[i + 2..name_end].to_lowercase();
            let after = skip_ws_slash(s, name_end);
            h.endtag(&tagname);
            return Some(s[after..].find('>').map_or(gtpos, |p| after + p + 1));
        };
        if let Some(c) = &self.cdata {
            if &elem != c {
                h.data(&s[i..gtpos]);
                return Some(gtpos);
            }
        }
        h.endtag(&elem);
        self.cdata = None;
        Some(gtpos)
    }
}

/// `<!--` ... `--\s*>`
fn parse_comment(s: &str, i: usize) -> Option<usize> {
    let mut at = i + 4;
    while let Some(p) = s.get(at..)?.find("--") {
        let j = skip_ws(s, at + p + 2);
        if ch(s, j) == Some('>') {
            return Some(j + 1);
        }
        at += p + 1;
    }
    None
}

fn parse_html_declaration(s: &str, i: usize) -> Option<usize> {
    let b = s.as_bytes();
    if s[i..].starts_with("<!--") {
        parse_comment(s, i)
    } else if s[i..].starts_with("<![") {
        parse_marked_section(s, i)
    } else if b.len() >= i + 9 && b[i..i + 9].eq_ignore_ascii_case(b"<!doctype") {
        s[i + 9..].find('>').map(|p| i + 9 + p + 1)
    } else {
        s[i + 2..].find('>').map(|p| i + 2 + p + 1)
    }
}

/// `<![CDATA[...]]>` and Microsoft Office's `<![if ...]>`. Python raises on any other keyword; reading stops there.
fn parse_marked_section(s: &str, i: usize) -> Option<usize> {
    let b = s.as_bytes();
    let start = i + 3;
    if !b.get(start).is_some_and(|c| c.is_ascii_alphabetic()) {
        return None;
    }
    let mut e = start + 1;
    while b
        .get(e)
        .is_some_and(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_' | b'.'))
    {
        e += 1;
    }
    if skip_ws(s, e) == s.len() {
        return None;
    }
    let name = s[start..e].to_ascii_lowercase();
    let double = match name.as_str() {
        "temp" | "cdata" | "ignore" | "include" | "rcdata" => true,
        "if" | "else" | "endif" => false,
        _ => return None,
    };
    let mut at = start;
    while let Some(p) = s[at..].find(']') {
        let mut j = skip_ws(s, at + p + 1);
        if double {
            if ch(s, j) != Some(']') {
                at += p + 1;
                continue;
            }
            j = skip_ws(s, j + 1);
        }
        if ch(s, j) == Some('>') {
            return Some(j + 1);
        }
        at += p + 1;
    }
    None
}

// ------------------------------------------------------------------ html.unescape
/// Python's html.unescape: numeric references and every HTML5 named one (with the legacy forms that need no ';').
pub fn unescape(s: &str) -> String {
    if !s.contains('&') {
        return s.to_string();
    }
    re!(r"&(#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\x0c <&#;]{1,32};?)")
        .replace_all(s, |c: &regex::Captures| replace_charref(&c[1]))
        .into_owned()
}

fn entity(name: &str) -> Option<&'static str> {
    let t = crate::pytables::HTML5;
    t.binary_search_by(|(k, _)| (*k).cmp(name))
        .ok()
        .map(|i| t[i].1)
}

fn replace_charref(s: &str) -> String {
    if let Some(num) = s.strip_prefix('#') {
        let (digits, radix) = match num.strip_prefix(['x', 'X']) {
            Some(hex) => (hex, 16),
            None => (num, 10),
        };
        let mut n: u64 = 0;
        for d in digits.trim_end_matches(';').chars() {
            n = n
                .saturating_mul(radix)
                .saturating_add(d.to_digit(radix as u32).unwrap_or(0) as u64);
        }
        if let Some((_, c)) = INVALID_CHARREFS.iter().find(|(k, _)| *k as u64 == n) {
            return c.to_string();
        }
        if (0xD800..=0xDFFF).contains(&n) || n > 0x10FFFF {
            return "\u{FFFD}".into();
        }
        let n = n as u32;
        if matches!(n, 0x1..=0x8 | 0xb | 0xe..=0x1f | 0x7f..=0x9f | 0xfdd0..=0xfdef)
            || (n & 0xfffe) == 0xfffe
        {
            return String::new();
        }
        return char::from_u32(n).map_or_else(|| "\u{FFFD}".into(), |c| c.to_string());
    }
    if let Some(v) = entity(s) {
        return v.to_string();
    }
    let cuts: Vec<usize> = s.char_indices().map(|(b, _)| b).collect();
    for x in (2..cuts.len()).rev() {
        if let Some(v) = entity(&s[..cuts[x]]) {
            return format!("{v}{}", &s[cuts[x]..]);
        }
    }
    format!("&{s}")
}

// ------------------------------------------------------------------ urlparse
pub(crate) struct Url {
    pub scheme: String,
    pub netloc: String,
    pub path: String,
}

const USES_PARAMS: &[&str] = &[
    "", "ftp", "hdl", "prospero", "http", "imap", "https", "shttp", "rtsp", "rtsps", "rtspu",
    "sip", "sips", "mms", "sftp", "tel",
];

/// urllib.parse.urlparse (scheme, netloc, path). Err where Python raises ValueError (unbalanced IPv6 brackets).
pub(crate) fn urlparse(url: &str) -> Result<Url, ()> {
    let url: String = url
        .trim_start_matches(|c: char| c <= ' ')
        .chars()
        .filter(|c| !matches!(c, '\t' | '\r' | '\n'))
        .collect();
    let mut rest = url.as_str();
    let mut scheme = String::new();
    if let Some(i) = rest.find(':') {
        let head = &rest[..i];
        if i > 0
            && head.as_bytes()[0].is_ascii_alphabetic()
            && head
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'+' | b'-' | b'.'))
        {
            scheme = head.to_ascii_lowercase();
            rest = &rest[i + 1..];
        }
    }
    let mut netloc = String::new();
    if let Some(r) = rest.strip_prefix("//") {
        let delim = r.find(['/', '?', '#']).unwrap_or(r.len());
        netloc = r[..delim].to_string();
        rest = &r[delim..];
        if netloc.contains('[') != netloc.contains(']') {
            return Err(());
        }
    }
    let rest = rest.split('#').next().unwrap_or("");
    let mut path = rest.split('?').next().unwrap_or("").to_string();
    if USES_PARAMS.contains(&scheme.as_str()) && path.contains(';') {
        let from = path.rfind('/').unwrap_or(0);
        if let Some(p) = path[from..].find(';') {
            path.truncate(from + p);
        }
    }
    Ok(Url {
        scheme,
        netloc,
        path,
    })
}

impl Url {
    /// urlparse(...).hostname
    pub fn hostname(&self) -> Option<String> {
        let hostinfo = self
            .netloc
            .rsplit_once('@')
            .map_or(self.netloc.as_str(), |(_, h)| h);
        let host = match hostinfo.split_once('[') {
            Some((_, bracketed)) => bracketed.split(']').next().unwrap_or(""),
            None => hostinfo.split(':').next().unwrap_or(""),
        };
        if host.is_empty() {
            return None;
        }
        Some(match host.split_once('%') {
            Some((h, zone)) => format!("{}%{zone}", h.to_lowercase()),
            None => host.to_lowercase(),
        })
    }
}

// ------------------------------------------------------------------ fetching
fn get(url: &str, timeout: u64) -> Result<(Vec<u8>, String), String> {
    let t = Duration::from_secs(timeout);
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(t)
        .timeout_read(t)
        .timeout_write(t)
        .build();
    let open_err =
        || "Couldn't open that link. Check it, or paste the page's text instead.".to_string();
    let resp = match agent
        .get(url)
        .set("User-Agent", UA)
        .set("Accept", "text/html,application/json,text/plain")
        .call()
    {
        Ok(r) => r,
        Err(ureq::Error::Status(code, _)) => {
            return Err(format!(
                "The site answered with an error ({code}). Paste the page's text instead."
            ))
        }
        Err(_) => return Err(open_err()),
    };
    let ctype = resp.header("Content-Type").unwrap_or("").to_string();
    let mut data = Vec::new();
    resp.into_reader()
        .take(MAX_BYTES as u64 + 1)
        .read_to_end(&mut data)
        .map_err(|_| open_err())?;
    data.truncate(MAX_BYTES);
    Ok((data, ctype))
}

/// bytes.decode(charset or "utf-8", errors="replace"), falling back to UTF-8 when Python has no such codec.
fn decode(data: &[u8], ctype: &str) -> String {
    let name = re!(r"charset=([\w-]+)")
        .captures(ctype)
        .map(|c| c[1].to_string());
    crate::pycodecs::decode(data, name.as_deref().unwrap_or("utf-8"))
}

/// str(value) for a JSON value, as an f-string shows it.
fn py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".into(),
        Value::Bool(b) => (if *b { "True" } else { "False" }).into(),
        Value::Number(n) => py::number_repr(n),
        other => other.to_string(),
    }
}

fn reddit(url: &str, timeout: u64) -> Result<(String, String), String> {
    let thread_err = || "Couldn't read that Reddit thread. Paste its text instead.".to_string();
    let u = urlparse(url).map_err(|_| thread_err())?;
    let mut path = u.path.trim_end_matches('/').to_string() + "/.json";
    if !path.starts_with('/') {
        path.insert(0, '/');
    }
    let (data, _) = get(
        &format!("https://www.reddit.com{path}?limit=200&sort=top"),
        timeout,
    )?;
    let listing: Value = serde_json::from_slice(
        data.strip_prefix(b"\xef\xbb\xbf".as_slice())
            .unwrap_or(&data),
    )
    .map_err(|_| thread_err())?;
    let post = listing
        .get(0)
        .and_then(|l| l.get("data"))
        .and_then(|d| d.get("children"))
        .and_then(|c| c.get(0))
        .and_then(|c| c.get("data"))
        .filter(|p| p.is_object())
        .ok_or_else(thread_err)?;
    let title = post.get("title").map_or_else(String::new, py_str);
    let selftext = post.get("selftext").and_then(Value::as_str).unwrap_or("");
    let mut out = vec![
        format!("# {title}"),
        unescape(selftext),
        String::new(),
        "## Top comments".into(),
    ];

    /// Err where Python's walk raises (and the caller stops reading comments).
    fn walk(children: &Value, depth: usize, out: &mut Vec<String>) -> Result<(), ()> {
        let list = children.as_array().ok_or(())?;
        let mut picked: Vec<(f64, &Value)> = Vec::new();
        for c in list {
            let c = c.as_object().ok_or(())?;
            if c.get("kind").and_then(Value::as_str) != Some("t1") {
                continue;
            }
            let d = c.get("data").filter(|d| d.is_object()).ok_or(())?;
            let score = match d.get("score") {
                None => 0.0,
                Some(Value::Number(n)) => n.as_f64().ok_or(())?,
                Some(Value::Bool(b)) => f64::from(u8::from(*b)),
                Some(_) => return Err(()),
            };
            picked.push((-score, d));
        }
        picked.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal));
        for (_, d) in picked {
            let body = match d.get("body") {
                None => String::new(),
                Some(Value::String(s)) => py::strip(&unescape(s)).to_string(),
                Some(_) => return Err(()),
            };
            if !body.is_empty() && body != "[deleted]" && body != "[removed]" {
                let score = d.get("score").map_or_else(|| "0".to_string(), py_str);
                let indent = format!("\n  {}", "  ".repeat(depth));
                out.push(format!("- ({score} points) ") + &body.replace('\n', &indent));
            }
            if let Some(replies) = d.get("replies").filter(|r| r.is_object()) {
                if depth < 2 {
                    let data = replies.get("data").filter(|d| d.is_object()).ok_or(())?;
                    match data.get("children") {
                        None => {}
                        Some(ch) => walk(ch, depth + 1, out)?,
                    }
                }
            }
        }
        Ok(())
    }

    if let Some(children) = listing
        .get(1)
        .and_then(|l| l.get("data"))
        .and_then(|d| d.get("children"))
    {
        let _ = walk(children, 0, &mut out);
    }
    Ok((title, out.join("\n")))
}

/// (title, text) of the page at url. Err holds a message you can show.
pub fn fetch(url: &str) -> Result<(String, String), String> {
    let timeout = TIMEOUT_S;
    let mut url = py::strip(url).to_string();
    if !re!(r"(?i)^https?://").is_match(&url) {
        url = format!("https://{url}");
    }
    let not_link = || "That doesn't look like a web link.".to_string();
    let u = urlparse(&url).map_err(|_| not_link())?;
    if !(u.scheme == "http" || u.scheme == "https") || u.netloc.is_empty() {
        return Err(not_link());
    }
    let host = u.hostname().unwrap_or_default();
    if (host == "reddit.com" || host.ends_with(".reddit.com") || host == "redd.it")
        && u.path.contains("/comments/")
    {
        return reddit(&url, timeout);
    }
    let (data, ctype) = get(&url, timeout)?;
    if ctype.contains("pdf") || data.starts_with(b"%PDF-") {
        return Err(
            "That link is a PDF. Add it to a skill's Workspace and analyse it with Gisa instead."
                .into(),
        );
    }
    let text = decode(&data, &ctype);
    let head: String = text.chars().take(2000).collect();
    let (title, body) = if ctype.contains("html") || head.to_lowercase().contains("<html") {
        html_to_text(&text)
    } else {
        (String::new(), text)
    };
    if body.split(py::is_space).filter(|w| !w.is_empty()).count() < 40 {
        return Err(
            "That page had almost no text Sarsa could read (it may need a browser to load). \
                    Paste the page's text instead."
                .into(),
        );
    }
    Ok((title, body))
}

// ------------------------------------------------------------------ tables (from Python's html module)
const INVALID_CHARREFS: &[(u32, char)] = &[
    (0x0, '\u{fffd}'),
    (0xd, '\u{d}'),
    (0x80, '\u{20ac}'),
    (0x81, '\u{81}'),
    (0x82, '\u{201a}'),
    (0x83, '\u{192}'),
    (0x84, '\u{201e}'),
    (0x85, '\u{2026}'),
    (0x86, '\u{2020}'),
    (0x87, '\u{2021}'),
    (0x88, '\u{2c6}'),
    (0x89, '\u{2030}'),
    (0x8a, '\u{160}'),
    (0x8b, '\u{2039}'),
    (0x8c, '\u{152}'),
    (0x8d, '\u{8d}'),
    (0x8e, '\u{17d}'),
    (0x8f, '\u{8f}'),
    (0x90, '\u{90}'),
    (0x91, '\u{2018}'),
    (0x92, '\u{2019}'),
    (0x93, '\u{201c}'),
    (0x94, '\u{201d}'),
    (0x95, '\u{2022}'),
    (0x96, '\u{2013}'),
    (0x97, '\u{2014}'),
    (0x98, '\u{2dc}'),
    (0x99, '\u{2122}'),
    (0x9a, '\u{161}'),
    (0x9b, '\u{203a}'),
    (0x9c, '\u{153}'),
    (0x9d, '\u{9d}'),
    (0x9e, '\u{17e}'),
    (0x9f, '\u{178}'),
];

#[cfg(test)]
mod tests {
    use super::*;

    // Expected values come from running sarsa/linkread.py on the same input.
    #[test]
    fn page_text() {
        let page = "<html><head><title>  My\n Page &amp; Co </title><style>p{}</style></head><body><nav>menu</nav>\
                    <h1>Hello</h1><p>One&nbsp;two &copy 2024 &#169; &#x41;&hellip;</p><ul><li>First</li><li>Second<br/>line</li>\
                    </ul><script>if (a<b) {document.write(\"<p>x</p>\")}</script><h3>Deep</h3><div>tail &amp</div></body></html>";
        assert_eq!(
            html_to_text(page),
            ("My Page & Co".into(), "## Hello\nOne two \u{a9} 2024 \u{a9} A\u{2026}\n- First\n- Second\nline\n#### Deep\ntail &".into())
        );
    }

    #[test]
    fn markup_and_references() {
        let page = "<p>a<!-- c --> b <!DOCTYPE x> c <?pi?> d<![CDATA[z]]>e</p><p>x < y</p><a href=\"x>y\">link</a>\
                    <p>&notit; &ampx &#0; &#128; &#xD800; &#1;z</p><p>end &am";
        assert_eq!(
            html_to_text(page),
            (
                String::new(),
                "a b c de\nx < y\nlink\n\u{ac}it; &x \u{fffd} \u{20ac} \u{fffd} z".into()
            )
        );
        assert_eq!(
            html_to_text("<p>keep</p><!-- never closed <p>lost</p>"),
            (String::new(), "keep".into())
        );
        let page = "<li>-</li><h2></h2><div  class='a' data-x=1 / >t</div><SCRIPT>x</script >after</P><p\0>q";
        assert_eq!(
            html_to_text(page),
            (String::new(), "- -\nt\nafter\n<p\0>q".into())
        );
    }

    #[test]
    fn links() {
        let u =
            urlparse("https://user@WWW.Reddit.com:443/r/x/comments/abc/t;p?q=1#f").expect("parses");
        assert_eq!(
            (u.scheme.as_str(), u.path.as_str()),
            ("https", "/r/x/comments/abc/t")
        );
        assert_eq!(u.hostname().as_deref(), Some("www.reddit.com"));
        assert!(urlparse("https://[::1/x").is_err());
    }
}
