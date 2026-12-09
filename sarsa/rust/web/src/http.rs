//! Requests and responses the way Flask and Werkzeug shape them: form and query parsing, redirects, error pages,
//! url_for's query strings.

use crate::jinja::escape;

pub struct Req {
    pub method: String,
    /// The decoded path (request.path).
    pub path: String,
    /// The raw query string, without "?".
    pub query: String,
    pub args: Vec<(String, String)>,
    pub form: Vec<(String, String)>,
    pub headers: Vec<(String, String)>,
    /// Uploaded files (multipart field "files"): (filename, bytes).
    pub files: Vec<(String, Vec<u8>)>,
    /// Werkzeug refuses to read this form (413): a body over MAX_CONTENT_LENGTH, more than 1000 multipart parts,
    /// or a multipart text field over 500000 bytes. Like Werkzeug, only routes that read the form see it.
    pub form_too_large: bool,
}

pub fn parse_qs(s: &str) -> Vec<(String, String)> {
    form_urlencoded::parse(s.as_bytes())
        .map(|(k, v)| (k.into_owned(), v.into_owned()))
        .collect()
}

pub fn get<'a>(pairs: &'a [(String, String)], k: &str) -> Option<&'a str> {
    pairs.iter().find(|(x, _)| x == k).map(|(_, v)| v.as_str())
}

pub fn get_all(pairs: &[(String, String)], k: &str) -> Vec<String> {
    pairs
        .iter()
        .filter(|(x, _)| x == k)
        .map(|(_, v)| v.clone())
        .collect()
}

impl Req {
    pub fn new(
        method: &str,
        path: &str,
        query: &str,
        headers: Vec<(String, String)>,
        body: &[u8],
    ) -> Req {
        let ctype = headers
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case("content-type"))
            .map(|(_, v)| v.to_lowercase())
            .unwrap_or_default();
        let form = if method == "POST" && ctype.starts_with("application/x-www-form-urlencoded") {
            parse_qs(&String::from_utf8_lossy(body))
        } else {
            vec![]
        };
        let path = percent_encoding_decode(path);
        Req {
            method: method.into(),
            path,
            query: query.into(),
            args: parse_qs(query),
            form,
            headers,
            files: vec![],
            form_too_large: false,
        }
    }
    pub fn header(&self, k: &str) -> Option<&str> {
        self.headers
            .iter()
            .find(|(x, _)| x.eq_ignore_ascii_case(k))
            .map(|(_, v)| v.as_str())
    }
    pub fn arg(&self, k: &str) -> Option<&str> {
        get(&self.args, k)
    }
    /// request.form.get(k, "")
    pub fn f(&self, k: &str) -> String {
        get(&self.form, k).unwrap_or("").to_string()
    }
    pub fn fopt(&self, k: &str) -> Option<&str> {
        get(&self.form, k)
    }
    /// request.full_path: the path, "?" and the query string (always with the "?").
    pub fn full_path(&self) -> String {
        format!("{}?{}", self.path, self.query)
    }
    pub fn host(&self) -> String {
        self.header("host").unwrap_or("").to_string()
    }
}

fn percent_encoding_decode(p: &str) -> String {
    let b = p.as_bytes();
    let hex = |c: u8| (c as char).to_digit(16).map(|d| d as u8);
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            if let (Some(h), Some(l)) = (hex(b[i + 1]), hex(b[i + 2])) {
                out.push(h * 16 + l);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

pub struct Resp {
    pub status: u16,
    pub headers: Vec<(String, String)>,
    pub body: Vec<u8>,
}

pub const HTML: &str = "text/html; charset=utf-8";

impl Resp {
    pub fn html(status: u16, body: String) -> Resp {
        Resp {
            status,
            headers: vec![("Content-Type".into(), HTML.into())],
            body: body.into_bytes(),
        }
    }
}

/// flask.redirect(location): 302 with Werkzeug's body.
pub fn redirect(location: &str) -> Resp {
    redirect_code(location, 302)
}

/// werkzeug.utils.redirect(location, code)
pub fn redirect_code(location: &str, code: u16) -> Resp {
    let e = escape(location);
    let body = format!(
        "<!doctype html>\n<html lang=en>\n<title>Redirecting...</title>\n<h1>Redirecting...</h1>\n<p>You should be redirected automatically to the target URL: <a href=\"{e}\">{e}</a>. If not, click the link.\n"
    );
    let mut r = Resp::html(code, body);
    r.headers.push(("Location".into(), location.into()));
    r
}

/// html.escape(s, quote=True)
pub fn html_escape(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#x27;")
}

/// Werkzeug's page for an HTTP error (abort(code) without a handler).
pub fn error_page(code: u16) -> Resp {
    let (name, text) = match code {
        400 => ("Bad Request", "The browser (or proxy) sent a request that this server could not understand."),
        403 => ("Forbidden", "You don't have the permission to access the requested resource. It is either read-protected or not readable by the server."),
        405 => ("Method Not Allowed", "The method is not allowed for the requested URL."),
        413 => ("Request Entity Too Large", "The data value transmitted exceeds the capacity limit."),
        _ => ("Internal Server Error", "The server encountered an internal error and was unable to complete your request. Either the server is overloaded or there is an error in the application."),
    };
    Resp::html(code, format!(
        "<!doctype html>\n<html lang=en>\n<title>{code} {name}</title>\n<h1>{name}</h1>\n<p>{}</p>\n",
        escape(text)
    ))
}

/// Werkzeug's url_encode for url_for's extra arguments: quote_plus with safe "!$'()*,/:;?@".
pub fn qs(pairs: &[(&str, String)]) -> String {
    let q = |s: &str| {
        let mut out = String::new();
        for b in s.as_bytes() {
            let c = *b as char;
            if c.is_ascii_alphanumeric() || "_.-~!$'()*,/:;?@".contains(c) {
                out.push(c);
            } else if c == ' ' {
                out.push('+');
            } else {
                out.push_str(&format!("%{b:02X}"));
            }
        }
        out
    };
    pairs
        .iter()
        .map(|(k, v)| format!("{}={}", q(k), q(v)))
        .collect::<Vec<_>>()
        .join("&")
}

/// url_for(endpoint path, **query)
pub fn url(path: &str, query: &[(&str, String)]) -> String {
    if query.is_empty() {
        path.to_string()
    } else {
        format!("{path}?{}", qs(query))
    }
}

/// A path as Werkzeug quotes it in a URL it builds (safe: "/" and RFC 3986 sub-delims, ":", "@").
pub fn quote_path(p: &str) -> String {
    let mut out = String::new();
    for b in p.as_bytes() {
        let c = *b as char;
        if c.is_ascii_alphanumeric() || "-._~/!$&'()*+,;=:@".contains(c) {
            out.push(c);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}
