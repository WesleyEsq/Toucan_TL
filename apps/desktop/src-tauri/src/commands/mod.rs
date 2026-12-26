//! Thin Tauri IPC command handlers for OS shell status and overlay control.

use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, State};

use crate::platform::{PlatformBundle, PlatformCapabilities};
use crate::sidecar::EngineStatus;

/// Label of the transparent In-Place bounding-box overlay window.
pub const OVERLAY_WINDOW_LABEL: &str = "overlay";
/// Event emitted to the overlay window whenever active boxes, style, or lock flags change.
pub const OVERLAY_STATE_EVENT: &str = "overlay_state_updated";

/// Normalized rectangle in `[0.0, 1.0]` coordinates relative to the overlay surface.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct NormalizedRect {
    pub x: f32,
    pub y: f32,
    pub width: f32,
    pub height: f32,
}

/// Single translated text block rendered by the In-Place overlay window.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OverlayBlock {
    pub id: String,
    pub text: String,
    pub source_text: String,
    pub bbox: NormalizedRect,
    pub orientation: String,
    pub backdrop_hex: String,
}

/// Visual tuning options shared between the control window and overlay window.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OverlayStyle {
    pub padding_px: u32,
    pub font_scale: f32,
    pub backdrop_opacity: f32,
    pub show_outlines: bool,
    pub border_radius_px: u32,
}

/// Full overlay payload synced across `main` and `overlay` windows.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OverlayStatePayload {
    pub visible: bool,
    pub click_through: bool,
    pub always_on_top: bool,
    pub preset_id: String,
    pub blocks: Vec<OverlayBlock>,
    pub style: OverlayStyle,
}

impl Default for OverlayStatePayload {
    fn default() -> Self {
        Self {
            visible: false,
            click_through: false,
            always_on_top: true,
            preset_id: "vn_dialogue".to_string(),
            blocks: Vec::new(),
            style: OverlayStyle {
                padding_px: 8,
                font_scale: 1.0,
                backdrop_opacity: 1.0,
                show_outlines: false,
                border_radius_px: 6,
            },
        }
    }
}

/// Shared shell state managed by Tauri.
pub struct AppState {
    pub platform: Arc<PlatformBundle>,
    pub engine_status: EngineStatus,
    pub overlay_state: Mutex<OverlayStatePayload>,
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

/// Returns the latest overlay payload so a freshly opened overlay window stays in sync.
#[tauri::command]
pub fn get_overlay_state(state: State<'_, AppState>) -> Result<OverlayStatePayload, String> {
    let guard = state
        .overlay_state
        .lock()
        .map_err(|_| "overlay state lock poisoned".to_string())?;
    Ok(guard.clone())
}

/// Stores and broadcasts updated overlay blocks/style from `main` to `overlay`.
#[tauri::command]
pub fn publish_overlay_state(
    app: AppHandle,
    state: State<'_, AppState>,
    payload: OverlayStatePayload,
) -> Result<(), String> {
    {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        *guard = payload.clone();
    }
    app.emit(OVERLAY_STATE_EVENT, payload)
        .map_err(|err| err.to_string())?;
    Ok(())
}

/// Shows or hides the transparent `overlay` window and updates shared visibility state.
#[tauri::command]
pub fn set_overlay_visible(
    app: AppHandle,
    state: State<'_, AppState>,
    visible: bool,
) -> Result<(), String> {
    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;

    if visible {
        window.show().map_err(|err| err.to_string())?;
        // Only focus when unlocked so click-through mode never steals focus.
        let is_locked = state
            .overlay_state
            .lock()
            .map(|g| g.click_through)
            .unwrap_or(false);
        if !is_locked {
            let _ = window.set_focus();
        }
    } else {
        window.hide().map_err(|err| err.to_string())?;
    }

    let snapshot = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        guard.visible = visible;
        guard.clone()
    };

    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(())
}

/// Enables or disables mouse click-through on the `overlay` window.
#[tauri::command]
pub fn set_overlay_click_through(
    app: AppHandle,
    state: State<'_, AppState>,
    enabled: bool,
) -> Result<(), String> {
    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;

    window
        .set_ignore_cursor_events(enabled)
        .map_err(|err| err.to_string())?;

    let snapshot = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        guard.click_through = enabled;
        guard.clone()
    };

    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(())
}

/// Toggles always-on-top stacking hint on the `overlay` window (compositor-dependent on Wayland).
#[tauri::command]
pub fn set_overlay_always_on_top(
    app: AppHandle,
    state: State<'_, AppState>,
    enabled: bool,
) -> Result<(), String> {
    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;

    window
        .set_always_on_top(enabled)
        .map_err(|err| err.to_string())?;

    let snapshot = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        guard.always_on_top = enabled;
        guard.clone()
    };

    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(())
}
