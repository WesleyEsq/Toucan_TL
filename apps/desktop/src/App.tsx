import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { AppStatusSnapshot } from "./types/ipc";

function formatSessionState(state: AppStatusSnapshot["session_state"]): string {
  switch (state.kind) {
    case "idle":
      return "Idle";
    case "waiting_permission":
      return "Waiting for permission";
    case "watching":
      return "Watching region";
    case "snipping":
      return "Snipping";
    case "translating":
      return `Translating (#${state.seq_id})`;
    case "paused":
      return `Paused: ${state.reason}`;
    case "error":
      return `Error (${state.code}): ${state.message}`;
  }
}

export function App() {
  const [status, setStatus] = useState<AppStatusSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    invoke<AppStatusSnapshot>("get_app_status")
      .then((snapshot) => {
        if (active) setStatus(snapshot);
      })
      .catch((err: unknown) => {
        if (active) setError(String(err));
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="app-shell">
      <header>
        <h1>ToucanTL</h1>
        <p className="label">
          Local-first screen translation lens — Phase 0 scaffold.
        </p>
      </header>

      <section className="panel" aria-live="polite">
        <h2>Runtime Status</h2>
        {error && (
          <p role="alert">Unable to reach Rust core: {error}</p>
        )}
        {!error && !status && <p className="label">Loading status…</p>}
        {status && (
          <div>
            <div className="status-row">
              <span className="label">Version</span>
              <span>{status.version}</span>
            </div>
            <div className="status-row">
              <span className="label">Platform</span>
              <span className="badge badge-ok">
                {status.capabilities.platform}
              </span>
            </div>
            <div className="status-row">
              <span className="label">Session</span>
              <span>
                #{status.session_id} — {formatSessionState(status.session_state)}
              </span>
            </div>
            <div className="status-row">
              <span className="label">Capture exclude flag</span>
              <span>
                {status.capabilities.overlay_exclude_from_capture
                  ? "Supported"
                  : "Fallback mode"}
              </span>
            </div>
            <div className="status-row">
              <span className="label">Native OS OCR</span>
              <span>
                {status.capabilities.native_ocr_available
                  ? "Available"
                  : "Use ONNX / Vision"}
              </span>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}
