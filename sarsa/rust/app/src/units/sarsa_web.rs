//! Glue from the front door to `sarsa-web`: the whole request goes to the port of server.py, which answers with
//! the status, headers and body the Flask app gives.

use std::collections::HashMap;

use axum::extract::Request;
use axum::response::Response;

/// `route` is the route as wired (`GET /users/{id}`, or `*`), `params` its path parameters: sarsa-web routes the
/// request itself, the way Werkzeug does, so neither is needed here.
pub async fn handle(_route: &str, _params: HashMap<String, String>, req: Request) -> Response {
    sarsa_web::serve(req).await
}
