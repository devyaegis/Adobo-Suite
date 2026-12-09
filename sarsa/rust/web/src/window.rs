//! sarsa/window.py: Sarsa as a desktop app. Its own window (the system web view through wry: WebView2 on
//! Windows, WebKitGTK on Linux, where Python used Qt's), its own icon and taskbar button, no browser needed.
//! Closing the window stops Sarsa.
//!
//! Links to other sites open in your normal browser; Sarsa's own pages stay in the window. The window remembers
//! its size and place. Ctrl+R / F5 reloads, Alt+Left / Alt+Right go back and forward, Ctrl+= / Ctrl+- / Ctrl+0
//! zoom.
//!
//! Python kept size, place and zoom in Qt's settings (QSettings "Adobo/Sarsa"), whose geometry format only Qt
//! reads; here they live in <data>/Adobo/sarsa-app/window.json, beside the web view's own data.

use crate::launcher::say_err;
use sarsa_core::py;
use serde_json::{json, Value};
use std::time::{Duration, Instant};
use tao::dpi::{LogicalPosition, LogicalSize};
use tao::event::{Event, StartCause, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder};
use tao::window::{Icon, WindowBuilder};
#[cfg(not(windows))]
use wry::PageLoadEvent;
use wry::{NewWindowResponse, WebContext, WebViewBuilder};

/// Windows taskbar identity (the Start menu shortcut carries the same one).
pub const APP_ID: &str = "Adobo.Sarsa";

const LOADING: &str =
    "<title>Sarsa</title><body style='background:#f6f5f2;font:15px system-ui;color:#888;\
display:grid;place-items:center;height:90vh'>Opening Sarsa…</body>";
const FAILED: &str =
    "<title>Sarsa</title><body style='font:15px system-ui;padding:40px'>Sarsa didn't start. \
Run <code>sarsa</code> in a terminal to see why.</body>";

/// Qt's QShortcuts and javaScriptConsoleMessage, inside the page: the window's keys come back as messages, and
/// so do console warnings and errors (Qt passed on every level but info).
const PAGE_SCRIPT: &str = r#"(() => {
  const post = (m) => { try { window.ipc.postMessage(m); } catch (_) {} };
  // QShortcut matches its modifiers exactly (Shift only counts for the shifted '+')
  const action = (e) => {
    const k = e.key, c = e.ctrlKey, a = e.altKey, s = e.shiftKey;
    if (e.metaKey) return '';
    const only = (ctrl, alt) => c === ctrl && a === alt && !s;
    if (k === 'F5' && only(false, false)) return 'reload';
    if ((k === 'r' || k === 'R') && only(true, false)) return 'reload';
    if (k === 'ArrowLeft' && only(false, true)) return 'back';
    if (k === 'ArrowRight' && only(false, true)) return 'forward';
    if ((k === '=' && only(true, false)) || (k === '+' && c && !a)) return 'zoom+';
    if (k === '-' && only(true, false)) return 'zoom-';
    if (k === '0' && only(true, false)) return 'zoom0';
    return '';
  };
  addEventListener('keydown', (e) => {
    const a = action(e);
    // the zoom the page shows now (Ctrl+wheel may have changed it), as device pixels per CSS pixel
    if (a) { e.preventDefault(); e.stopImmediatePropagation(); post(a + ':' + window.devicePixelRatio); }
  }, true);
  const where = () => {
    const m = /(https?:\/\/[^\s)]+):(\d+):\d+/.exec(new Error().stack.split('\n').slice(3).join('\n'));
    return m ? [m[1], +m[2]] : [location.href, 0];
  };
  for (const level of ['warn', 'error']) {
    const orig = console[level];
    console[level] = function (...args) {
      const [src, line] = where();
      post('log:' + JSON.stringify([args.map(String).join(' '), src, line]));
      return orig.apply(this, args);
    };
  }
  const assert = console.assert;
  console.assert = function (ok, ...args) {
    if (!ok) {
      const [src, line] = where();
      post('log:' + JSON.stringify(['Assertion failed: ' + (args.length ? args.map(String).join(' ') : 'console.assert'), src, line]));
    }
    return assert.call(this, ok, ...args);
  };
  addEventListener('error', (e) => post('log:' + JSON.stringify(
    ['Uncaught ' + (e.error && e.error.name ? e.error.name + ': ' : '') + (e.error ? e.error.message : e.message),
     e.filename || location.href, e.lineno || 0])));
  addEventListener('unhandledrejection', (e) => {
    const r = e.reason;
    const text = r instanceof Error ? r.name + ': ' + r.message : String(r);
    post('log:' + JSON.stringify(['Uncaught (in promise) ' + text, location.href, 0]));
  });
})();"#;

