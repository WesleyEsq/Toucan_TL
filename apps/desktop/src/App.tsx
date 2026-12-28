// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { OverlayView } from "./OverlayView";
import { TranslatePanel } from "./TranslatePanel";
import type {
  AppStatusSnapshot,
  CaptureTarget,
  EngineErrorEvent,
  EngineStatus,
  LogicalRect,
  NormalizedRect,
  OverlayStatePayload,
  SessionState,
  TranslationConfig,
} from "./types/ipc";

const OVERLAY_EVENT = "overlay_state_updated";
const ENGINE_STATUS_EVENT = "engine_status_changed";
const SESSION_EVENT = "session_updated";
const TRANSLATION_CONFIG_EVENT = "translation_config_updated";
const ENGINE_ERROR_EVENT = "engine_error";

type PanelTab = "live" | "translate" | "overlay";

function formatEngineStatus(status: EngineStatus): string {
  switch (status.kind) {
    case "stopped":
      return "Offline";
    case "starting":
      return "Starting…";
    case "ready":
      return "Ready";
    case "error":
      return "Engine error";
  }
}

function formatSessionBadge(state: SessionState): string {
  switch (state.kind) {
    case "idle":
      return "Idle";
    case "waiting_permission":
      return "Pick source…";
    case "watching":
      return "Watching";
    case "snipping":
      return "Snipping";
    case "translating":
      return "Translating";
    case "paused":
      return "Paused";
    case "error":
      return "Error";
  }
}

function formatTargetSummary(
  target: CaptureTarget | null,
  targetRect: LogicalRect | null,
  placementStatus: string,
  frameSize: string | null,
): string {
  if (targetRect) {
    const label = target?.source_type === "monitor" ? "Monitor" : "Window";
    return `${label} ${targetRect.width}×${targetRect.height} (${targetRect.x}, ${targetRect.y})`;
  }
  if (target?.source_type === "window") {
    if (placementStatus === "auto_matching") {
      return frameSize ? `Window ${frameSize} · auto-snapping` : "Window · auto-snapping";
    }
    return "Window · click Snap to align";
  }
  if (target?.source_type === "monitor") {
    return frameSize ? `Monitor ${frameSize}` : "Monitor selected";
  }
  return frameSize ? `Source ${frameSize}` : "No source selected";
}

function isOverlayWindow(): boolean {
  const params = new URLSearchParams(window.location.search);
  return params.get("window") === "overlay";
}

