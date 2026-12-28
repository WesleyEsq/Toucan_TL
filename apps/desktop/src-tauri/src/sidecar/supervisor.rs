// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

//! Subprocess supervisor for the persistent `toucantl-engine serve` NDJSON CLI.

use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager};

use crate::commands::{
    apply_click_through, schedule_auto_place_window, schedule_place_overlay, AppState,
    OverlayBlock, OVERLAY_STATE_EVENT, OVERLAY_WINDOW_LABEL,
};
use crate::platform::CaptureTarget;

use super::{decode_message, encode_request, EngineMessage, EngineRequest, EngineStatus};

/// Event emitted to all Tauri windows when the Python engine lifecycle changes.
pub const ENGINE_STATUS_EVENT: &str = "engine_status_changed";
/// Event emitted to all Tauri windows when the Python engine updates session state.
pub const SESSION_UPDATED_EVENT: &str = "session_updated";
/// Event emitted when non-secret translation config changes or is requested.
pub const TRANSLATION_CONFIG_EVENT: &str = "translation_config_updated";
/// Event emitted with streaming progress while downloading `Hy-MT3-1.8B` / `llama-server`.
pub const HYMT3_PROGRESS_EVENT: &str = "hymt3_download_progress";
/// Event emitted when a sidecar RPC returns an error (surfaced to UI without logging secrets).
pub const ENGINE_ERROR_EVENT: &str = "engine_error";

struct RunningProcess {
    child: Child,
    stdin: ChildStdin,
}

/// Thread-safe handle managing at most one persistent `toucantl-engine serve` child.
pub struct EngineSupervisor {
    process: Mutex<Option<RunningProcess>>,
    pending_methods: Mutex<HashMap<u64, String>>,
    next_id: AtomicU64,
    pub status: Mutex<EngineStatus>,
}

impl Default for EngineSupervisor {
    fn default() -> Self {
        Self {
            process: Mutex::new(None),
            pending_methods: Mutex::new(HashMap::new()),
            next_id: AtomicU64::new(1),
            status: Mutex::new(EngineStatus::Stopped),
        }
    }
}

fn resolve_engine_command() -> PathBuf {
    if let Ok(explicit) = std::env::var("TOUCANTL_ENGINE_BIN") {
        let path = PathBuf::from(explicit);
        if path.exists() {
            return path;
        }
    }

    // In dev builds, `CARGO_MANIFEST_DIR` always points to `apps/desktop/src-tauri`.
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let manifest_candidates = [
        manifest_dir.join("../../engine/.venv/bin/toucantl-engine"),
        manifest_dir.join("../../engine/.venv/Scripts/toucantl-engine.exe"),
    ];
    for candidate in manifest_candidates {
        if candidate.exists() {
            return candidate;
        }
    }

    let cwd_candidates = [
        "../../engine/.venv/bin/toucantl-engine",
        "../engine/.venv/bin/toucantl-engine",
        "apps/engine/.venv/bin/toucantl-engine",
        "../../engine/.venv/Scripts/toucantl-engine.exe",
        "../engine/.venv/Scripts/toucantl-engine.exe",
        "apps/engine/.venv/Scripts/toucantl-engine.exe",
    ];
    for candidate in cwd_candidates {
        let path = PathBuf::from(candidate);
        if path.exists() {
            return path;
        }
    }

    // Fallback to PATH lookup for packaged installs.
    PathBuf::from("toucantl-engine")
}

impl EngineSupervisor {
    /// Returns the current engine lifecycle status snapshot.
    pub fn current_status(&self) -> EngineStatus {
        self.status
            .lock()
            .map(|g| g.clone())
            .unwrap_or(EngineStatus::Error {
                message: "status lock poisoned".to_string(),
            })
    }

    fn set_status(&self, app: &AppHandle, next: EngineStatus) {
        if let Ok(mut guard) = self.status.lock() {
            *guard = next.clone();
        }
        let _ = app.emit(ENGINE_STATUS_EVENT, next);
    }

