//! Python behaviour the port has to reproduce exactly: str.splitlines/strip, float repr, round(),
//! json.dumps with its separators, os.path helpers.

use serde_json::Value;
use std::path::{Path, PathBuf};

/// Python's str.isspace for one character.
pub fn is_space(c: char) -> bool {
    matches!(
        c,
        ' ' | '\t' | '\n' | '\r' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\x1f' | '\u{85}'
    ) || (c as u32 > 127 && c.is_whitespace())
}

pub fn strip(s: &str) -> &str {
    s.trim_matches(is_space)
}

pub fn rstrip(s: &str) -> &str {
    s.trim_end_matches(is_space)
}

pub fn lstrip(s: &str) -> &str {
    s.trim_start_matches(is_space)
}

/// str.strip(chars)
pub fn strip_chars<'a>(s: &'a str, chars: &str) -> &'a str {
    s.trim_matches(|c| chars.contains(c))
}

/// str.splitlines(): splits on \n, \r, \r\n, \v, \f, \x1c-\x1e, \x85, \u2028, \u2029; no trailing empty line.
pub fn splitlines(s: &str) -> Vec<String> {
    let mut out = Vec::new();
    let mut cur = String::new();
    let mut it = s.chars().peekable();
    while let Some(c) = it.next() {
        match c {
            '\r' => {
                if it.peek() == Some(&'\n') {
                    it.next();
                }
                out.push(std::mem::take(&mut cur));
            }
            '\n' | '\x0b' | '\x0c' | '\x1c' | '\x1d' | '\x1e' | '\u{85}' | '\u{2028}'
            | '\u{2029}' => {
                out.push(std::mem::take(&mut cur));
            }
            _ => cur.push(c),
        }
    }
    if !cur.is_empty() {
        out.push(cur);
    }
    out
}

