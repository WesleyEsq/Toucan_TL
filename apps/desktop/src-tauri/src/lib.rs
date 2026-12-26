//! ToucanTL Tauri v2 desktop shell root.
//!
//! Rust owns OS windowing (transparent click-through overlays, capture exclusion),
//! global hotkeys, and supervising the persistent Python engine CLI (`toucantl-engine serve`).
//! Capture, OCR, translation, context, and storage live in `apps/engine/`.

pub mod commands;
pub mod platform;
pub mod sidecar;

use std::sync::{Arc, Mutex};

use commands::{
    get_app_status, get_overlay_state, publish_overlay_state, set_overlay_always_on_top,
    set_overlay_click_through, set_overlay_visible, AppState, OverlayStatePayload,
};
use platform::create_platform_bundle;
use sidecar::EngineStatus;

/// Builds and launches the Tauri desktop application.
pub fn run() {
    let platform = create_platform_bundle();
    let state = AppState {
        platform: Arc::new(platform),
        engine_status: EngineStatus::Stopped,
        overlay_state: Mutex::new(OverlayStatePayload::default()),
    };

    tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![
            get_app_status,
            get_overlay_state,
            publish_overlay_state,
            set_overlay_visible,
            set_overlay_click_through,
            set_overlay_always_on_top
        ])
        .run(tauri::generate_context!())
        .expect("failed to run ToucanTL Tauri application");
}
