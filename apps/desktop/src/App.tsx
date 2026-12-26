import { useCallback, useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { OverlayView } from "./OverlayView";
import { DEFAULT_OVERLAY_STYLE, OVERLAY_PRESETS } from "./overlayPresets";
import type {
  AppStatusSnapshot,
  OverlayStatePayload,
  OverlayStyle,
} from "./types/ipc";

const OVERLAY_EVENT = "overlay_state_updated";

function formatEngineStatus(status: AppStatusSnapshot["engine_status"]): string {
  switch (status.kind) {
    case "stopped":
      return "Stopped (Spike 3 sidecar)";
    case "starting":
      return "Starting Python engine…";
    case "ready":
      return `Ready (v${status.version})`;
    case "error":
      return `Error: ${status.message}`;
  }
}

function isOverlayWindow(): boolean {
  const params = new URLSearchParams(window.location.search);
  return params.get("window") === "overlay";
}

function MainControlWindow() {
  const [status, setStatus] = useState<AppStatusSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [visible, setVisible] = useState(false);
  const [clickThrough, setClickThrough] = useState(false);
  const [alwaysOnTop, setAlwaysOnTop] = useState(true);
  const [presetId, setPresetId] = useState(OVERLAY_PRESETS[0]?.id ?? "vn_dialogue");
  const [style, setStyle] = useState<OverlayStyle>(DEFAULT_OVERLAY_STYLE);

  const activePreset =
    OVERLAY_PRESETS.find((preset) => preset.id === presetId) ?? OVERLAY_PRESETS[0];

  const syncOverlay = useCallback(
    (
      nextVisible: boolean,
      nextClickThrough: boolean,
      nextAlwaysOnTop: boolean,
      nextPresetId: string,
      nextStyle: OverlayStyle,
    ) => {
      const preset =
        OVERLAY_PRESETS.find((item) => item.id === nextPresetId) ?? OVERLAY_PRESETS[0];
      if (!preset) return;
      const payload: OverlayStatePayload = {
        visible: nextVisible,
        click_through: nextClickThrough,
        always_on_top: nextAlwaysOnTop,
        preset_id: preset.id,
        blocks: preset.blocks,
        style: nextStyle,
      };
      invoke("publish_overlay_state", { payload }).catch((err: unknown) => {
        setError(String(err));
      });
    },
    [],
  );

  useEffect(() => {
    let active = true;
    invoke<AppStatusSnapshot>("get_app_status")
      .then((snapshot) => {
        if (active) setStatus(snapshot);
      })
      .catch((err: unknown) => {
        if (active) setError(String(err));
      });

    syncOverlay(false, false, true, presetId, style);

    const unlistenPromise = listen<OverlayStatePayload>(OVERLAY_EVENT, (event) => {
      if (!active) return;
      setVisible(event.payload.visible);
      setClickThrough(event.payload.click_through);
      setAlwaysOnTop(event.payload.always_on_top);
    });

    return () => {
      active = false;
      unlistenPromise.then((unlisten) => unlisten()).catch(() => {});
    };
    // Initial seed runs once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleToggleVisible = async () => {
    const next = !visible;
    setError(null);
    try {
      if (next) {
        syncOverlay(true, clickThrough, alwaysOnTop, presetId, style);
      }
      await invoke("set_overlay_visible", { visible: next });
      setVisible(next);
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleToggleClickThrough = async () => {
    const next = !clickThrough;
    setError(null);
    try {
      await invoke("set_overlay_click_through", { enabled: next });
      setClickThrough(next);
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handleToggleAlwaysOnTop = async () => {
    const next = !alwaysOnTop;
    setError(null);
    try {
      await invoke("set_overlay_always_on_top", { enabled: next });
      setAlwaysOnTop(next);
    } catch (err: unknown) {
      setError(String(err));
    }
  };

  const handlePresetChange = (nextId: string) => {
    setPresetId(nextId);
    syncOverlay(visible, clickThrough, alwaysOnTop, nextId, style);
  };

  const updateStyle = (patch: Partial<OverlayStyle>) => {
    const next = { ...style, ...patch };
    setStyle(next);
    syncOverlay(visible, clickThrough, alwaysOnTop, presetId, next);
  };

  const handleReset = () => {
    setStyle(DEFAULT_OVERLAY_STYLE);
    syncOverlay(visible, clickThrough, alwaysOnTop, presetId, DEFAULT_OVERLAY_STYLE);
  };

  return (
    <main className="app-shell">
      <header>
        <div className="header-row">
          <span className="brand-dot" aria-hidden="true" />
          <h1 style={{ margin: 0, fontSize: "1.35rem" }}>ToucanTL</h1>
        </div>
        <p className="small-note">
          Spike 2 · Part B — In-Place Overlay look, vertical bubble reflow &amp; Wayland mechanics.
        </p>
      </header>

      <section className="panel" aria-label="Overlay controls">
        <h2>In-Place Overlay</h2>

        <div className="controls-row">
          <button
            type="button"
            className={visible ? "btn" : "btn btn-primary"}
            onClick={handleToggleVisible}
          >
            {visible ? "Hide Overlay" : "Show Overlay"}
          </button>
          <button
            type="button"
            className={clickThrough ? "btn btn-active" : "btn"}
            onClick={handleToggleClickThrough}
          >
            {clickThrough ? "Unlock (Click-Through ON)" : "Lock (Click-Through)"}
          </button>
          <button
            type="button"
            className={alwaysOnTop ? "btn btn-active" : "btn"}
            onClick={handleToggleAlwaysOnTop}
          >
            {alwaysOnTop ? "Always on Top: ON" : "Always on Top: OFF"}
          </button>
          <button type="button" className="btn" onClick={handleReset}>
            Reset Style
          </button>
        </div>

        <div className="controls-row" role="group" aria-label="Sample OCR presets">
          {OVERLAY_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className={preset.id === presetId ? "btn btn-active" : "btn"}
              onClick={() => handlePresetChange(preset.id)}
            >
              {preset.label}
            </button>
          ))}
        </div>

        {activePreset && <p className="small-note">{activePreset.hint}</p>}

        <div className="tuning-grid">
          <label className="slider-field">
            <span className="slider-header">
              <span>Box padding</span>
              <span className="slider-value">{style.padding_px}px</span>
            </span>
            <input
              type="range"
              min={0}
              max={16}
              step={1}
              value={style.padding_px}
              onChange={(e) => updateStyle({ padding_px: Number(e.target.value) })}
            />
          </label>

          <label className="slider-field">
            <span className="slider-header">
              <span>Font scale</span>
              <span className="slider-value">{Math.round(style.font_scale * 100)}%</span>
            </span>
            <input
              type="range"
              min={0.7}
              max={1.5}
              step={0.05}
              value={style.font_scale}
              onChange={(e) => updateStyle({ font_scale: Number(e.target.value) })}
            />
          </label>

          <label className="slider-field">
            <span className="slider-header">
              <span>Backdrop opacity</span>
              <span className="slider-value">{Math.round(style.backdrop_opacity * 100)}%</span>
            </span>
            <input
              type="range"
              min={0.2}
              max={1}
              step={0.02}
              value={style.backdrop_opacity}
              onChange={(e) => updateStyle({ backdrop_opacity: Number(e.target.value) })}
            />
          </label>

          <label className="slider-field">
            <span className="slider-header">
              <span>Corner radius</span>
              <span className="slider-value">{style.border_radius_px}px</span>
            </span>
            <input
              type="range"
              min={0}
              max={12}
              step={1}
              value={style.border_radius_px}
              onChange={(e) => updateStyle({ border_radius_px: Number(e.target.value) })}
            />
          </label>
        </div>

        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={style.show_outlines}
            onChange={(e) => updateStyle({ show_outlines: e.target.checked })}
          />
          <span>Show alignment outlines &amp; dashed overlay frame (unlocked only)</span>
        </label>
      </section>

      <section className="panel" aria-live="polite">
        <h2>Runtime Status</h2>
        {error && <p role="alert">Error: {error}</p>}
        {!error && !status && <p className="label">Loading status…</p>}
        {status && (
          <div>
            <div className="status-row">
              <span className="label">Shell version</span>
              <span>{status.version}</span>
            </div>
            <div className="status-row">
              <span className="label">Platform</span>
              <span className="badge badge-ok">{status.capabilities.platform}</span>
            </div>
            <div className="status-row">
              <span className="label">Python engine</span>
              <span>{formatEngineStatus(status.engine_status)}</span>
            </div>
            <div className="status-row">
              <span className="label">Overlay state</span>
              <span>
                {visible ? (clickThrough ? "Visible · Locked" : "Visible · Unlocked") : "Hidden"}
              </span>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

export function App() {
  return isOverlayWindow() ? <OverlayView /> : <MainControlWindow />;
}
