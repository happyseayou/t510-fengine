use axum::{body::Body, extract::Request, http::HeaderValue, middleware::Next, response::Response};
use http_body::{Body as HttpBody, Frame, SizeHint};
use std::{
    pin::Pin,
    sync::atomic::{AtomicU64, Ordering},
    task::{Context, Poll},
    time::{Instant, SystemTime, UNIX_EPOCH},
};
use tracing::Instrument;

tokio::task_local! { static REQUEST_ID: String; }
static SEQUENCE: AtomicU64 = AtomicU64::new(1);

pub(super) fn current_id() -> Option<String> {
    REQUEST_ID.try_with(Clone::clone).ok()
}

pub(super) async fn scope<F: std::future::Future>(id: Option<String>, future: F) -> F::Output {
    match id {
        Some(id) => REQUEST_ID.scope(id, future).await,
        None => future.await,
    }
}

pub(super) async fn observe(request: Request, next: Next) -> Response {
    let id = request
        .headers()
        .get("x-request-id")
        .and_then(|v| v.to_str().ok())
        .filter(|v| {
            !v.is_empty()
                && v.len() <= 96
                && v.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
        })
        .map(str::to_owned)
        .unwrap_or_else(|| {
            format!(
                "t510-{:x}-{:x}",
                SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap_or_default()
                    .as_millis(),
                SEQUENCE.fetch_add(1, Ordering::Relaxed)
            )
        });
    let span = tracing::info_span!("board_http", request_id=%id, method=%request.method(), path=%request.uri().path());
    let started = Instant::now();
    let mut response = REQUEST_ID
        .scope(
            id.clone(),
            async {
                tracing::info!("HTTP request received");
                let response = next.run(request).await;
                tracing::info!(
                    status = response.status().as_u16(),
                    elapsed_ms = started.elapsed().as_millis() as u64,
                    "HTTP response generated"
                );
                response
            }
            .instrument(span.clone()),
        )
        .await;
    response
        .headers_mut()
        .insert("x-request-id", HeaderValue::from_str(&id).unwrap());
    let (parts, body) = response.into_parts();
    Response::from_parts(
        parts,
        Body::new(LoggedBody {
            body,
            span,
            started,
            bytes: 0,
            complete: false,
        }),
    )
}

// Completion means Hyper consumed the response body. TCP acknowledgement and
// client receipt are established by the peer logs or a packet capture.
struct LoggedBody {
    body: Body,
    span: tracing::Span,
    started: Instant,
    bytes: usize,
    complete: bool,
}

impl HttpBody for LoggedBody {
    type Data = axum::body::Bytes;
    type Error = axum::Error;

    fn poll_frame(
        mut self: Pin<&mut Self>,
        context: &mut Context<'_>,
    ) -> Poll<Option<Result<Frame<Self::Data>, Self::Error>>> {
        let polled = Pin::new(&mut self.body).poll_frame(context);
        match &polled {
            Poll::Ready(Some(Ok(frame))) => {
                self.bytes += frame.data_ref().map_or(0, |data| data.len());
            }
            Poll::Ready(Some(Err(error))) => {
                tracing::warn!(parent: &self.span, %error, "HTTP response body failed");
            }
            _ => {}
        }
        if !self.complete && (matches!(polled, Poll::Ready(None)) || self.body.is_end_stream()) {
            self.complete = true;
            tracing::info!(parent: &self.span, bytes=self.bytes, elapsed_ms=self.started.elapsed().as_millis() as u64,
                "HTTP response body consumed");
        }
        polled
    }

    fn is_end_stream(&self) -> bool {
        self.body.is_end_stream()
    }
    fn size_hint(&self) -> SizeHint {
        self.body.size_hint()
    }
}

impl Drop for LoggedBody {
    fn drop(&mut self) {
        if !self.complete {
            tracing::info!(parent: &self.span, bytes=self.bytes, elapsed_ms=self.started.elapsed().as_millis() as u64,
                "HTTP response body dropped before completion");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{routing::get, Json, Router};
    use http_body_util::BodyExt;
    use tower::ServiceExt;

    #[tokio::test]
    async fn correlation_survives_concurrent_requests_and_body_delivery() {
        let app = Router::new()
            .route(
                "/",
                get(|| async {
                let id = tokio::spawn(scope(current_id(), async {
                    tokio::task::yield_now().await;
                    current_id().unwrap()
                })).await.unwrap();
                Json(serde_json::json!({"request_id":id}))
                }),
            )
            .layer(axum::middleware::from_fn(observe));
        let call = |id: &'static str| {
            let app = app.clone();
            async move {
                let request = Request::builder()
                    .uri("/")
                    .header("x-request-id", id)
                    .body(Body::empty())
                    .unwrap();
                let response = app.oneshot(request).await.unwrap();
                assert_eq!(response.headers()["x-request-id"], id);
                let body = response.into_body().collect().await.unwrap().to_bytes();
                assert_eq!(
                    serde_json::from_slice::<serde_json::Value>(&body).unwrap()["request_id"],
                    id
                );
            }
        };
        tokio::join!(call("hub-read-1"), call("hub-read-130"));
    }
}
