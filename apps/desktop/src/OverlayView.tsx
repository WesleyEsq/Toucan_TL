import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import {
  estimateBoxFontPx,
  hexWithAlpha,
  layoutOverlayBoxes,
  pickReadableTextColor,
} from "./contrast";
import type { OverlayStatePayload } from "./types/ipc";

const OVERLAY_EVENT = "overlay_state_updated";

export function OverlayView() {
  const [payload, setPayload] = useState<OverlayStatePayload | null>(null);
  const [size, setSize] = useState({ width: window.innerWidth, height: window.innerHeight });

  useEffect(() => {
    document.documentElement.dataset.window = "overlay";
    let active = true;

    invoke<OverlayStatePayload>("get_overlay_state")
      .then((initial) => {
        if (active) setPayload(initial);
      })
      .catch(() => {});

    const unlistenPromise = listen<OverlayStatePayload>(OVERLAY_EVENT, (event) => {
      if (active) setPayload(event.payload);
    });

    const handleResize = () => {
      setSize({ width: window.innerWidth, height: window.innerHeight });
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        invoke("set_overlay_visible", { visible: false }).catch(() => {});
      }
    };

    window.addEventListener("resize", handleResize);
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      active = false;
      window.removeEventListener("resize", handleResize);
      window.removeEventListener("keydown", handleKeyDown);
      unlistenPromise.then((unlisten) => unlisten()).catch(() => {});
    };
  }, []);

  if (!payload) {
    return null;
  }

  const {
    blocks,
    style,
    click_through: isLocked,
    fullscreen,
    frame_width: frameWidth,
    frame_height: frameHeight,
  } = payload;
  const laidOutBoxes = layoutOverlayBoxes(blocks);
  const sizeLabel = frameWidth && frameHeight ? `${frameWidth}×${frameHeight}` : `${size.width}×${size.height}`;

  return (
    <div
      className={isLocked ? "overlay-canvas" : "overlay-canvas is-unlocked"}
      role="region"
      aria-label="In-Place translation overlay"
    >
      {/* Hide window chrome completely while locked in click-through mode */}
      {!isLocked && (
        <div className="overlay-drag-bar" data-tauri-drag-region>
          <span data-tauri-drag-region>
            Align frame ({sizeLabel}) · Drag to position
          </span>
          {frameWidth && frameHeight && (
            <button
              type="button"
              className="overlay-hide-btn"
              onClick={() => {
                invoke("fit_overlay_to_source").catch(() => {});
              }}
            >
              Fit Source
            </button>
          )}
          <button
            type="button"
            className="overlay-hide-btn"
            onClick={() => {
              invoke("set_overlay_fullscreen", { enabled: !fullscreen }).catch(() => {});
            }}
          >
            {fullscreen ? "Exit Full" : "Fill Monitor"}
          </button>
          <button
            type="button"
            className="overlay-hide-btn"
            onClick={() => {
              invoke("set_overlay_visible", { visible: false }).catch(() => {});
            }}
          >
            Hide
          </button>
        </div>
      )}

      {blocks.map((block, index) => {
        const renderBox = laidOutBoxes[index] ?? block.bbox;
        const fontPx = estimateBoxFontPx(
          renderBox.width,
          renderBox.height,
          size.width,
          size.height,
          block.text.length,
          style.font_scale,
        );
        return (
          <div
            key={block.id}
            className="overlay-block"
            title={block.source_text}
            style={{
              left: `${renderBox.x * 100}%`,
              top: `${renderBox.y * 100}%`,
              width: `${renderBox.width * 100}%`,
              minHeight: `${renderBox.height * 100}%`,
              padding: `${style.padding_px}px`,
              borderRadius: `${style.border_radius_px}px`,
              backgroundColor: hexWithAlpha(block.backdrop_hex, style.backdrop_opacity),
              color: pickReadableTextColor(block.backdrop_hex),
              fontSize: `${fontPx}px`,
              border: style.show_outlines
                ? "1.5px solid var(--tt-accent)"
                : "1px solid transparent",
            }}
          >
            <span className="overlay-block-text">{block.text}</span>
          </div>
        );
      })}
    </div>
  );
}