    /// Starts `toucantl-engine serve` if not already running.
    pub fn ensure_started(&self, app: &AppHandle) -> Result<(), String> {
        let mut proc_guard = self
            .process
            .lock()
            .map_err(|_| "engine process lock poisoned".to_string())?;

        if let Some(running) = proc_guard.as_mut() {
            if running.child.try_wait().ok().flatten().is_none() {
                return Ok(());
            }
            *proc_guard = None;
        }

        let bin = resolve_engine_command();
        self.set_status(app, EngineStatus::Starting);

        let mut child = Command::new(&bin)
            .arg("serve")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|err| {
                let msg = format!("failed to launch {}: {err}", bin.display());
                self.set_status(
                    app,
                    EngineStatus::Error {
                        message: msg.clone(),
                    },
                );
                msg
            })?;

        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| "engine stdin pipe unavailable".to_string())?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "engine stdout pipe unavailable".to_string())?;
        let stderr = child.stderr.take();

        *proc_guard = Some(RunningProcess { child, stdin });
        drop(proc_guard);

        // Drain stderr so the Python process never blocks on a full pipe.
        if let Some(err_pipe) = stderr {
            thread::spawn(move || {
                let reader = BufReader::new(err_pipe);
                for line in reader.lines().map_while(Result::ok) {
                    eprintln!("[engine] {line}");
                }
            });
        }

        let app_handle = app.clone();
        thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for line in reader.lines().map_while(Result::ok) {
                let trimmed = line.trim();
                if trimmed.is_empty() {
                    continue;
                }
                match decode_message(trimmed) {
                    Ok(EngineMessage::Event { event, payload }) => {
                        handle_engine_event(&app_handle, &event, payload);
                    }
                    Ok(EngineMessage::Response {
                        id,
                        ok: true,
                        result: Some(res),
                        ..
                    }) => {
                        let method = id.and_then(|req_id| {
                            app_handle.try_state::<AppState>().and_then(|state| {
                                state
                                    .supervisor
                                    .pending_methods
                                    .lock()
                                    .ok()
                                    .and_then(|mut map| map.remove(&req_id))
                            })
                        });
                        // Only emit `translation_config_updated` from the response path for
                        // `get_translation_config`; mutating methods push the event directly.
                        if method.as_deref() == Some("get_translation_config") {
                            let _ = app_handle.emit(TRANSLATION_CONFIG_EVENT, res);
                        }
                    }
                    Ok(EngineMessage::Response {
                        id,
                        ok: false,
                        error: Some(err),
                        ..
                    }) => {
                        if let Some(req_id) = id {
                            if let Some(state) = app_handle.try_state::<AppState>() {
                                if let Ok(mut map) = state.supervisor.pending_methods.lock() {
                                    map.remove(&req_id);
                                }
                            }
                        }
                        eprintln!("[engine error] {}: {}", err.code, err.message);
                        let _ = app_handle.emit(ENGINE_ERROR_EVENT, err);
                    }
                    Ok(EngineMessage::Response { id, .. }) => {
                        if let Some(req_id) = id {
                            if let Some(state) = app_handle.try_state::<AppState>() {
                                if let Ok(mut map) = state.supervisor.pending_methods.lock() {
                                    map.remove(&req_id);
                                }
                            }
                        }
                    }
                    Err(err) => {
                        eprintln!("[engine parse error] {err} (line: {trimmed})");
                    }
                }
            }
            if let Some(state) = app_handle.try_state::<AppState>() {
                if let Ok(mut map) = state.supervisor.pending_methods.lock() {
                    map.clear();
                }
                state
                    .supervisor
                    .set_status(&app_handle, EngineStatus::Stopped);
            }
        });

        Ok(())
    }

    /// Writes a single NDJSON command line to the running engine's stdin pipe.
    pub fn send_command(
        &self,
        app: &AppHandle,
        method: &str,
        params: Option<Value>,
    ) -> Result<u64, String> {
        self.ensure_started(app)?;
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let req = EngineRequest {
            id,
            method: method.to_string(),
            params,
        };
        let encoded = encode_request(&req).map_err(|err| err.to_string())?;

        if let Ok(mut map) = self.pending_methods.lock() {
            map.insert(id, method.to_string());
        }

        let write_result = (|| -> Result<(), String> {
            let mut proc_guard = self
                .process
                .lock()
                .map_err(|_| "engine process lock poisoned".to_string())?;
            let running = proc_guard
                .as_mut()
                .ok_or_else(|| "engine process is not running".to_string())?;
            running
                .stdin
                .write_all(encoded.as_bytes())
                .map_err(|err| err.to_string())?;
            running.stdin.flush().map_err(|err| err.to_string())?;
            Ok(())
        })();

        if let Err(err) = write_result {
            if let Ok(mut map) = self.pending_methods.lock() {
                map.remove(&id);
            }
            return Err(err);
        }
        Ok(id)
    }

    /// Gracefully stops the engine subprocess on application exit with a bounded kill timeout.
    pub fn shutdown(&self) {
        let running = self.process.lock().ok().and_then(|mut g| g.take());
        if let Ok(mut map) = self.pending_methods.lock() {
            map.clear();
        }
        if let Some(mut proc_handle) = running {
            let req = EngineRequest {
                id: 0,
                method: "shutdown".to_string(),
                params: Some(json!({})),
            };
            if let Ok(encoded) = encode_request(&req) {
                let _ = proc_handle.stdin.write_all(encoded.as_bytes());
                let _ = proc_handle.stdin.flush();
            }
            drop(proc_handle.stdin);

            let deadline = Instant::now() + Duration::from_secs(3);
            loop {
                match proc_handle.child.try_wait() {
                    Ok(Some(_)) => break,
                    Ok(None) => {
                        if Instant::now() >= deadline {
                            let _ = proc_handle.child.kill();
                            let _ = proc_handle.child.wait();
                            break;
                        }
                        thread::sleep(Duration::from_millis(50));
                    }
                    Err(_) => {
                        let _ = proc_handle.child.kill();
                        let _ = proc_handle.child.wait();
                        break;
                    }
                }
            }
        }
    }
}

