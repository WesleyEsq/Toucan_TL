//! Thin Tauri IPC command handlers for OS shell status and window actions.

use std::sync::Arc;

use serde::Serialize;
use tauri::State;

use crate::platform::{PlatformBundle, PlatformCapabilities};
use crate::sidecar::EngineStatus;

/// Shared shell state managed by Tauri.
pub struct AppState {
    pub platform: Arc<PlatformBundle>,
    pub engine_status: EngineStatus,
}

/// Serializable status snapshot sent to the Web UI.
#[derive(Debug, Clone, Serialize)]
pub struct AppStatusSnapshot {
    pub version: &'static str,
    pub engine_status: EngineStatus,
    pub capabilities: PlatformCapabilities,
}

/// Returns the current shell version, Python engine status, and OS capabilities.
#[tauri::command]
pub fn get_app_status(state: State<'_, AppState>) -> AppStatusSnapshot {
    AppStatusSnapshot {
        version: env!("CARGO_PKG_VERSION"),
        engine_status: state.engine_status.clone(),
        capabilities: state.platform.capabilities.clone(),
    }
}
