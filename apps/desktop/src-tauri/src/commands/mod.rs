//! Thin Tauri IPC command handlers for OS shell status and overlay control.

use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, State};

use crate::platform::{
    CaptureTarget, LogicalRect, PlatformBundle, PlatformCapabilities, PlatformError,
};
use crate::sidecar::supervisor::SharedSupervisor;
use crate::sidecar::EngineStatus;

/// Label of the transparent In-Place bounding-box overlay window.
pub const OVERLAY_WINDOW_LABEL: &str = "overlay";
/// Window title matched by KWin placement scripts on KDE Plasma Wayland.
pub const OVERLAY_WINDOW_TITLE: &str = "ToucanTL Overlay";
/// Main control window title excluded during window auto-matching.
pub const MAIN_WINDOW_TITLE: &str = "ToucanTL";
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
    pub fullscreen: bool,
    pub frame_width: Option<u32>,
    pub frame_height: Option<u32>,
    pub target: Option<CaptureTarget>,
    pub target_rect: Option<LogicalRect>,
    pub placement_status: String,
    pub preset_id: String,
    pub blocks: Vec<OverlayBlock>,
    pub style: OverlayStyle,
}

impl Default for OverlayStatePayload {
    fn default() -> Self {
        Self {
            visible: false,
            // Default locked (click-through) so the overlay never blocks games/readers.
            click_through: true,
            always_on_top: true,
            fullscreen: false,
            frame_width: None,
            frame_height: None,
            target: None,
            target_rect: None,
            placement_status: "none".to_string(),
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
    pub supervisor: SharedSupervisor,
    pub overlay_state: Mutex<OverlayStatePayload>,
}

/// Serializable status snapshot sent to the Web UI.
#[derive(Debug, Clone, Serialize)]
pub struct AppStatusSnapshot {
    pub version: &'static str,
    pub engine_status: EngineStatus,
    pub capabilities: PlatformCapabilities,
}

/// Applies click-through state directly to the overlay window (no-op if window missing).
pub(crate) fn apply_click_through(app: &AppHandle, enabled: bool) {
    if let Some(window) = app.get_webview_window(OVERLAY_WINDOW_LABEL) {
        if let Err(err) = window.set_ignore_cursor_events(enabled) {
            eprintln!("[overlay] set_ignore_cursor_events({enabled}) failed: {err}");
        }
    }
}

fn current_click_through(app: &AppHandle) -> bool {
    app.try_state::<AppState>()
        .and_then(|s| s.overlay_state.lock().ok().map(|g| g.click_through))
        .unwrap_or(true)
}

/// Helper that schedules KWin/compositor placement slightly after `window.show()`
/// so Wayland has mapped the surface, and re-applies click-through afterward
/// because GTK/Wayland can reset input regions on move or resize.
pub(crate) fn schedule_place_overlay(
    app: AppHandle,
    platform: Arc<PlatformBundle>,
    rect: LogicalRect,
    keep_above: bool,
) {
    thread::spawn(move || {
        for delay_ms in [50_u64, 160_u64] {
            thread::sleep(Duration::from_millis(delay_ms));
            if let Err(err) = platform
                .overlay
                .place_overlay(OVERLAY_WINDOW_TITLE, rect, keep_above)
            {
                eprintln!("[overlay] place_overlay skipped: {err}");
                break;
            }
            apply_click_through(&app, current_click_through(&app));
        }
    });
}

/// Helper that attempts to match a single open window by logical/physical size on Wayland
/// and re-applies click-through afterward.
pub(crate) fn schedule_auto_place_window(
    app: AppHandle,
    platform: Arc<PlatformBundle>,
    width: u32,
    height: u32,
    keep_above: bool,
) {
    thread::spawn(move || {
        for delay_ms in [60_u64, 200_u64] {
            thread::sleep(Duration::from_millis(delay_ms));
            if let Err(err) = platform.overlay.auto_place_on_window_size(
                OVERLAY_WINDOW_TITLE,
                MAIN_WINDOW_TITLE,
                width,
                height,
                keep_above,
            ) {
                eprintln!("[overlay] auto_place_on_window_size skipped: {err}");
                break;
            }
            apply_click_through(&app, current_click_through(&app));
        }
    });
}

/// Returns the current shell version, Python engine status, and OS capabilities.
#[tauri::command]
pub fn get_app_status(state: State<'_, AppState>) -> AppStatusSnapshot {
    AppStatusSnapshot {
        version: env!("CARGO_PKG_VERSION"),
        engine_status: state.supervisor.current_status(),
        capabilities: state.platform.capabilities.clone(),
    }
}

/// Opens the compositor's interactive window picker (KDE KWin) and snaps the overlay to it.
#[tauri::command]
pub async fn snap_overlay_to_picked_window(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<Option<LogicalRect>, String> {
    let platform = Arc::clone(&state.platform);
    let pick_result =
        tauri::async_runtime::spawn_blocking(move || platform.overlay.pick_window_rect())
            .await
            .map_err(|err| format!("window picker task failed: {err}"))?;

    let rect = match pick_result {
        Ok(rect) => rect,
        Err(PlatformError::Cancelled) => return Ok(None),
        Err(err) => return Err(err.to_string()),
    };

    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;
    let _ = window.set_fullscreen(false);
    let _ = window.show();

    let (keep_above, click_through, snapshot) = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        guard.visible = true;
        guard.fullscreen = false;
        guard.target_rect = Some(rect);
        guard.placement_status = "snapped".to_string();
        (guard.always_on_top, guard.click_through, guard.clone())
    };

    apply_click_through(&app, click_through);
    schedule_place_overlay(app.clone(), Arc::clone(&state.platform), rect, keep_above);
    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(Some(rect))
}

/// Re-applies the last known target monitor or snapped window rectangle to the overlay.
#[tauri::command]
pub fn resnap_overlay(app: AppHandle, state: State<'_, AppState>) -> Result<(), String> {
    let (target_rect, keep_above, click_through, snapshot) = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        let Some(rect) = guard.target_rect else {
            return Err("no target screen or window geometry saved yet".to_string());
        };
        guard.visible = true;
        guard.fullscreen = false;
        (
            rect,
            guard.always_on_top,
            guard.click_through,
            guard.clone(),
        )
    };

    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;
    let _ = window.set_fullscreen(false);
    let _ = window.show();
    apply_click_through(&app, click_through);

    schedule_place_overlay(
        app.clone(),
        Arc::clone(&state.platform),
        target_rect,
        keep_above,
    );
    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(())
}

/// Toggles fullscreen monitor fill on the `overlay` window for monitor/borderless capture.
#[tauri::command]
pub fn set_overlay_fullscreen(
    app: AppHandle,
    state: State<'_, AppState>,
    enabled: bool,
) -> Result<(), String> {
    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;

    let (target_rect, keep_above, click_through, snapshot) = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        guard.fullscreen = enabled;
        if enabled {
            guard.visible = true;
        }
        (
            guard.target_rect,
            guard.always_on_top,
            guard.click_through,
            guard.clone(),
        )
    };

