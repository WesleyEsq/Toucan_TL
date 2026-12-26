import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { AppStatusSnapshot } from "./types/ipc";

function formatEngineStatus(status: AppStatusSnapshot["engine_status"]): string {
  switch (status.kind) {
    case "stopped":
      return "Stopped (ready for Phase 1 sidecar spawn)";
    case "starting":
      return "Starting Python engine…";
    case "ready":
      return `Ready (v${status.version})`;
    case "error":
      return `Error: ${status.message}`;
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
          Local-first screen translation lens — Tauri shell + Python engine CLI scaffold.
        </p>
      </header>

      <section className="panel" aria-live="polite">
        <h2>Runtime Status</h2>
        {error && (
          <p role="alert">Unable to reach Tauri shell: {error}</p>
        )}
        {!error && !status && <p className="label">Loading status…</p>}
        {status && (
          <div>
            <div className="status-row">
              <span className="label">Shell version</span>
              <span>{status.version}</span>
            </div>
            <div className="status-row">
              <span className="label">Platform</span>
              <span className="badge badge-ok">
                {status.capabilities.platform}
              </span>
            </div>
            <div className="status-row">
              <span className="label">Python engine</span>
              <span>{formatEngineStatus(status.engine_status)}</span>
            </div>
            <div className="status-row">
              <span className="label">Capture exclude flag</span>
              <span>
                {status.capabilities.overlay_exclude_from_capture
                  ? "Supported"
                  : "Wayland fallback mode"}
              </span>
            </div>
            <div className="status-row">
              <span className="label">Global hotkeys</span>
              <span>
                {status.capabilities.global_hotkeys_supported
                  ? "Supported"
                  : "Manual / portal fallback"}
              </span>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}