function MainControlWindow() {
  const [tab, setTab] = useState<PanelTab>("live");
  const [status, setStatus] = useState<AppStatusSnapshot | null>(null);
  const [sessionState, setSessionState] = useState<SessionState>({ kind: "idle" });
  const [translationConfig, setTranslationConfig] = useState<TranslationConfig | null>(null);
  const [liveBlockCount, setLiveBlockCount] = useState(0);
  const [streamLang, setStreamLang] = useState("ja");
  const prevServerSourceLangRef = useRef<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);

  const [visible, setVisible] = useState(false);
  // Default locked (click-through) so the overlay never blocks games/readers.
  const [clickThrough, setClickThrough] = useState(true);
  const [alwaysOnTop, setAlwaysOnTop] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const [selectingRegion, setSelectingRegion] = useState(false);
  const [cropRect, setCropRect] = useState<NormalizedRect | null>(null);
  const [frameSize, setFrameSize] = useState<string | null>(null);
  const [target, setTarget] = useState<CaptureTarget | null>(null);
  const [targetRect, setTargetRect] = useState<LogicalRect | null>(null);
  const [placementStatus, setPlacementStatus] = useState("none");

  const isWatching =
    sessionState.kind === "watching" ||
    sessionState.kind === "waiting_permission" ||
    sessionState.kind === "translating";
  const canPickWindow = status?.capabilities.window_picker_supported ?? false;

  useEffect(() => {
    let active = true;
    invoke<AppStatusSnapshot>("get_app_status")
      .then((snapshot) => {
        if (active) setStatus(snapshot);
      })
      .catch((err: unknown) => {
        if (active) setError(String(err));
      });

    invoke<OverlayStatePayload>("get_overlay_state")
      .then((initial) => {
        if (!active) return;
        setVisible(initial.visible);
        setClickThrough(initial.click_through);
        setAlwaysOnTop(initial.always_on_top);
        setFullscreen(initial.fullscreen);
        setSelectingRegion(initial.selecting_region);
        setCropRect(initial.crop_rect);
        setTarget(initial.target);
        setTargetRect(initial.target_rect);
        setPlacementStatus(initial.placement_status);
        setLiveBlockCount(initial.blocks.length);
        if (initial.frame_width && initial.frame_height) {
          setFrameSize(`${initial.frame_width}×${initial.frame_height}`);
        }
      })
      .catch(() => {});

    invoke("get_translation_config").catch(() => {});

    const unlistenOverlay = listen<OverlayStatePayload>(OVERLAY_EVENT, (event) => {
      if (!active) return;
      setVisible(event.payload.visible);
      setClickThrough(event.payload.click_through);
      setAlwaysOnTop(event.payload.always_on_top);
      setFullscreen(event.payload.fullscreen);
      setSelectingRegion(event.payload.selecting_region);
      setCropRect(event.payload.crop_rect);
      setTarget(event.payload.target);
      setTargetRect(event.payload.target_rect);
      setPlacementStatus(event.payload.placement_status);
      setLiveBlockCount(event.payload.blocks.length);
      if (event.payload.frame_width && event.payload.frame_height) {
        setFrameSize(`${event.payload.frame_width}×${event.payload.frame_height}`);
      }
    });

    const unlistenEngine = listen<EngineStatus>(ENGINE_STATUS_EVENT, (event) => {
      if (!active) return;
      setStatus((prev) => (prev ? { ...prev, engine_status: event.payload } : prev));
    });

    const unlistenSession = listen<{ session_state: SessionState }>(SESSION_EVENT, (event) => {
      if (!active) return;
      setSessionState(event.payload.session_state);
      if (event.payload.session_state.kind === "error") {
        setError(event.payload.session_state.message);
      }
    });

    const unlistenConfig = listen<TranslationConfig>(TRANSLATION_CONFIG_EVENT, (event) => {
      if (!active) return;
      setTranslationConfig(event.payload);
      if (
        prevServerSourceLangRef.current === null ||
        prevServerSourceLangRef.current !== event.payload.source_lang
      ) {
        prevServerSourceLangRef.current = event.payload.source_lang;
        setStreamLang(event.payload.source_lang);
      }
    });

    const unlistenError = listen<EngineErrorEvent>(ENGINE_ERROR_EVENT, (event) => {
      if (!active) return;
      setError(event.payload.message);
    });

    return () => {
      active = false;
      unlistenOverlay.then((unlisten) => unlisten()).catch(() => {});
      unlistenEngine.then((unlisten) => unlisten()).catch(() => {});
      unlistenSession.then((unlisten) => unlisten()).catch(() => {});
      unlistenConfig.then((unlisten) => unlisten()).catch(() => {});
      unlistenError.then((unlisten) => unlisten()).catch(() => {});
    };
  }, []);

  const runAction = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleSnap = async () => {
    setError(null);
    if (canPickWindow) {
      setPicking(true);
      try {
        await invoke("snap_overlay_to_picked_window");
      } catch (err: unknown) {
        setError(String(err));
      } finally {
        setPicking(false);
      }
    } else if (targetRect) {
      await runAction(() => invoke("resnap_overlay"));
    } else {
      await runAction(() => invoke("set_overlay_visible", { visible: true }));
    }
  };

  const badgeClass =
    sessionState.kind === "error"
      ? "badge badge-err"
      : isWatching
        ? "badge badge-active"
        : "badge";

  const modeSummary =
    translationConfig?.data_boundary === "cloud_text"
      ? "Cloud Text"
      : translationConfig?.mode === "builtin_hymt3"
        ? "Hy-MT3 Local"
        : translationConfig?.data_boundary === "local_only"
          ? "Local LLM"
          : "OCR Only";

  return (
    <main className="compact-shell">
      <header className="compact-header">
        <div className="header-row">
          <span className="brand-dot" aria-hidden="true" />
          <h1 className="brand-title">ToucanTL</h1>
        </div>
        <span className={badgeClass}>{formatSessionBadge(sessionState)}</span>
      </header>

      <nav className="panel-tabs three-col" role="tablist" aria-label="Control panels">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "live"}
          className={tab === "live" ? "panel-tab is-selected" : "panel-tab"}
          onClick={() => setTab("live")}
        >
          Live
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "translate"}
          className={tab === "translate" ? "panel-tab is-selected" : "panel-tab"}
          onClick={() => setTab("translate")}
        >
          Translate
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "overlay"}
          className={tab === "overlay" ? "panel-tab is-selected" : "panel-tab"}
          onClick={() => setTab("overlay")}
        >
          Overlay
        </button>
      </nav>

      {tab === "live" && (
        <section className="compact-panel" role="tabpanel" aria-label="Live capture">
          <div className="primary-row">
            <button
              type="button"
              className={isWatching ? "btn btn-stop" : "btn btn-primary"}
              onClick={() =>
                runAction(() =>
                  isWatching
                    ? invoke("stop_stream_watch")
                    : invoke("start_stream_watch", { lang: streamLang, fps: 10 }),
                )
              }
            >
              {isWatching ? "Stop Watch" : "Start Watch"}
            </button>

            <select
              className="btn lang-select"
              aria-label="OCR language"
              value={streamLang}
              disabled={isWatching}
              onChange={(e) => setStreamLang(e.target.value)}
            >
              <option value="ja">JA</option>
              <option value="zh">ZH</option>
              <option value="ko">KO</option>
              <option value="en">EN</option>
            </select>
          </div>

          <div className="quick-row three-col">
            <button
              type="button"
              className={clickThrough ? "btn" : "btn btn-active"}
              onClick={() =>
                runAction(() =>
                  invoke("set_overlay_click_through", { enabled: !clickThrough }),
                )
              }
            >
              {clickThrough ? "Unlock" : "Lock"}
            </button>

            <button
              type="button"
              className="btn"
              disabled={picking}
              onClick={handleSnap}
              title={
                canPickWindow
                  ? "Click a window to snap the overlay directly onto it"
                  : "Align the overlay with the target source"
              }
            >
              {picking ? "Picking…" : "Snap"}
            </button>

            <button
              type="button"
              className={selectingRegion || cropRect ? "btn btn-active" : "btn"}
              onClick={() =>
                runAction(() =>
                  invoke(selectingRegion ? "cancel_region_select" : "begin_region_select"),
                )
              }
              title="Drag a box on the overlay to restrict OCR and translation to that area"
            >
              {selectingRegion ? "Cancel" : "Region"}
            </button>
          </div>

          <div className="target-line">
            <span className="target-label">Target</span>
            <span className="target-value">
              {formatTargetSummary(target, targetRect, placementStatus, frameSize)}
            </span>
          </div>

          {cropRect && (
            <div className="region-status-row">
              <span className="target-label">
                Region {Math.round(cropRect.width * 100)}×{Math.round(cropRect.height * 100)}%
              </span>
              <button
                type="button"
                className="btn btn-xs"
                onClick={() => runAction(() => invoke("set_capture_region", { rect: null }))}
              >
                Full Source
              </button>
            </div>
          )}
        </section>
      )}

      {tab === "translate" && (
        <TranslatePanel
          config={translationConfig}
          sourceLang={streamLang}
          onError={setError}
        />
      )}

      {tab === "overlay" && (
        <section className="compact-panel" role="tabpanel" aria-label="Overlay options">
          <div className="setting-row">
            <span className="setting-label">Overlay visible</span>
            <button
              type="button"
              className={visible ? "btn btn-sm btn-active" : "btn btn-sm"}
              onClick={() =>
                runAction(() => invoke("set_overlay_visible", { visible: !visible }))
              }
            >
              {visible ? "On" : "Off"}
            </button>
          </div>

          <div className="setting-row">
            <span className="setting-label">Always on top</span>
            <button
              type="button"
              className={alwaysOnTop ? "btn btn-sm btn-active" : "btn btn-sm"}
              onClick={() =>
                runAction(() =>
                  invoke("set_overlay_always_on_top", { enabled: !alwaysOnTop }),
                )
              }
            >
              {alwaysOnTop ? "On" : "Off"}
            </button>
          </div>

          <div className="setting-row">
            <span className="setting-label">Fill target monitor</span>
            <button
              type="button"
              className={fullscreen ? "btn btn-sm btn-active" : "btn btn-sm"}
              onClick={() =>
                runAction(() =>
                  invoke("set_overlay_fullscreen", { enabled: !fullscreen }),
                )
              }
            >
              {fullscreen ? "On" : "Off"}
            </button>
          </div>

          <div className="panel-footer-actions">
            {frameSize && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => runAction(() => invoke("fit_overlay_to_source"))}
              >
                Fit ({frameSize})
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => runAction(() => invoke("minimize_main_window"))}
            >
              Minimize
            </button>
          </div>
        </section>
      )}

      {error && (
        <p role="alert" className="error-banner">
          {error}
        </p>
      )}

      <footer className="compact-footer" aria-live="polite">
        <span>
          {status ? formatEngineStatus(status.engine_status) : "Loading…"} · {modeSummary}
        </span>
        <span>{liveBlockCount} blocks</span>
      </footer>
    </main>
  );
}

export function App() {
  return isOverlayWindow() ? <OverlayView /> : <MainControlWindow />;
}