    if enabled {
        let _ = window.show();
        apply_click_through(&app, click_through);
        if let Some(rect) = target_rect {
            if state.platform.capabilities.overlay_auto_placement {
                schedule_place_overlay(app.clone(), Arc::clone(&state.platform), rect, keep_above);
                app.emit(OVERLAY_STATE_EVENT, snapshot)
                    .map_err(|err| err.to_string())?;
                return Ok(());
            }
        }
    }

    window
        .set_fullscreen(enabled)
        .map_err(|err| err.to_string())?;
    apply_click_through(&app, click_through);

    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(())
}

/// Resizes the `overlay` window to match the captured stream's exact pixel dimensions.
#[tauri::command]
pub fn fit_overlay_to_source(app: AppHandle, state: State<'_, AppState>) -> Result<(), String> {
    let (size, target_rect, keep_above) = {
        let guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        let dims = match (
            guard.target.as_ref().and_then(|t| t.width),
            guard.target.as_ref().and_then(|t| t.height),
        ) {
            (Some(w), Some(h)) if w > 0 && h > 0 => (w, h, true),
            _ => match (guard.frame_width, guard.frame_height) {
                (Some(w), Some(h)) if w > 0 && h > 0 => (w, h, false),
                _ => return Err("no captured frame size available yet".to_string()),
            },
        };
        (dims, guard.target_rect, guard.always_on_top)
    };

    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;
    let _ = window.set_fullscreen(false);
    if size.2 {
        window
            .set_size(tauri::LogicalSize::new(size.0 as f64, size.1 as f64))
            .map_err(|err| err.to_string())?;
    } else {
        window
            .set_size(tauri::PhysicalSize::new(size.0, size.1))
            .map_err(|err| err.to_string())?;
    }

    if let Some(rect) = target_rect {
        if state.platform.capabilities.overlay_auto_placement {
            schedule_place_overlay(app.clone(), Arc::clone(&state.platform), rect, keep_above);
        }
    }
    apply_click_through(&app, current_click_through(&app));

    let snapshot = {
        let mut guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        guard.fullscreen = false;
        guard.clone()
    };

    app.emit(OVERLAY_STATE_EVENT, snapshot)
        .map_err(|err| err.to_string())?;
    Ok(())
}

