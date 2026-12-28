// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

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
    begin_region_select, cancel_hymt3_download, cancel_region_select, clear_translation_key,
    download_hymt3, fit_overlay_to_source, get_app_status, get_overlay_state,
    get_translation_config, minimize_main_window, publish_overlay_state, resnap_overlay,
    set_capture_region, set_overlay_always_on_top, set_overlay_click_through,
    set_overlay_fullscreen, set_overlay_visible, set_translation_config,
    snap_overlay_to_picked_window, start_stream_watch, stop_stream_watch, AppState,
    OverlayStatePayload,
};
use platform::create_platform_bundle;
use sidecar::supervisor::EngineSupervisor;
use tauri::RunEvent;

/// Builds and launches the Tauri desktop application.
pub fn run() {
    let platform = create_platform_bundle();
    let supervisor = Arc::new(EngineSupervisor::default());
    let exit_supervisor = Arc::clone(&supervisor);
    let state = AppState {
        platform: Arc::new(platform),
        supervisor,
        overlay_state: Mutex::new(OverlayStatePayload::default()),
    };

    let app = tauri::Builder::default()
        .manage(state)
        .invoke_handler(tauri::generate_handler![
            get_app_status,
            get_overlay_state,
            publish_overlay_state,
            set_overlay_visible,
            set_overlay_click_through,
            set_overlay_always_on_top,
            set_overlay_fullscreen,
            fit_overlay_to_source,
            snap_overlay_to_picked_window,
            resnap_overlay,
            begin_region_select,
            cancel_region_select,
            set_capture_region,
            minimize_main_window,
            start_stream_watch,
            stop_stream_watch,
            get_translation_config,
            set_translation_config,
            clear_translation_key,
            download_hymt3,
            cancel_hymt3_download
        ])
        .build(tauri::generate_context!())
        .expect("failed to build ToucanTL Tauri application");

    app.run(move |_handle, event| {
        if matches!(event, RunEvent::Exit) {
            exit_supervisor.shutdown();
        }
    });
}