/// Python's repr(float) / str(float).
pub fn float_repr(f: f64) -> String {
    if f.is_nan() {
        return "nan".into();
    }
    if f.is_infinite() {
        return if f > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if f == 0.0 {
        return if f.is_sign_negative() {
            "-0.0".into()
        } else {
            "0.0".into()
        };
    }
    // shortest round-trip digits and exponent, from Rust's {:e}; of the strings that short, repr picks the one
    // closest to the value, which is the value correctly rounded to that many digits whenever that round-trips
    let mut e = format!("{:e}", f);
    let n = e
        .split('e')
        .next()
        .unwrap_or("")
        .bytes()
        .filter(u8::is_ascii_digit)
        .count();
    let closest = format!("{:.*e}", n.saturating_sub(1), f);
    if closest.parse::<f64>() == Ok(f) {
        e = closest;
    }
    let (mant, exp) = e.split_once('e').unwrap_or((&e, "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    let neg = mant.starts_with('-');
    let digits: String = mant.chars().filter(|c| c.is_ascii_digit()).collect();
    let sign = if neg { "-" } else { "" };
    if (-4..16).contains(&exp) {
        let n = digits.len() as i32;
        let s = if exp >= 0 {
            if n <= exp + 1 {
                format!("{}{}.0", digits, "0".repeat((exp + 1 - n) as usize))
            } else {
                format!(
                    "{}.{}",
                    &digits[..(exp + 1) as usize],
                    &digits[(exp + 1) as usize..]
                )
            }
        } else {
            format!("0.{}{}", "0".repeat((-exp - 1) as usize), digits)
        };
        format!("{sign}{s}")
    } else {
        let m = if digits.len() > 1 {
            format!("{}.{}", &digits[..1], &digits[1..])
        } else {
            digits.clone()
        };
        format!(
            "{sign}{m}e{}{:02}",
            if exp < 0 { "-" } else { "+" },
            exp.abs()
        )
    }
}

/// f"{x:g}": six significant digits, trailing zeros dropped, exponent form below 1e-4 and from 1e6.
pub fn format_g(x: f64) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    if x == 0.0 {
        return if x.is_sign_negative() { "-0" } else { "0" }.into();
    }
    let e = format!("{:.5e}", x);
    let (mant, exp) = e.split_once('e').unwrap_or((&e, "0"));
    let exp: i32 = exp.parse().unwrap_or(0);
    let trim = |s: String| -> String {
        if s.contains('.') {
            s.trim_end_matches('0').trim_end_matches('.').to_string()
        } else {
            s
        }
    };
    if (-4..6).contains(&exp) {
        trim(format!("{:.*}", (5 - exp) as usize, x))
    } else {
        format!(
            "{}e{}{:02}",
            trim(mant.to_string()),
            if exp < 0 { "-" } else { "+" },
            exp.abs()
        )
    }
}

/// Python's round(x, nd) for floats (correctly rounded, ties to even on the exact value).
pub fn round_to(x: f64, nd: i32) -> f64 {
    if !x.is_finite() {
        return x;
    }
    if nd >= 0 {
        format!("{:.*}", nd as usize, x).parse().unwrap_or(x)
    } else {
        let p = 10f64.powi(-nd);
        (x / p).round_ties_even() * p
    }
}

/// Python's round(x) -> int.
pub fn round_int(x: f64) -> i64 {
    x.round_ties_even() as i64
}

/// f"{x:.{nd}f}"
pub fn fixed(x: f64, nd: usize) -> String {
    if x.is_nan() {
        return "nan".into();
    }
    if x.is_infinite() {
        return if x > 0.0 { "inf".into() } else { "-inf".into() };
    }
    format!("{:.*}", nd, x)
}

/// Thousands separators for a string of digits with an optional sign and fraction: f"{x:,}".
pub fn commas(s: &str) -> String {
    let (sign, rest) = if let Some(r) = s.strip_prefix('-') {
        ("-", r)
    } else {
        ("", s)
    };
    let (int, frac) = match rest.find('.') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, ""),
    };
    let mut out = String::new();
    for (i, c) in int.chars().enumerate() {
        if i > 0 && (int.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    format!("{sign}{out}{frac}")
}

// ------------------------------------------------------------------ json.dumps
pub struct Dumps {
    pub ensure_ascii: bool,
    pub sort_keys: bool,
    pub item_sep: &'static str,
    pub key_sep: &'static str,
}

/// json.dumps(v, ensure_ascii=False) with default separators: how Sarsa writes activity lines.
pub const PY_DEFAULT: Dumps = Dumps {
    ensure_ascii: false,
    sort_keys: false,
    item_sep: ", ",
    key_sep: ": ",
};
/// Flask's tojson filter: sort_keys, ensure_ascii, default separators.
pub const FLASK_TOJSON: Dumps = Dumps {
    ensure_ascii: true,
    sort_keys: true,
    item_sep: ", ",
    key_sep: ": ",
};
/// Flask's jsonify response (not debug): compact, sorted, ascii.
pub const FLASK_JSONIFY: Dumps = Dumps {
    ensure_ascii: true,
    sort_keys: true,
    item_sep: ",",
    key_sep: ":",
};

pub fn dumps(v: &Value, o: &Dumps) -> String {
    let mut s = String::new();
    write_json(v, o, &mut s);
    s
}

fn write_str(t: &str, ascii: bool, out: &mut String) {
    out.push('"');
    for c in t.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\x08' => out.push_str("\\b"),
            '\x0c' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c if ascii && (c as u32) > 126 => {
                let mut buf = [0u16; 2];
                for u in c.encode_utf16(&mut buf) {
                    out.push_str(&format!("\\u{:04x}", u));
                }
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

pub fn number_repr(n: &serde_json::Number) -> String {
    if let Some(i) = n.as_i64() {
        i.to_string()
    } else if let Some(u) = n.as_u64() {
        u.to_string()
    } else {
        let f = n.as_f64().unwrap_or(0.0);
        if f.is_nan() {
            "NaN".into()
        } else if f.is_infinite() {
            if f > 0.0 {
                "Infinity".into()
            } else {
                "-Infinity".into()
            }
        } else {
            float_repr(f)
        }
    }
}

fn write_json(v: &Value, o: &Dumps, out: &mut String) {
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => out.push_str(&number_repr(n)),
        Value::String(t) => match t.strip_prefix(RAW) {
            Some(raw) => out.push_str(raw),
            None => write_str(t, o.ensure_ascii, out),
        },
        Value::Array(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push_str(o.item_sep);
                }
                write_json(x, o, out);
            }
            out.push(']');
        }
        Value::Object(m) => {
            out.push('{');
            let mut keys: Vec<&String> = m.keys().collect();
            if o.sort_keys {
                keys.sort();
            }
            for (i, k) in keys.iter().enumerate() {
                if i > 0 {
                    out.push_str(o.item_sep);
                }
                write_str(k, o.ensure_ascii, out);
                out.push_str(o.key_sep);
                write_json(&m[k.as_str()], o, out);
            }
            out.push('}');
        }
    }
}

/// Marks a string `dumps` writes as it is: how a NaN or infinite float, which a JSON number cannot hold,
/// reaches the file as json.dumps writes it (NaN, Infinity, -Infinity).
const RAW: &str = "\u{0}raw:";

/// A float for `dumps`, non-finite ones included (see RAW).
pub fn float_json(f: f64) -> Value {
    if f.is_finite() {
        return fnum(f);
    }
    let t = if f.is_nan() {
        "NaN"
    } else if f > 0.0 {
        "Infinity"
    } else {
        "-Infinity"
    };
    Value::String(format!("{RAW}{t}"))
}

/// A float as JSON keeps Python's float-ness: 25.0 stays 25.0, not 25.
pub fn fnum(f: f64) -> Value {
    serde_json::Number::from_f64(f)
        .map(Value::Number)
        .unwrap_or(Value::Null)
}

// ------------------------------------------------------------------ os.path
pub fn join(a: impl AsRef<Path>, b: impl AsRef<Path>) -> PathBuf {
    a.as_ref().join(b)
}

/// os.path.abspath: absolute and normalised, without resolving links. On Windows it asks GetFullPathNameW, as
/// ntpath does (std::path::absolute), so a last part's trailing dots and spaces go too.
pub fn abspath(p: impl AsRef<Path>) -> PathBuf {
    let p = p.as_ref();
    let full = if cfg!(windows) {
        std::path::absolute(p)
            .unwrap_or_else(|_| std::env::current_dir().unwrap_or_default().join(p))
    } else if p.is_absolute() {
        p.to_path_buf()
    } else {
        std::env::current_dir().unwrap_or_default().join(p)
    };
    normpath(&full)
}

fn is_sep(c: char) -> bool {
    c == '/' || (cfg!(windows) && c == '\\')
}

/// os.path.splitdrive: ("C:", rest) or (r"\\server\share", rest) on Windows; no drive elsewhere.
pub fn splitdrive(s: &str) -> (&str, &str) {
    if !cfg!(windows) {
        return ("", s);
    }
    let n: String = s.replace('/', "\\");
    if n.starts_with(r"\\") {
        let start = if n.len() >= 8 && n[..8].eq_ignore_ascii_case(r"\\?\UNC\") {
            8
        } else {
            2
        };
        let i1 = match n[start..].find('\\') {
            Some(i) => start + i,
            None => return (s, ""),
        };
        let i2 = match n[i1 + 1..].find('\\') {
            Some(i) => i1 + 1 + i,
            None => return (s, ""),
        };
        return (&s[..i2], &s[i2..]);
    }
    if s.as_bytes().get(1) == Some(&b':') && s.is_char_boundary(2) {
        return (&s[..2], &s[2..]);
    }
    ("", s)
}

pub fn normpath(p: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            std::path::Component::CurDir => {}
            std::path::Component::ParentDir => {
                out.pop();
            }
            other => out.push(other.as_os_str()),
        }
    }
    out
}

