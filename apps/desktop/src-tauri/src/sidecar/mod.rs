// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

//! Persistent NDJSON stdio protocol types and subprocess supervisor for `toucantl-engine serve`.

pub mod supervisor;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use thiserror::Error;

/// Errors raised while framing or communicating with the Python engine sidecar.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum SidecarError {
    #[error("failed to serialize engine request: {0}")]
    Serialize(String),
    #[error("failed to parse engine stdout line: {0}")]
    Deserialize(String),
}

/// Lifecycle state of the supervised Python engine subprocess.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum EngineStatus {
    Stopped,
    Starting,
    Ready { version: String },
    Error { message: String },
}

/// Outbound NDJSON command written to `toucantl-engine serve` stdin.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EngineRequest {
    pub id: u64,
    pub method: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub params: Option<Value>,
}

/// Structured error returned inside an `EngineResponse`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EngineErrorPayload {
    pub code: String,
    pub message: String,
}

/// Inbound NDJSON line read from `toucantl-engine serve` stdout.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum EngineMessage {
    Event {
        event: String,
        payload: Value,
    },
    Response {
        id: Option<u64>,
        ok: bool,
        #[serde(default)]
        result: Option<Value>,
        #[serde(default)]
        error: Option<EngineErrorPayload>,
    },
}

/// Serializes an `EngineRequest` into a single newline-terminated NDJSON frame.
pub fn encode_request(request: &EngineRequest) -> Result<String, SidecarError> {
    let mut line =
        serde_json::to_string(request).map_err(|err| SidecarError::Serialize(err.to_string()))?;
    line.push('\n');
    Ok(line)
}

/// Parses one NDJSON stdout line emitted by `toucantl-engine serve`.
pub fn decode_message(line: &str) -> Result<EngineMessage, SidecarError> {
    serde_json::from_str(line.trim()).map_err(|err| SidecarError::Deserialize(err.to_string()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn encodes_ndjson_request_as_single_line() {
        let req = EngineRequest {
            id: 42,
            method: "ping".to_string(),
            params: None,
        };
        let encoded = encode_request(&req).expect("request should serialize");
        assert!(encoded.ends_with('\n'));
        assert_eq!(encoded.lines().count(), 1);
        assert!(encoded.contains("\"method\":\"ping\""));
    }

    #[test]
    fn decodes_ready_event_and_ok_response() {
        let ready = decode_message(r#"{"event":"engine_ready","payload":{"version":"0.1.0"}}"#)
            .expect("event should parse");
        assert_eq!(
            ready,
            EngineMessage::Event {
                event: "engine_ready".to_string(),
                payload: json!({ "version": "0.1.0" }),
            }
        );

        let resp = decode_message(r#"{"id":1,"ok":true,"result":{"pong":true}}"#)
            .expect("response should parse");
        assert_eq!(
            resp,
            EngineMessage::Response {
                id: Some(1),
                ok: true,
                result: Some(json!({ "pong": true })),
                error: None,
            }
        );
    }

    #[test]
    fn decodes_structured_error_response() {
        let resp = decode_message(
            r#"{"id":9,"ok":false,"error":{"code":"unknown_method","message":"nope"}}"#,
        )
        .expect("error response should parse");
        assert_eq!(
            resp,
            EngineMessage::Response {
                id: Some(9),
                ok: false,
                result: None,
                error: Some(EngineErrorPayload {
                    code: "unknown_method".to_string(),
                    message: "nope".to_string(),
                }),
            }
        );
    }
}