/// Minimizes the `main` control window so it stays out of the way while watching.
#[tauri::command]
pub fn minimize_main_window(app: AppHandle) -> Result<(), String> {
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "main window not found".to_string())?;
    window.minimize().map_err(|err| err.to_string())
}

/// Starts persistent Wayland ScreenCast streaming and OCR in the Python engine.
#[tauri::command]
pub fn start_stream_watch(
    app: AppHandle,
    state: State<'_, AppState>,
    lang: String,
    fps: u32,
) -> Result<u64, String> {
    let params = serde_json::json!({ "lang": lang, "fps": fps });
    state
        .supervisor
        .send_command(&app, "start_watch", Some(params))
}

/// Stops the active Wayland ScreenCast stream and clears live overlay blocks.
#[tauri::command]
pub fn stop_stream_watch(app: AppHandle, state: State<'_, AppState>) -> Result<u64, String> {
    state.supervisor.send_command(&app, "stop_watch", None)
}

/// Requests current non-secret translation config from the Python engine.
#[tauri::command]
pub fn get_translation_config(app: AppHandle, state: State<'_, AppState>) -> Result<u64, String> {
    state
        .supervisor
        .send_command(&app, "get_translation_config", None)
}

/// Updates translation settings (and optional OS keyring API key) in the Python engine.
#[tauri::command]
pub fn set_translation_config(
    app: AppHandle,
    state: State<'_, AppState>,
    params: serde_json::Value,
) -> Result<u64, String> {
    state
        .supervisor
        .send_command(&app, "set_translation_config", Some(params))
}

/// Deletes the saved translation API key from the OS keyring via the Python engine.
#[tauri::command]
pub fn clear_translation_key(app: AppHandle, state: State<'_, AppState>) -> Result<u64, String> {
    state
        .supervisor
        .send_command(&app, "clear_translation_key", None)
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

    let (is_locked, target_rect, keep_above) = {
        let guard = state
            .overlay_state
            .lock()
            .map_err(|_| "overlay state lock poisoned".to_string())?;
        (guard.click_through, guard.target_rect, guard.always_on_top)
    };

    if visible {
        window.show().map_err(|err| err.to_string())?;
        apply_click_through(&app, is_locked);
        if let Some(rect) = target_rect {
            if state.platform.capabilities.overlay_auto_placement {
                schedule_place_overlay(app.clone(), Arc::clone(&state.platform), rect, keep_above);
            }
        }
        // Only focus when unlocked so click-through mode never steals focus.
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

/// Toggles always-on-top stacking hint on the `overlay` window (uses KWin `keepAbove` on KDE Wayland).
#[tauri::command]
pub fn set_overlay_always_on_top(
    app: AppHandle,
    state: State<'_, AppState>,
    enabled: bool,
) -> Result<(), String> {
    let window = app
        .get_webview_window(OVERLAY_WINDOW_LABEL)
        .ok_or_else(|| "overlay window not found".to_string())?;

    let _ = window.set_always_on_top(enabled);
    if state.platform.capabilities.overlay_auto_placement {
        let platform = Arc::clone(&state.platform);
        thread::spawn(move || {
            let _ = platform
                .overlay
                .set_keep_above(OVERLAY_WINDOW_TITLE, enabled);
        });
    }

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
