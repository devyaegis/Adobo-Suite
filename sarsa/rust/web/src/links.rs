//! Reading a link for "Add from a link" (server._read_link): a video through videoread, any other page through
//! linkread, kept for a while so the plan and the save step do not read the page twice.

use std::collections::HashMap;
use std::sync::{LazyLock, Mutex};
use std::time::Instant;

const READ_KEEP_S: f64 = 30.0 * 60.0;

type Cache = HashMap<(String, String), (Instant, String, String)>;
static READ: LazyLock<Mutex<Cache>> = LazyLock::new(|| Mutex::new(HashMap::new()));

/// (title, text) of the page or video at `url`; Err holds the message to show.
pub fn read(url: &str, cookies: &str) -> Result<(String, String), String> {
    let key = (url.to_string(), cookies.to_string());
    {
        let mut r = READ.lock().unwrap_or_else(|e| e.into_inner());
        r.retain(|_, v| v.0.elapsed().as_secs_f64() <= READ_KEEP_S);
        if let Some((_, t, x)) = r.get(&key) {
            return Ok((t.clone(), x.clone()));
        }
    }
    let (title, text) = if crate::videoread::is_video(url) {
        crate::videoread::fetch(url, cookies)?
    } else {
        crate::linkread::fetch(url)?
    };
    let mut r = READ.lock().unwrap_or_else(|e| e.into_inner());
    if r.len() >= 16 {
        if let Some(oldest) = r.iter().min_by_key(|(_, v)| v.0).map(|(k, _)| k.clone()) {
            r.remove(&oldest);
        }
    }
    r.insert(key, (Instant::now(), title.clone(), text.clone()));
    Ok((title, text))
}