/// os.path.normcase(os.path.abspath(p)) as a string: the key Python compares paths by.
pub fn path_key(p: impl AsRef<Path>) -> String {
    let s = abspath(p).to_string_lossy().to_string();
    normcase(&s)
}

pub fn normcase(s: &str) -> String {
    if cfg!(windows) {
        s.replace('/', "\\").to_lowercase()
    } else {
        s.to_string()
    }
}

/// os.path.expanduser: ntpath reads USERPROFILE (else HOMEDRIVE + HOMEPATH) and guesses `~other` beside it;
/// posixpath reads HOME (else the password file) and looks `~other` up in /etc/passwd.
pub fn expanduser(s: &str) -> String {
    if !s.starts_with('~') {
        return s.to_string();
    }
    let env = |k: &str| std::env::var(k).ok();
    if cfg!(windows) {
        let i = s[1..].find(['\\', '/']).map(|i| i + 1).unwrap_or(s.len());
        let mut userhome = if let Some(p) = env("USERPROFILE") {
            p
        } else if let Some(hp) = env("HOMEPATH") {
            pjoin(&[&env("HOMEDRIVE").unwrap_or_default(), &hp])
        } else {
            return s.to_string();
        };
        if i != 1 {
            let target = &s[1..i];
            if Some(target) != env("USERNAME").as_deref() {
                if env("USERNAME").as_deref() != Some(basename(&userhome).as_str()) {
                    return s.to_string();
                }
                userhome = pjoin(&[&dirname(&userhome), target]);
            }
        }
        format!("{userhome}{}", &s[i..])
    } else {
        let i = s[1..].find('/').map(|i| i + 1).unwrap_or(s.len());
        let passwd_home = |name: Option<&str>| -> Option<String> {
            let text = std::fs::read_to_string("/etc/passwd").ok()?;
            let user = match name {
                Some(n) => n.to_string(),
                None => env("USER").or_else(|| env("LOGNAME"))?,
            };
            text.lines().find_map(|l| {
                let f: Vec<&str> = l.split(':').collect();
                (f.len() >= 6 && f[0] == user).then(|| f[5].to_string())
            })
        };
        let userhome = if i == 1 {
            match env("HOME").or_else(|| passwd_home(None)) {
                Some(h) => h,
                None => return s.to_string(),
            }
        } else {
            match passwd_home(Some(&s[1..i])) {
                Some(h) => h,
                None => return s.to_string(),
            }
        };
        let out = format!("{}{}", userhome.trim_end_matches('/'), &s[i..]);
        if out.is_empty() {
            "/".into()
        } else {
            out
        }
    }
}

