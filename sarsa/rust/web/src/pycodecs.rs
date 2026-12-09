//! `bytes.decode(name, errors="replace")` for the codecs a web page can name, resolved the way Python's `codecs`
//! module finds them (encodings.normalize_encoding, then encodings.aliases). One-byte codecs use the tables taken
//! from Python; UTF-8/16/32 follow CPython's decoders; the CJK codecs go through encoding_rs (WHATWG's versions of
//! them, which agree with Python's on valid text). A name Python does not know is read as UTF-8, as linkread does.

use crate::pytables::{ALIASES, CODECS, TABLES};

const REPLACEMENT: char = '\u{FFFD}';

/// encodings.normalize_encoding, after codecs.lookup's lower-casing.
fn normalize(name: &str) -> String {
    let mut out = String::new();
    let mut punct = false;
    for c in name.to_lowercase().chars() {
        if c.is_alphanumeric() || c == '.' {
            if punct && !out.is_empty() {
                out.push('_');
            }
            if c.is_ascii() {
                out.push(c);
            }
            punct = false;
        } else {
            punct = true;
        }
    }
    out
}

fn lookup<'a>(t: &'a [(&'a str, &'a str)], k: &str) -> Option<&'a str> {
    t.binary_search_by(|(a, _)| (*a).cmp(k))
        .ok()
        .map(|i| t[i].1)
}

/// encodings.search_function: the alias first, then the name itself, as a codec module.
fn codec_module(name: &str) -> Option<&'static str> {
    let norm = normalize(name);
    let aliased = lookup(ALIASES, &norm).or_else(|| lookup(ALIASES, &norm.replace('.', "_")));
    let tried: Vec<String> = aliased
        .map(String::from)
        .into_iter()
        .chain(std::iter::once(norm))
        .collect();
    tried
        .iter()
        .filter(|m| !m.is_empty() && !m.contains('.'))
        .find_map(|m| {
            CODECS
                .binary_search_by(|(a, _)| (*a).cmp(m.as_str()))
                .ok()
                .map(|i| CODECS[i].0)
        })
}

fn codec_kind(name: &str) -> Option<&'static str> {
    codec_module(name).and_then(|m| lookup(CODECS, m))
}

/// Python's cp932 (Windows' code page 932): WHATWG Shift_JIS, except that the single bytes A0 and FD-FF are the
/// private-use characters U+F8F0-U+F8F3.
fn cp932(data: &[u8]) -> String {
    let sjis = encoding_rs::SHIFT_JIS;
    let mut out = String::new();
    let (mut start, mut i) = (0, 0);
    while i < data.len() {
        match data[i] {
            b @ (0xA0 | 0xFD..=0xFF) => {
                out.push_str(&sjis.decode_without_bom_handling(&data[start..i]).0);
                out.push(match b {
                    0xA0 => '\u{F8F0}',
                    0xFD => '\u{F8F1}',
                    0xFE => '\u{F8F2}',
                    _ => '\u{F8F3}',
                });
                i += 1;
                start = i;
            }
            0x81..=0x9F | 0xE0..=0xFC => i += 2,
            _ => i += 1,
        }
    }
    out.push_str(
        &sjis
            .decode_without_bom_handling(&data[start.min(data.len())..])
            .0,
    );
    out
}

pub fn decode(data: &[u8], name: &str) -> String {
    match codec_kind(name).unwrap_or("utf_8") {
        "utf_8" | "approx" => String::from_utf8_lossy(data).into_owned(),
        "utf_8_sig" => String::from_utf8_lossy(
            data.strip_prefix(b"\xef\xbb\xbf".as_slice())
                .unwrap_or(data),
        )
        .into_owned(),
        "ascii" => data
            .iter()
            .map(|&b| if b < 0x80 { b as char } else { REPLACEMENT })
            .collect(),
        "latin_1" => data.iter().map(|&b| b as char).collect(),
        "utf_16" => match data {
            [0xff, 0xfe, rest @ ..] => utf16(rest, false),
            [0xfe, 0xff, rest @ ..] => utf16(rest, true),
            _ => utf16(data, cfg!(target_endian = "big")),
        },
        "utf_16_le" => utf16(data, false),
        "utf_16_be" => utf16(data, true),
        "utf_32" => match data {
            [0xff, 0xfe, 0, 0, rest @ ..] => utf32(rest, false),
            [0, 0, 0xfe, 0xff, rest @ ..] => utf32(rest, true),
            _ => utf32(data, cfg!(target_endian = "big")),
        },
        "utf_32_le" => utf32(data, false),
        "utf_32_be" => utf32(data, true),
        kind => {
            if let Some(i) = kind
                .strip_prefix("table:")
                .and_then(|i| i.parse::<usize>().ok())
            {
                let table: Vec<char> = TABLES[i].chars().collect();
                return data.iter().map(|&b| table[b as usize]).collect();
            }
            if codec_module(name) == Some("cp932") {
                return cp932(data);
            }
            match kind
                .strip_prefix("cjk:")
                .and_then(|l| encoding_rs::Encoding::for_label(l.as_bytes()))
            {
                Some(enc) => enc.decode_without_bom_handling(data).0.into_owned(),
                None => String::from_utf8_lossy(data).into_owned(),
            }
        }
    }
}