fn handle_engine_event(app: &AppHandle, event: &str, payload: Value) {
    let Some(state) = app.try_state::<AppState>() else {
        return;
    };

    match event {
        "engine_ready" => {
            let version = payload
                .get("version")
                .and_then(Value::as_str)
                .unwrap_or("0.1.0")
                .to_string();
            state
                .supervisor
                .set_status(app, EngineStatus::Ready { version });
        }
        "session_updated" => {
            let _ = app.emit(SESSION_UPDATED_EVENT, payload);
        }
        "translation_config_updated" => {
            let _ = app.emit(TRANSLATION_CONFIG_EVENT, payload);
        }
        "hymt3_download_progress" => {
            let _ = app.emit(HYMT3_PROGRESS_EVENT, payload);
        }
        "capture_source_ready" => {
            let Some(raw_target) = payload.get("target") else {
                return;
            };
            let Ok(target) = serde_json::from_value::<CaptureTarget>(raw_target.clone()) else {
                return;
            };

            let target_rect = target.logical_rect();
            let can_auto_place = state.platform.capabilities.overlay_auto_placement;
            let (snapshot, keep_above, click_through, target_size) =
                match state.overlay_state.lock() {
                    Ok(mut guard) => {
                        guard.target = Some(target.clone());
                        guard.target_rect = target_rect;
                        guard.visible = true;
                        guard.fullscreen = false;
                        guard.selecting_region = false;
                        // Ensure live watch overlays never block input on the target window.
                        guard.click_through = true;
                        guard.placement_status = if target_rect.is_some() && can_auto_place {
                            "placed".to_string()
                        } else if target.source_type == "window" && can_auto_place {
                            "auto_matching".to_string()
                        } else {
                            "manual".to_string()
                        };
                        (
                            guard.clone(),
                            guard.always_on_top,
                            guard.click_through,
                            target.width.zip(target.height),
                        )
                    }
                    Err(_) => return,
                };

            if let Some(window) = app.get_webview_window(OVERLAY_WINDOW_LABEL) {
                let _ = window.set_fullscreen(false);
                if let Some((w, h)) = target_size {
                    if w > 0 && h > 0 {
                        let _ = window.set_size(tauri::LogicalSize::new(w as f64, h as f64));
                    }
                }
                let _ = window.show();
            }
            apply_click_through(app, click_through);

            if can_auto_place {
                if let Some(rect) = target_rect {
                    schedule_place_overlay(
                        app.clone(),
                        Arc::clone(&state.platform),
                        rect,
                        keep_above,
                    );
                } else if target.source_type == "window" {
                    if let Some((w, h)) = target_size {
                        if w > 0 && h > 0 {
                            schedule_auto_place_window(
                                app.clone(),
                                Arc::clone(&state.platform),
                                w,
                                h,
                                keep_above,
                            );
                        }
                    }
                }
            }

            let _ = app.emit(OVERLAY_STATE_EVENT, snapshot);
        }
        "overlay_blocks_ready" => {
            let Some(raw_blocks) = payload.get("blocks") else {
                return;
            };
            let Ok(blocks) = serde_json::from_value::<Vec<OverlayBlock>>(raw_blocks.clone()) else {
                return;
            };
            let next_w = payload
                .get("frame_width")
                .and_then(Value::as_u64)
                .and_then(|v| u32::try_from(v).ok())
                .filter(|&v| v > 0);
            let next_h = payload
                .get("frame_height")
                .and_then(Value::as_u64)
                .and_then(|v| u32::try_from(v).ok())
                .filter(|&v| v > 0);

            let can_auto_place = state.platform.capabilities.overlay_auto_placement;
            let (snapshot, resize_to, retry_window_match, keep_above) =
                match state.overlay_state.lock() {
                    Ok(mut guard) => {
                        let had_frame_size =
                            guard.frame_width.is_some() && guard.frame_height.is_some();
                        let size_changed = next_w.is_some()
                            && next_h.is_some()
                            && (guard.frame_width != next_w || guard.frame_height != next_h);
                        if let (Some(w), Some(h)) = (next_w, next_h) {
                            guard.frame_width = Some(w);
                            guard.frame_height = Some(h);
                        }
                        guard.blocks = blocks;
                        guard.preset_id = "live_stream".to_string();

                        // Never overwrite an explicitly placed monitor or snapped window rect.
                        let has_placed_rect = guard.target_rect.is_some();
                        let has_logical_size = guard
                            .target
                            .as_ref()
                            .is_some_and(|t| t.width.is_some() && t.height.is_some());
                        let resize = if size_changed
                            && !guard.fullscreen
                            && !has_placed_rect
                            && !has_logical_size
                        {
                            next_w.zip(next_h)
                        } else {
                            None
                        };

                        // If portal didn't send window dimensions, attempt one size-based KWin snap
                        // as soon as the first real frame reveals the captured window's pixel size.
                        let is_unplaced_window = guard
                            .target
                            .as_ref()
                            .is_some_and(|t| t.source_type == "window")
                            && !has_placed_rect
                            && !had_frame_size
                            && can_auto_place;
                        let retry_match = if is_unplaced_window {
                            next_w.zip(next_h)
                        } else {
                            None
                        };

                        (guard.clone(), resize, retry_match, guard.always_on_top)
                    }
                    Err(_) => return,
                };

            if let Some((w, h)) = resize_to {
                if let Some(window) = app.get_webview_window(OVERLAY_WINDOW_LABEL) {
                    let _ = window.set_size(tauri::PhysicalSize::new(w, h));
                    apply_click_through(app, snapshot.click_through);
                }
            }
            if let Some((w, h)) = retry_window_match {
                schedule_auto_place_window(
                    app.clone(),
                    Arc::clone(&state.platform),
                    w,
                    h,
                    keep_above,
                );
            }
            let _ = app.emit(OVERLAY_STATE_EVENT, snapshot);
        }
        _ => {}
    }
}

/// Shared Arc wrapper convenience type.
pub type SharedSupervisor = Arc<EngineSupervisor>;