/// os.path.basename
pub fn basename(s: &str) -> String {
    let rest = splitdrive(s).1;
    rest.rsplit(is_sep).next().unwrap_or("").to_string()
}

/// os.path.dirname: the drive, then the head without its trailing separators (unless it is only separators).
pub fn dirname(s: &str) -> String {
    let (d, p) = splitdrive(s);
    let i = p.rfind(is_sep).map(|i| i + 1).unwrap_or(0);
    let head = &p[..i];
    let trimmed = head.trim_end_matches(is_sep);
    format!("{d}{}", if trimmed.is_empty() { head } else { trimmed })
}

/// os.path.splitext
pub fn splitext(s: &str) -> (String, String) {
    let base = basename(s);
    let start = s.len() - base.len();
    let trimmed = base.trim_start_matches('.');
    let lead = base.len() - trimmed.len();
    match trimmed.rfind('.') {
        Some(i) => {
            let at = start + lead + i;
            (s[..at].to_string(), s[at..].to_string())
        }
        None => (s.to_string(), String::new()),
    }
}

pub fn sep() -> &'static str {
    if cfg!(windows) {
        "\\"
    } else {
        "/"
    }
}

pub fn path_str(p: impl AsRef<Path>) -> String {
    p.as_ref().to_string_lossy().to_string()
}

/// os.path.join with string parts, as Python prints it.
pub fn pjoin(parts: &[&str]) -> String {
    let mut out = PathBuf::new();
    for p in parts {
        out.push(p);
    }
    path_str(out)
}

/// os.path.relpath(path, start) for paths where `path` is under `start`.
pub fn relpath(path: &str, start: &str) -> String {
    let p = abspath(path);
    let s = abspath(start);
    let pc: Vec<_> = p.components().collect();
    let sc: Vec<_> = s.components().collect();
    let mut i = 0;
    while i < pc.len()
        && i < sc.len()
        && normcase(&pc[i].as_os_str().to_string_lossy())
            == normcase(&sc[i].as_os_str().to_string_lossy())
    {
        i += 1;
    }
    let mut out = PathBuf::new();
    for _ in i..sc.len() {
        out.push("..");
    }
    for c in &pc[i..] {
        out.push(c.as_os_str());
    }
    let r = path_str(out);
    if r.is_empty() {
        ".".into()
    } else {
        r
    }
}

// ------------------------------------------------------------------ text files the way Python opens them
/// open(path, encoding="utf-8").read(): universal newlines (\r\n and \r become \n).
pub fn read_text(path: impl AsRef<Path>) -> std::io::Result<String> {
    let s = std::fs::read_to_string(path)?;
    Ok(s.replace("\r\n", "\n").replace('\r', "\n"))
}

/// open(path, encoding="utf-8", newline="").read(): bytes as they are.
pub fn read_raw(path: impl AsRef<Path>) -> std::io::Result<String> {
    std::fs::read_to_string(path)
}

/// open(path, "w", encoding="utf-8").write(s): \n becomes the platform's line ending.
pub fn write_text(path: impl AsRef<Path>, s: &str) -> std::io::Result<()> {
    if cfg!(windows) {
        std::fs::write(path, s.replace('\n', "\r\n"))
    } else {
        std::fs::write(path, s)
    }
}