/// CPython's UTF-16 decoder with errors="replace": one U+FFFD per lone surrogate, and one for whatever is cut
/// short at the end (an odd byte, a high surrogate with nothing after it, or both together).
fn utf16(data: &[u8], big: bool) -> String {
    let mut units: Vec<u16> = data
        .as_chunks::<2>()
        .0
        .iter()
        .map(|c| {
            if big {
                u16::from_be_bytes([c[0], c[1]])
            } else {
                u16::from_le_bytes([c[0], c[1]])
            }
        })
        .collect();
    let mut cut = !data.len().is_multiple_of(2);
    // a high surrogate that ends the data is "unexpected end of data", together with an odd byte after it
    if units.last().is_some_and(|u| (0xD800..0xDC00).contains(u)) {
        units.pop();
        cut = true;
    }
    let mut out: String = char::decode_utf16(units)
        .map(|r| r.unwrap_or(REPLACEMENT))
        .collect();
    if cut {
        out.push(REPLACEMENT);
    }
    out
}

/// CPython's UTF-32 decoder with errors="replace": one U+FFFD per invalid code point and for 1-3 trailing bytes.
fn utf32(data: &[u8], big: bool) -> String {
    let mut out: String = data
        .as_chunks::<4>()
        .0
        .iter()
        .map(|c| {
            let n = if big {
                u32::from_be_bytes([c[0], c[1], c[2], c[3]])
            } else {
                u32::from_le_bytes([c[0], c[1], c[2], c[3]])
            };
            char::from_u32(n).unwrap_or(REPLACEMENT)
        })
        .collect();
    if !data.len().is_multiple_of(4) {
        out.push(REPLACEMENT);
    }
    out
}

fn in_ranges(t: &[(u32, u32)], c: char) -> bool {
    let n = c as u32;
    t.binary_search_by(|&(a, b)| {
        if b < n {
            std::cmp::Ordering::Less
        } else if a > n {
            std::cmp::Ordering::Greater
        } else {
            std::cmp::Ordering::Equal
        }
    })
    .is_ok()
}

/// str.isdigit() for one character (Python's Unicode tables).
pub fn isdigit(c: char) -> bool {
    in_ranges(crate::pytables::ISDIGIT, c)
}

/// str.isalpha() for one character.
pub fn isalpha(c: char) -> bool {
    in_ranges(crate::pytables::ISALPHA, c)
}

/// str.isalnum() for one character.
pub fn isalnum(c: char) -> bool {
    in_ranges(crate::pytables::ISALNUM, c)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolves_like_python() {
        assert_eq!(codec_kind("UTF-8"), Some("utf_8"));
        assert_eq!(codec_kind("ISO-8859-1"), Some("latin_1"));
        assert_eq!(codec_kind("Shift_JIS"), Some("cjk:shift_jis"));
        assert!(codec_kind("windows-1251").is_some_and(|k| k.starts_with("table:")));
        assert_eq!(codec_kind("no-such-codec"), None);
    }

    #[test]
    fn decodes_like_python() {
        // expected values from Python: b"...".decode(name, "replace")
        assert_eq!(
            decode(b"\xcf\xf0\xe8\xe2\xe5\xf2", "windows-1251"),
            "Привет"
        );
        assert_eq!(decode(b"caf\xe9 \x81", "cp1252"), "café \u{FFFD}");
        assert_eq!(decode(b"\xa4\xa4", "iso-8859-15"), "€€");
        assert_eq!(decode(b"\x82\xa0\x82\xa2", "shift_jis"), "あい");
        assert_eq!(decode(b"\xff\xfeh\x00i\x00", "utf-16"), "hi");
        assert_eq!(decode(b"h\x00i\x00x", "utf-16-le"), "hi\u{FFFD}");
        assert_eq!(decode(b"\x00\xd8a\x00", "utf-16-le"), "\u{FFFD}a");
        assert_eq!(decode(b"caf\xc3\xa9", "nonsense"), "café");
    }
}