enum Msg {
    /// the server answered /alive (or didn't, within 20 s)
    Up(bool),
    Title(String),
    Load(String),
    Ipc(String),
    /// a page finished loading, and whether it loaded (Qt's loadFinished(ok))
    Loaded(bool),
    Shot,
    ShotDone,
}

/// The zoom the page shows: Ctrl+wheel changes it behind our back, so it is read from the page's
/// devicePixelRatio (zoom times the screen's scale) when the message carries one; WebKitGTK's ratio
/// ignores zoom, so there the last zoom set stays.
fn shown_zoom(msg: &str, last: f64) -> f64 {
    if cfg!(not(windows)) {
        return last;
    }
    match msg.split_once(':').and_then(|(_, r)| r.parse::<f64>().ok()) {
        Some(dpr) if dpr > 0.0 => dpr / SCALE.with(|s| s.get()),
        _ => last,
    }
}

thread_local! {
    /// The window's scale factor, kept current by the event loop for shown_zoom.
    static SCALE: std::cell::Cell<f64> = const { std::cell::Cell::new(1.0) };
}

pub fn available() -> bool {
    wry::webview_version().is_ok()
}

fn wait_until_up(url: &str, seconds: f64) -> bool {
    let end = Instant::now() + Duration::from_secs_f64(seconds);
    let agent = ureq::AgentBuilder::new()
        .timeout(Duration::from_secs(1))
        .build();
    while Instant::now() < end {
        if agent.get(&format!("{url}alive")).call().is_ok() {
            return true;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    false
}

/// host and port of a URL as QUrl gives them: the port only when one is written (QUrl.port() is -1 otherwise,
/// even for :80 left out of an http link), so http://127.0.0.1:80/ and http://127.0.0.1/ differ.
fn host_port(u: &str) -> Option<(String, Option<u16>)> {
    let p = url::Url::parse(u).ok()?;
    let host = p.host_str()?.to_string();
    let rest = u.split_once("://").map(|(_, r)| r).unwrap_or("");
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let hostport = authority.rsplit('@').next().unwrap_or("");
    let written = hostport
        .rsplit_once(':')
        .filter(|(h, _)| !h.ends_with('[') && (!h.starts_with('[') || h.ends_with(']')))
        .and_then(|(_, port)| port.parse::<u16>().ok());
    Some((host, written))
}

fn is_web(u: &str) -> bool {
    url::Url::parse(u).is_ok_and(|p| matches!(p.scheme(), "http" | "https"))
}

/// The window's icon: sarsa.svg's rounded rectangles drawn at 64 px (the icon is only those).
fn icon() -> Option<Icon> {
    let svg = std::fs::read_to_string(crate::sarsa_dir().join("static").join("sarsa.svg")).ok()?;
    let view = regex::Regex::new(r#"viewBox="([\d.\s-]+)""#).ok()?;
    let vb: Vec<f64> = view
        .captures(&svg)?
        .get(1)?
        .as_str()
        .split_whitespace()
        .filter_map(|v| v.parse().ok())
        .collect();
    let (vw, vh) = (*vb.get(2)?, *vb.get(3)?);
    let rect = regex::Regex::new(r"<rect\b([^>]*)/?>").ok()?;
    let attr = |tag: &str, name: &str| -> Option<String> {
        let r = regex::Regex::new(&format!(r#"\b{name}="([^"]*)""#)).ok()?;
        Some(r.captures(tag)?.get(1)?.as_str().to_string())
    };
    const N: usize = 64;
    let mut px = vec![[0f64; 4]; N * N];
    for c in rect.captures_iter(&svg) {
        let tag = c.get(1).map(|m| m.as_str()).unwrap_or("");
        let num = |n: &str| attr(tag, n).and_then(|v| v.parse::<f64>().ok());
        let (x, y) = (num("x").unwrap_or(0.0), num("y").unwrap_or(0.0));
        let (w, h) = (num("width")?, num("height")?);
        let r = num("rx").unwrap_or(0.0).min(w / 2.0).min(h / 2.0);
        let alpha = num("opacity").unwrap_or(1.0);
        let fill = attr(tag, "fill").unwrap_or_else(|| "#000".into());
        let hex = fill.trim_start_matches('#');
        let hex: String = if hex.len() == 3 {
            hex.chars().flat_map(|c| [c, c]).collect()
        } else {
            hex.into()
        };
        let rgb = u32::from_str_radix(&hex, 16).ok()?;
        let col = [
            (rgb >> 16 & 255) as f64,
            (rgb >> 8 & 255) as f64,
            (rgb & 255) as f64,
        ];
        for py_ in 0..N {
            for px_ in 0..N {
                // 4x4 samples per pixel for smooth corners
                let mut cover = 0.0;
                for s in 0..16 {
                    let sx = (px_ as f64 + (s % 4) as f64 / 4.0 + 0.125) * vw / N as f64;
                    let sy = (py_ as f64 + (s / 4) as f64 / 4.0 + 0.125) * vh / N as f64;
                    if sx < x || sy < y || sx > x + w || sy > y + h {
                        continue;
                    }
                    let dx = (x + r - sx).max(sx - (x + w - r)).max(0.0);
                    let dy = (y + r - sy).max(sy - (y + h - r)).max(0.0);
                    if dx * dx + dy * dy <= r * r {
                        cover += 1.0 / 16.0;
                    }
                }
                let a = cover * alpha;
                if a == 0.0 {
                    continue;
                }
                let d = &mut px[py_ * N + px_];
                let out_a = a + d[3] * (1.0 - a);
                for i in 0..3 {
                    d[i] = (col[i] * a + d[i] * d[3] * (1.0 - a)) / out_a;
                }
                d[3] = out_a;
            }
        }
    }
    let rgba: Vec<u8> = px
        .iter()
        .flat_map(|p| {
            [
                p[0].round() as u8,
                p[1].round() as u8,
                p[2].round() as u8,
                (p[3] * 255.0).round() as u8,
            ]
        })
        .collect();
    Icon::from_rgba(rgba, N as u32, N as u32).ok()
}

struct Settings {
    path: std::path::PathBuf,
    v: Value,
}

impl Settings {
    fn load(dir: &str) -> Self {
        let path = std::path::Path::new(dir).join("window.json");
        let v = std::fs::read_to_string(&path)
            .ok()
            .and_then(|t| serde_json::from_str(&t).ok())
            .filter(Value::is_object)
            .unwrap_or_else(|| json!({}));
        Settings { path, v }
    }
    fn num(&self, k: &str) -> Option<f64> {
        self.v.get(k).and_then(Value::as_f64)
    }
    fn set(&mut self, k: &str, v: Value) {
        if let Some(m) = self.v.as_object_mut() {
            m.insert(k.into(), v);
        }
        let _ = std::fs::write(&self.path, self.v.to_string());
    }
}

/// Show Sarsa at `url` (its server must be starting or running) until the window is closed.
pub fn run(url: &str, data_dir: &str) -> i32 {
    #[cfg(windows)]
    set_app_id();
    let store = py::pjoin(&[data_dir, "Adobo", "sarsa-app"]);
    let _ = std::fs::create_dir_all(&store);
    let mut settings = Settings::load(&store);
    let home = host_port(url);
    let ours = move |u: &str| host_port(u).is_some() && host_port(u) == home;

    let event_loop = EventLoopBuilder::<Msg>::with_user_event().build();
    let proxy = event_loop.create_proxy();
    let mut wb = WindowBuilder::new()
        .with_title("Sarsa")
        .with_window_icon(icon())
        .with_inner_size(LogicalSize::new(1320.0, 900.0));
    if let (Some(w), Some(h)) = (settings.num("width"), settings.num("height")) {
        wb = wb.with_inner_size(LogicalSize::new(w, h));
        if let (Some(x), Some(y)) = (settings.num("x"), settings.num("y")) {
            wb = wb.with_position(LogicalPosition::new(x, y));
        }
        wb = wb.with_maximized(settings.v.get("maximized") == Some(&Value::Bool(true)));
    }
    let window = match wb.build(&event_loop) {
        Ok(w) => w,
        Err(e) => {
            say_err(&e.to_string());
            return 1;
        }
    };

    let mut context = WebContext::new(Some(store.clone().into()));
    let (p1, p2, p3, p4, p5) = (
        proxy.clone(),
        proxy.clone(),
        proxy.clone(),
        proxy.clone(),
        proxy.clone(),
    );
    let ours_nav = ours.clone();
    let ours_new = ours.clone();
    let builder = WebViewBuilder::new_with_web_context(&mut context)
        .with_html(LOADING)
        .with_hotkeys_zoom(true) // Ctrl+wheel zooms, as in Qt; the zoom keys are caught by PAGE_SCRIPT first
        .with_initialization_script(PAGE_SCRIPT)
        .with_ipc_handler(move |req| {
            let _ = p1.send_event(Msg::Ipc(req.body().clone()));
        })
        .with_navigation_handler(move |u| {
            if is_web(&u) && !ours_nav(&u) {
                let _ = crate::workspace::open_uri(&u); // other sites: the normal browser
                return false;
            }
            true
        })
        .with_new_window_req_handler(move |u, _| {
            if ours_new(&u) {
                let _ = p2.send_event(Msg::Load(u));
            } else {
                let _ = crate::workspace::open_uri(&u);
            }
            NewWindowResponse::Deny
        })
        .with_document_title_changed_handler(move |t| {
            let _ = p3.send_event(Msg::Title(t));
        })
        .with_download_started_handler(|_, _| true); // exports go to your Downloads folder
                                                     // loadFinished(ok): WebKitGTK reports a finished load; on Windows NavigationCompleted says whether it worked
    #[cfg(not(windows))]
    let builder = builder.with_on_page_load_handler(move |e, _| {
        if matches!(e, PageLoadEvent::Finished) {
            let _ = p4.send_event(Msg::Loaded(true));
        }
    });
    #[cfg(not(target_os = "linux"))]
    let webview = builder.build(&window);
    #[cfg(target_os = "linux")]
    let webview = {
        use tao::platform::unix::WindowExtUnix;
        use wry::WebViewBuilderExtUnix;
        match window.default_vbox() {
            Some(vbox) => builder.build_gtk(vbox),
            None => {
                say_err("Sarsa's window has no GTK box to hold the page");
                return 1;
            }
        }
    };
    let webview = match webview {
        Ok(w) => w,
        Err(e) => {
            say_err(&e.to_string());
            return 1;
        }
    };
    #[cfg(windows)]
    on_navigation_completed(&webview, p4);
    let mut zoom = settings.num("zoom").unwrap_or(1.0);
    let _ = webview.zoom(zoom);

    let target = url.to_string();
    std::thread::spawn(move || {
        let up = wait_until_up(&target, 20.0);
        let _ = p5.send_event(Msg::Up(up));
    });
    let url = url.to_string();
    let shot = std::env::var("SARSA_WINDOW_SHOT")
        .ok()
        .filter(|s| !s.is_empty());
    let mut loading_home = false;

    event_loop.run(move |event, _, flow| {
        *flow = ControlFlow::Wait;
        SCALE.with(|s| s.set(window.scale_factor()));
        let save_geometry = |settings: &mut Settings| {
            let scale = window.scale_factor();
            let size = window.inner_size().to_logical::<f64>(scale);
            settings.set("maximized", Value::Bool(window.is_maximized()));
            if !window.is_maximized() {
                settings.set("width", json!(size.width));
                settings.set("height", json!(size.height));
                if let Ok(pos) = window.outer_position() {
                    let pos = pos.to_logical::<f64>(scale);
                    settings.set("x", json!(pos.x));
                    settings.set("y", json!(pos.y));
                }
            }
        };
        let set_zoom = |z: f64, settings: &mut Settings| -> f64 {
            let z = py::round_to(z, 2).clamp(0.5, 2.5);
            let _ = webview.zoom(z);
            settings.set("zoom", py::fnum(z));
            z
        };
        match event {
            Event::NewEvents(StartCause::Init) => {}
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } => {
                save_geometry(&mut settings);
                *flow = ControlFlow::Exit;
            }
            Event::UserEvent(Msg::Up(true)) => {
                loading_home = true;
                let _ = webview.load_url(&url);
            }
            Event::UserEvent(Msg::Up(false)) => {
                loading_home = true;
                let _ = webview.load_html(FAILED);
            }
            Event::UserEvent(Msg::Title(t)) => {
                window.set_title(if t.is_empty() { "Sarsa" } else { &t });
            }
            Event::UserEvent(Msg::Load(u)) => {
                let _ = webview.load_url(&u);
            }
            Event::UserEvent(Msg::Ipc(m)) => match m.split_once(':').map_or(m.as_str(), |(a, _)| a)
            {
                "reload" => {
                    let _ = webview.reload();
                }
                "back" => {
                    let _ = webview.evaluate_script("history.back()");
                }
                "forward" => {
                    let _ = webview.evaluate_script("history.forward()");
                }
                "zoom+" => zoom = set_zoom(shown_zoom(&m, zoom) + 0.1, &mut settings),
                "zoom-" => zoom = set_zoom(shown_zoom(&m, zoom) - 0.1, &mut settings),
                "zoom0" => zoom = set_zoom(1.0, &mut settings),
                _ => {
                    if let Some(Value::Array(a)) = m
                        .strip_prefix("log:")
                        .and_then(|j| serde_json::from_str(j).ok())
                    {
                        let s = |i: usize| a.get(i).map(sarsa_core::py_str).unwrap_or_default();
                        say_err(&format!("[window] {} ({}:{})", s(0), s(1), s(2)));
                    }
                }
            },
            Event::UserEvent(Msg::Loaded(ok)) => {
                // for checking the window: save what it shows, then close
                if ok && loading_home && shot.is_some() {
                    loading_home = false;
                    let p = proxy.clone();
                    std::thread::spawn(move || {
                        std::thread::sleep(Duration::from_millis(2500));
                        let _ = p.send_event(Msg::Shot);
                    });
                }
            }
            Event::UserEvent(Msg::Shot) => {
                let p = proxy.clone();
                let done = move || {
                    let _ = p.send_event(Msg::ShotDone);
                };
                if let Some(path) = &shot {
                    if !capture(&webview, path, Box::new(done)) {
                        *flow = ControlFlow::Exit;
                    }
                }
            }
            Event::UserEvent(Msg::ShotDone) => {
                save_geometry(&mut settings);
                *flow = ControlFlow::Exit;
            }
            _ => {}
        }
    })
}

#[cfg(windows)]
fn on_navigation_completed(webview: &wry::WebView, proxy: tao::event_loop::EventLoopProxy<Msg>) {
    use webview2_com::NavigationCompletedEventHandler;
    use wry::WebViewExtWindows;
    let handler = NavigationCompletedEventHandler::create(Box::new(move |_, args| {
        let mut ok = windows::core::BOOL::default();
        if let Some(args) = args {
            // SAFETY: args is a live COM object for the duration of this callback; ok outlives the call.
            let _ = unsafe { args.IsSuccess(&mut ok) };
        }
        let _ = proxy.send_event(Msg::Loaded(ok.as_bool()));
        Ok(())
    }));
    let mut token = 0i64;
    // SAFETY: the web view and handler are live COM objects; the token outlives the call.
    let _ = unsafe {
        webview
            .webview()
            .add_NavigationCompleted(&handler, &mut token)
    };
}

#[cfg(windows)]
fn set_app_id() {
    use windows::core::HSTRING;
    // SAFETY: a plain Win32 call with a valid, NUL-terminated string that lives for the call.
    let _ = unsafe {
        windows::Win32::UI::Shell::SetCurrentProcessExplicitAppUserModelID(&HSTRING::from(APP_ID))
    };
}

/// The page as an image file (PNG, or JPEG for .jpg/.jpeg), then `done`. False when it can't start.
#[cfg(windows)]
fn capture(webview: &wry::WebView, path: &str, done: Box<dyn FnOnce()>) -> bool {
    use webview2_com::CapturePreviewCompletedHandler;
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_JPEG,
        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG,
    };
    use windows::core::HSTRING;
    use windows::Win32::Storage::FileSystem::FILE_ATTRIBUTE_NORMAL;
    use windows::Win32::System::Com::{IStream, STGM_CREATE, STGM_WRITE};
    use wry::WebViewExtWindows;
    let lower = path.to_lowercase();
    let format = if lower.ends_with(".jpg") || lower.ends_with(".jpeg") {
        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_JPEG
    } else {
        COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG
    };
    // SAFETY: Win32 calls with a valid path string; the stream is kept alive until the capture completes.
    let stream = match unsafe {
        windows::Win32::UI::Shell::SHCreateStreamOnFileEx(
            &HSTRING::from(path),
            (STGM_CREATE | STGM_WRITE).0,
            FILE_ATTRIBUTE_NORMAL.0,
            true,
            None::<&IStream>,
        )
    } {
        Ok(s) => s,
        Err(_) => return false,
    };
    let keep = stream.clone();
    let handler = CapturePreviewCompletedHandler::create(Box::new(move |_| {
        drop(keep);
        done();
        Ok(())
    }));
    // SAFETY: the web view, stream and handler are live COM objects; WebView2 calls the handler on this thread.
    unsafe { webview.webview().CapturePreview(format, &stream, &handler) }.is_ok()
}

#[cfg(not(windows))]
fn capture(_webview: &wry::WebView, _path: &str, _done: Box<dyn FnOnce()>) -> bool {
    say_err("SARSA_WINDOW_SHOT is only supported on Windows");
    false
}
