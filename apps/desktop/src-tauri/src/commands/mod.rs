//! Thin Tauri IPC command handlers and serializable snapshot payloads.

use std::sync::Arc;

use serde::Serialize;
use tauri::State;

use crate::core::types::{SessionId, SessionState};
use crate::platform::{PlatformBundle, PlatformCapabilities};

/// Shared application state managed by Tauri.
pub struct AppState {
    pub platform: Arc<PlatformBundle>,
    pub session_id: SessionId,
    pub session_state: SessionState,
}

/// Serializable status snapshot sent to the Web UI.
#[derive(Debug, Clone, Serialize)]
pub struct AppStatusSnapshot {
    pub version: &'static str,
    pub session_id: u64,
    pub session_state: SessionState,
    pub capabilities: PlatformCapabilities,
}

/// Returns the current application version, session state, and platform capabilities.
#[tauri::command]
pub fn get_app_status(state: State<'_, AppState>) -> AppStatusSnapshot {
    AppStatusSnapshot {
        version: env!("CARGO_PKG_VERSION"),
        session_id: state.session_id.0,
        session_state: state.session_state.clone(),
        capabilities: state.platform.capabilities.clone(),
    }
}
