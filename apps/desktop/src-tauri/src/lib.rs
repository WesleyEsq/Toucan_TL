//! ToucanTL desktop library root and Composition Root.

pub mod commands;
pub mod core;
pub mod ocr;
pub mod platform;
pub mod providers;
pub mod storage;

use std::sync::Arc;

use commands::{get_app_status, AppState};
use core::types::{SessionId, SessionState};
use platform::create_platform_bundle;

/// Builds and launches the Tauri desktop application.
pub fn run() {
    let platform = create_platform_bundle();
    let state = AppState {
        platform: Arc::new(platform),
        session_id: SessionId(1),
        session_state: SessionState::Idle,
    };

    tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![get_app_status])
        .run(tauri::generate_context!())
        .expect("failed to run ToucanTL Tauri application");
}
