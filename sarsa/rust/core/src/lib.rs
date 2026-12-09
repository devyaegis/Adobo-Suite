//! Sarsa's data layer in Rust: a faithful port of the Python modules, so both read and write the same home.

pub mod activity;
pub mod contrib;
pub mod frontmatter;
pub mod goals;
pub mod graph;
pub mod py;
pub mod sourcenote;
pub mod store;
pub mod vault;

use serde_json::Value;

/// Python truthiness of a JSON value.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|f| f != 0.0).unwrap_or(true),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(m) => !m.is_empty(),
    }
}

/// str(value) as Python prints it.
pub fn py_str(v: &Value) -> String {
    match v {
        Value::Null => "None".into(),
        Value::Bool(b) => {
            if *b {
                "True".into()
            } else {
                "False".into()
            }
        }
        Value::Number(n) => py::number_repr(n),
        Value::String(s) => s.clone(),
        Value::Array(a) => format!("[{}]", a.iter().map(py_repr).collect::<Vec<_>>().join(", ")),
        Value::Object(m) => format!(
            "{{{}}}",
            m.iter()
                .map(|(k, v)| format!("{}: {}", py_repr(&Value::String(k.clone())), py_repr(v)))
                .collect::<Vec<_>>()
                .join(", ")
        ),
    }
}

pub fn py_repr(v: &Value) -> String {
    match v {
        Value::String(s) => {
            if s.contains('\'') && !s.contains('"') {
                format!("\"{}\"", s.replace('\\', "\\\\"))
            } else {
                format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
            }
        }
        other => py_str(other),
    }
}

/// float(v or 0): None when Python's float() would raise.
pub fn py_float(v: Option<&Value>) -> Option<f64> {
    match v {
        None | Some(Value::Null) => Some(0.0),
        Some(Value::Bool(b)) => Some(if *b { 1.0 } else { 0.0 }),
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(s)) if s.is_empty() => Some(0.0),
        Some(Value::String(s)) => parse_float(s),
        Some(Value::Array(a)) if a.is_empty() => Some(0.0),
        Some(Value::Object(m)) if m.is_empty() => Some(0.0),
        _ => None,
    }
}

/// First code point of each run of ten Unicode decimal digits (unicodedata.decimal == 0..9), Python 3.12.
const DECIMAL_RUNS: [u32; 68] = [
    0x30, 0x660, 0x6f0, 0x7c0, 0x966, 0x9e6, 0xa66, 0xae6, 0xb66, 0xbe6, 0xc66, 0xce6, 0xd66,
    0xde6, 0xe50, 0xed0, 0xf20, 0x1040, 0x1090, 0x17e0, 0x1810, 0x1946, 0x19d0, 0x1a80, 0x1a90,
    0x1b50, 0x1bb0, 0x1c40, 0x1c50, 0xa620, 0xa8d0, 0xa900, 0xa9d0, 0xa9f0, 0xaa50, 0xabf0, 0xff10,
    0x104a0, 0x10d30, 0x11066, 0x110f0, 0x11136, 0x111d0, 0x112f0, 0x11450, 0x114d0, 0x11650,
    0x116c0, 0x11730, 0x118e0, 0x11950, 0x11c50, 0x11d50, 0x11da0, 0x11f50, 0x16a60, 0x16ac0,
    0x16b50, 0x1d7ce, 0x1d7d8, 0x1d7e2, 0x1d7ec, 0x1d7f6, 0x1e140, 0x1e2f0, 0x1e4f0, 0x1e950,
    0x1fbf0,
];

