mod original;
mod units;

use std::net::SocketAddr;

use axum::serve::ListenerExt;
use original::shutdown_signal;

/// fixture/serve.py, which this binary stands in for: data from fixture/home in the working directory, the date
/// pinned, no browser, no pointer file, Gisa off unless OLLAMA_HOST says otherwise. Set before the original starts,
/// so both answer from the same home.
fn serve_env() {
    let home = std::env::var("SARSA_HOME")
        .ok()
        .filter(|h| !h.is_empty())
        .unwrap_or_else(|| "fixture/home".into());
    let home = std::path::absolute(&home).unwrap_or_else(|_| home.into());
    let mut vars: Vec<(&str, std::ffi::OsString)> = vec![
        ("SARSA_HOME", home.into_os_string()),
        (
            "SARSA_PORT",
            std::env::var("PORT")
                .unwrap_or_else(|_| "5077".into())
                .into(),
        ),
        ("SARSA_NO_BROWSER", "1".into()),
        ("SARSA_NO_POINTER", "1".into()),
    ];
    if std::env::var_os("SARSA_TODAY").is_none() {
        vars.push(("SARSA_TODAY", "2026-11-29".into()));
    }
    if std::env::var_os("OLLAMA_HOST").is_none() {
        vars.push(("OLLAMA_HOST", "http://127.0.0.1:9".into()));
    }
    for (k, v) in vars {
        // SAFETY: called first thing in main, before the runtime or any other thread exists, so nothing reads the
        // environment concurrently.
        unsafe { std::env::set_var(k, v) };
    }
    sarsa_core::store::ensure_home(None, false);
}

fn main() {
    serve_env();
    tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .expect("starting the runtime")
        .block_on(run());
}

async fn run() {
    original::report_fallbacks();
    let original = original::Original::start().await;
    let app = units::router().with_state(original.clone());
    let port = std::env::var("PORT")
        .ok()
        .and_then(|p| p.parse().ok())
        .unwrap_or(8080);
    let listener = tokio::net::TcpListener::bind(SocketAddr::from(([127, 0, 0, 1], port)))
        .await
        .expect("binding the port");
    let listener = listener.tap_io(|tcp| {
        let _ = tcp.set_nodelay(true);
    });
    let serving = axum::serve(listener, app).with_graceful_shutdown(shutdown_signal());
    tokio::select! {
        served = std::future::IntoFuture::into_future(serving) => served.expect("serving"),
        () = async {
            shutdown_signal().await;
            tokio::time::sleep(std::time::Duration::from_secs(10)).await;
        } => {}
    }
    original.stop();
}
