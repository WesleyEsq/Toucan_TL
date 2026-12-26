//! Subprocess supervisor for the persistent `toucantl-engine serve` NDJSON CLI.

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter, Manager};

use crate::commands::{AppState, OverlayBlock, OVERLAY_STATE_EVENT, OVERLAY_WINDOW_LABEL};

use super::{decode_message, encode_request, EngineMessage, EngineRequest, EngineStatus};

/// Event emitted to all Tauri windows when the Python engine lifecycle changes.
pub const ENGINE_STATUS_EVENT: &str = "engine_status_changed";
/// Event emitted to all Tauri windows when the Python engine updates session state.
pub const SESSION_UPDATED_EVENT: &str = "session_updated";

struct RunningProcess {
    child: Child,
    stdin: ChildStdin,
}

/// Thread-safe handle managing at most one persistent `toucantl-engine serve` child.
pub struct EngineSupervisor {
    process: Mutex<Option<RunningProcess>>,
    next_id: AtomicU64,
    pub status: Mutex<EngineStatus>,
}

impl Default for EngineSupervisor {
    fn default() -> Self {
        Self {
            process: Mutex::new(None),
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
                        ok: false,
                        error: Some(err),
                        ..
                    }) => {
                        eprintln!("[engine error] {}: {}", err.code, err.message);
                    }
                    Ok(EngineMessage::Response { .. }) => {}
                    Err(err) => {
                        eprintln!("[engine parse error] {err} (line: {trimmed})");
                    }
                }
            }
            if let Some(state) = app_handle.try_state::<AppState>() {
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
        Ok(id)
    }

    /// Gracefully stops the engine subprocess on application exit (no orphan processes).
    pub fn shutdown(&self) {
        let running = self.process.lock().ok().and_then(|mut g| g.take());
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
            let _ = proc_handle.child.wait();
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

            let (snapshot, resize_to) = match state.overlay_state.lock() {
                Ok(mut guard) => {
                    let size_changed = next_w.is_some()
                        && next_h.is_some()
                        && (guard.frame_width != next_w || guard.frame_height != next_h);
                    if let (Some(w), Some(h)) = (next_w, next_h) {
                        guard.frame_width = Some(w);
                        guard.frame_height = Some(h);
                    }
                    guard.blocks = blocks;
                    guard.preset_id = "live_stream".to_string();
                    let resize = if size_changed && !guard.fullscreen {
                        next_w.zip(next_h)
                    } else {
                        None
                    };
                    (guard.clone(), resize)
                }
                Err(_) => return,
            };

            if let Some((w, h)) = resize_to {
                if let Some(window) = app.get_webview_window(OVERLAY_WINDOW_LABEL) {
                    let _ = window.set_size(tauri::PhysicalSize::new(w, h));
                }
            }
            let _ = app.emit(OVERLAY_STATE_EVENT, snapshot);
        }
        _ => {}
    }
}

/// Shared Arc wrapper convenience type.
pub type SharedSupervisor = Arc<EngineSupervisor>;