/// What int() and float() parse from a str: Unicode decimal digits and spaces become ASCII ones, the ends are
/// stripped, and underscores are dropped, each only allowed between two digits. None when an underscore is not.
fn py_ascii_number(s: &str) -> Option<String> {
    let ascii: String = s
        .chars()
        .map(|c| {
            if py::is_space(c) {
                ' '
            } else if c.is_ascii() {
                c
            } else {
                let u = c as u32;
                match DECIMAL_RUNS.iter().find(|&&r| u >= r && u < r + 10) {
                    Some(r) => char::from(b'0' + (u - r) as u8),
                    None => '?',
                }
            }
        })
        .collect();
    let t = ascii.trim_matches(' ').as_bytes();
    let mut clean = String::with_capacity(t.len());
    for (i, &b) in t.iter().enumerate() {
        if b == b'_' {
            let before = i > 0 && t[i - 1].is_ascii_digit();
            let after = t.get(i + 1).is_some_and(u8::is_ascii_digit);
            if !(before && after) {
                return None;
            }
        } else {
            clean.push(b as char);
        }
    }
    Some(clean)
}

/// float(str), as CPython parses it (see py_ascii_number); inf/infinity/nan take a sign.
pub fn parse_float(s: &str) -> Option<f64> {
    let clean = py_ascii_number(s)?;
    let (neg, body) = match clean.as_bytes().first() {
        Some(b'-') => (true, &clean[1..]),
        Some(b'+') => (false, &clean[1..]),
        _ => (false, &clean[..]),
    };
    let low = body.to_ascii_lowercase();
    if low == "inf" || low == "infinity" {
        return Some(if neg {
            f64::NEG_INFINITY
        } else {
            f64::INFINITY
        });
    }
    if low == "nan" {
        return Some(f64::NAN);
    }
    // digits [. digits] | . digits, then an optional exponent
    let b = body.as_bytes();
    let mut i = 0;
    let int_digits = b.iter().take_while(|c| c.is_ascii_digit()).count();
    i += int_digits;
    let mut frac_digits = 0;
    if b.get(i) == Some(&b'.') {
        i += 1;
        frac_digits = b[i..].iter().take_while(|c| c.is_ascii_digit()).count();
        i += frac_digits;
    }
    if int_digits + frac_digits == 0 {
        return None;
    }
    if matches!(b.get(i), Some(b'e' | b'E')) {
        i += 1;
        if matches!(b.get(i), Some(b'+' | b'-')) {
            i += 1;
        }
        let exp_digits = b[i..].iter().take_while(|c| c.is_ascii_digit()).count();
        if exp_digits == 0 {
            return None;
        }
        i += exp_digits;
    }
    if i != b.len() {
        return None;
    }
    let v: f64 = body.parse().ok()?;
    Some(if neg { -v } else { v })
}

/// The sign and ASCII digits int(str) reads, of any length; None when int() would raise.
pub fn int_str(s: &str) -> Option<String> {
    let t = py_ascii_number(s)?;
    let digits = t.strip_prefix(['+', '-']).unwrap_or(&t);
    if digits.is_empty() || !digits.bytes().all(|c| c.is_ascii_digit()) {
        return None;
    }
    Some(t)
}

/// int(str) for form fields (type=int): None when it isn't an integer (or doesn't fit an i64).
pub fn parse_int(s: &str) -> Option<i64> {
    int_str(s)?.parse().ok()
}

/// Compare two JSON values the way Python sorts strings and numbers.
pub fn cmp_values(a: &Value, b: &Value) -> std::cmp::Ordering {
    match (a, b) {
        (Value::String(x), Value::String(y)) => x.cmp(y),
        (Value::Number(x), Value::Number(y)) => x
            .as_f64()
            .partial_cmp(&y.as_f64())
            .unwrap_or(std::cmp::Ordering::Equal),
        _ => py_str(a).cmp(&py_str(b)),
    }
}

/// `v if isinstance(v, list) else [v] if v else []`, each as str().
pub fn fm_values(v: Option<&frontmatter::Val>) -> Vec<String> {
    match v {
        Some(frontmatter::Val::L(l)) => l.iter().map(|x| x.py_str()).collect(),
        Some(x) if x.truthy() => vec![x.py_str()],
        _ => vec![],
    }
}
