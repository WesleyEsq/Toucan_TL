//! ToucanTL Tauri v2 desktop shell root.
//!
//! Rust owns OS windowing (transparent click-through overlays, capture exclusion),
//! global hotkeys, and supervising the persistent Python engine CLI (`toucantl-engine serve`).
//! Capture, OCR, translation, context, and storage live in `apps/engine/`.

pub mod commands;
pub mod platform;
pub mod sidecar;

use std::sync::Arc;

use commands::{get_app_status, AppState};
use platform::create_platform_bundle;
use sidecar::EngineStatus;

/// Builds and launches the Tauri desktop application.
pub fn run() {
    let platform = create_platform_bundle();
    let state = AppState {
        platform: Arc::new(platform),
        engine_status: EngineStatus::Stopped,
    };

    tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![get_app_status])
        .run(tauri::generate_context!())
        .expect("failed to run ToucanTL Tauri application");
}