/// open(path, "w", encoding="utf-8", newline="").write(s)
pub fn write_raw(path: impl AsRef<Path>, s: &str) -> std::io::Result<()> {
    std::fs::write(path, s)
}

/// open(path, "a", encoding="utf-8").write(s)
pub fn append_text(path: impl AsRef<Path>, s: &str) -> std::io::Result<()> {
    use std::io::Write;
    let mut f = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)?;
    let s = if cfg!(windows) {
        s.replace('\n', "\r\n")
    } else {
        s.to_string()
    };
    f.write_all(s.as_bytes())
}

/// json.dump(d, f, indent=2): ensure_ascii, ",\n" and ": " separators.
pub fn dumps_indent(v: &Value, indent: usize) -> String {
    fn go(v: &Value, ind: usize, lvl: usize, out: &mut String) {
        match v {
            Value::Array(a) if !a.is_empty() => {
                out.push('[');
                for (i, x) in a.iter().enumerate() {
                    out.push_str(if i > 0 { ",\n" } else { "\n" });
                    out.push_str(&" ".repeat(ind * (lvl + 1)));
                    go(x, ind, lvl + 1, out);
                }
                out.push('\n');
                out.push_str(&" ".repeat(ind * lvl));
                out.push(']');
            }
            Value::Object(m) if !m.is_empty() => {
                out.push('{');
                for (i, (k, x)) in m.iter().enumerate() {
                    out.push_str(if i > 0 { ",\n" } else { "\n" });
                    out.push_str(&" ".repeat(ind * (lvl + 1)));
                    out.push_str(&dumps(
                        &Value::String(k.clone()),
                        &Dumps {
                            ensure_ascii: true,
                            ..PY_DEFAULT
                        },
                    ));
                    out.push_str(": ");
                    go(x, ind, lvl + 1, out);
                }
                out.push('\n');
                out.push_str(&" ".repeat(ind * lvl));
                out.push('}');
            }
            other => out.push_str(&dumps(
                other,
                &Dumps {
                    ensure_ascii: true,
                    ..PY_DEFAULT
                },
            )),
        }
    }
    let mut s = String::new();
    go(v, indent, 0, &mut s);
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn floats() {
        assert_eq!(float_repr(25.0), "25.0");
        assert_eq!(float_repr(0.1), "0.1");
        assert_eq!(float_repr(1e16), "1e+16");
        assert_eq!(float_repr(1e-5), "1e-05");
        assert_eq!(float_repr(0.0001), "0.0001");
        assert_eq!(float_repr(123.456), "123.456");
        assert_eq!(float_repr(2.0 / 3.0), "0.6666666666666666");
        assert_eq!(round_to(2.675, 2), 2.67);
        assert_eq!(round_int(2.5), 2);
        assert_eq!(commas("1234567"), "1,234,567");
    }
    #[test]
    fn lines() {
        assert_eq!(splitlines("a\r\nb\n\nc\n"), vec!["a", "b", "", "c"]);
        assert_eq!(splitext("/x/a.tar.gz").1, ".gz");
        assert_eq!(splitext("/x/.bashrc").1, "");
    }

    #[cfg(windows)]
    #[test]
    fn ntpath_parts() {
        let b = '\\';
        let w = |x: &str| x.replace('/', &b.to_string());
        for (p, base, dir) in [
            ("C:/x/a.pdf.", "a.pdf.", "C:/x"),
            ("C:x.pdf", "x.pdf", "C:"),
            ("//srv/share", "", "//srv/share"),
            ("//srv/share/f", "f", "//srv/share/"),
            ("C:/a/b//c/../d", "d", "C:/a/b//c/.."),
            ("rel/x", "x", "rel"),
            ("C:", "", "C:"),
            ("C:/", "", "C:/"),
            ("C:/a//", "", "C:/a"),
        ] {
            assert_eq!(
                (basename(p), dirname(p)),
                (base.to_string(), dir.to_string()),
                "{p}"
            );
            assert_eq!((basename(&w(p)), dirname(&w(p))), (w(base), w(dir)), "{p}");
        }
        assert_eq!(abspath("C:/x/a.pdf.").to_string_lossy(), w("C:/x/a.pdf"));
        assert_eq!(
            abspath("C:/x. /a.pdf  ").to_string_lossy(),
            w("C:/x. /a.pdf")
        );
        assert_eq!(abspath("C:/a//").to_string_lossy(), w("C:/a"));
    }
}
