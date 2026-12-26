import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { OverlayView } from "./OverlayView";
import type {
  AppStatusSnapshot,
  EngineStatus,
  OverlayStatePayload,
  SessionState,
} from "./types/ipc";

const OVERLAY_EVENT = "overlay_state_updated";
const ENGINE_STATUS_EVENT = "engine_status_changed";
const SESSION_EVENT = "session_updated";

function formatEngineStatus(status: EngineStatus): string {
  switch (status.kind) {
    case "stopped":
      return "Stopped";
    case "starting":
      return "Starting…";
    case "ready":
      return `Ready (v${status.version})`;
    case "error":
      return `Error: ${status.message}`;
  }
}

function formatSessionState(state: SessionState): string {
  switch (state.kind) {
    case "idle":
      return "Idle";
    case "waiting_permission":
      return "Waiting for share dialog…";
    case "watching":
      return "Watching";
    case "snipping":
      return "Snipping";
    case "translating":
      return `Translating (#${state.seq_id})`;
    case "paused":
      return `Paused (${state.reason})`;
    case "error":
      return `Error: ${state.message}`;
  }
}

function isOverlayWindow(): boolean {
  const params = new URLSearchParams(window.location.search);
  return params.get("window") === "overlay";
}

function MainControlWindow() {
  const [status, setStatus] = useState<AppStatusSnapshot | null>(null);
  const [sessionState, setSessionState] = useState<SessionState>({ kind: "idle" });
  const [liveBlockCount, setLiveBlockCount] = useState(0);
  const [streamLang, setStreamLang] = useState("ja");
  const [error, setError] = useState<string | null>(null);
  const [visible, setVisible] = useState(false);
  const [clickThrough, setClickThrough] = useState(false);
  const [alwaysOnTop, setAlwaysOnTop] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const [frameSize, setFrameSize] = useState<string | null>(null);

  const isWatching =
    sessionState.kind === "watching" || sessionState.kind === "waiting_permission";

  useEffect(() => {
    let active = true;
    invoke<AppStatusSnapshot>("get_app_status")
      .then((snapshot) => {
        if (active) setStatus(snapshot);
      })
      .catch((err: unknown) => {
        if (active) setError(String(err));
      });

    const unlistenOverlay = listen<OverlayStatePayload>(OVERLAY_EVENT, (event) => {
      if (!active) return;
      setVisible(event.payload.visible);
      setClickThrough(event.payload.click_through);
      setAlwaysOnTop(event.payload.always_on_top);
      setFullscreen(event.payload.fullscreen);
      setLiveBlockCount(event.payload.blocks.length);
      if (event.payload.frame_width && event.payload.frame_height) {
        setFrameSize(`${event.payload.frame_width}×${event.payload.frame_height}`);
      }
    });

    const unlistenEngine = listen<EngineStatus>(ENGINE_STATUS_EVENT, (event) => {
      if (!active) return;
      setStatus((prev) =>
        prev ? { ...prev, engine_status: event.payload } : prev,
      );
    });

    const unlistenSession = listen<{ session_state: SessionState }>(SESSION_EVENT, (event) => {
      if (!active) return;
      setSessionState(event.payload.session_state);
    });

    return () => {
      active = false;
      unlistenOverlay.then((unlisten) => unlisten()).catch(() => {});
      unlistenEngine.then((unlisten) => unlisten()).catch(() => {});
      unlistenSession.then((unlisten) => unlisten()).catch(() => {});
    };
  }, []);

  const handleStartStream = async () => {
    setError(null);
    try {
      await invoke("set_overlay_visible", { visible: true });
      await invoke("start_stream_watch", { lang: streamLang, fps: 3 });
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleStopStream = async () => {
    setError(null);
    try {
      await invoke("stop_stream_watch");
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleToggleVisible = async () => {
    setError(null);
    try {
      await invoke("set_overlay_visible", { visible: !visible });
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleToggleClickThrough = async () => {
    setError(null);
    try {
      await invoke("set_overlay_click_through", { enabled: !clickThrough });
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleToggleAlwaysOnTop = async () => {
    setError(null);
    try {
      await invoke("set_overlay_always_on_top", { enabled: !alwaysOnTop });
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleToggleFullscreen = async () => {
    setError(null);
    try {
      await invoke("set_overlay_fullscreen", { enabled: !fullscreen });
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleFitSource = async () => {
    setError(null);
    try {
      await invoke("fit_overlay_to_source");
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  return (
    <main className="app-shell">
      <header className="header-bar">
        <div className="header-row">
          <span className="brand-dot" aria-hidden="true" />
          <h1 style={{ margin: 0, fontSize: "1.25rem" }}>ToucanTL</h1>
        </div>
        <span className="badge badge-ok">{formatSessionState(sessionState)}</span>
      </header>

      <section className="panel" aria-label="Live stream capture">
        <h2>Live Screen Watch</h2>

        <div className="controls-row">
          <button
            type="button"
            className={isWatching ? "btn" : "btn btn-primary"}
            onClick={isWatching ? handleStopStream : handleStartStream}
          >
            {isWatching ? "Stop Watch" : "Start Stream Watch"}
          </button>

          <select
            className="btn"
            aria-label="OCR language"
            value={streamLang}
            disabled={isWatching}
            onChange={(e) => setStreamLang(e.target.value)}
          >
            <option value="ja">Japanese (ja)</option>
            <option value="zh">Chinese (zh)</option>
            <option value="ko">Korean (ko)</option>
            <option value="en">English (en)</option>
          </select>
        </div>

        <div className="controls-row">
          <button type="button" className="btn" onClick={handleToggleVisible}>
            {visible ? "Hide Overlay" : "Show Overlay"}
          </button>
          <button
            type="button"
            className={clickThrough ? "btn btn-active" : "btn"}
            onClick={handleToggleClickThrough}
          >
            {clickThrough ? "Unlock Overlay" : "Lock (Click-Through)"}
          </button>
          <button
            type="button"
            className={alwaysOnTop ? "btn btn-active" : "btn"}
            onClick={handleToggleAlwaysOnTop}
          >
            {alwaysOnTop ? "Always on Top: ON" : "Always on Top: OFF"}
          </button>
          <button
            type="button"
            className={fullscreen ? "btn btn-active" : "btn"}
            onClick={handleToggleFullscreen}
          >
            {fullscreen ? "Exit Fill Monitor" : "Fill Monitor"}
          </button>
          {frameSize && (
            <button type="button" className="btn" onClick={handleFitSource}>
              Fit ({frameSize})
            </button>
          )}
          <button
            type="button"
            className="btn"
            onClick={() => {
              invoke("minimize_main_window").catch((err: unknown) => {
                setError(String(err));
              });
            }}
          >
            Minimize
          </button>
        </div>

        <p className="small-note">
          Window capture auto-sizes the Amber overlay frame to match your game/reader—drag it onto the window once, then click <strong>Lock</strong>. Use <strong>Fill Monitor</strong> for fullscreen capture.
        </p>

        {error && (
          <p role="alert" className="error-banner">
            {error}
          </p>
        )}
      </section>

      <footer className="status-strip" aria-live="polite">
        <span>
          Engine: {status ? formatEngineStatus(status.engine_status) : "Loading…"}
        </span>
        <span>Blocks: {liveBlockCount}</span>
        <span>{frameSize ? `Source: ${frameSize}` : "3 FPS · Local OCR"}</span>
      </footer>
    </main>
  );
}

export function App() {
  return isOverlayWindow() ? <OverlayView /> : <MainControlWindow />;
}
