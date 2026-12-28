// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import {
  estimateBoxFontPx,
  hexWithAlpha,
  layoutOverlayBoxes,
  pickReadableTextColor,
} from "./contrast";
import type { NormalizedRect, OverlayStatePayload } from "./types/ipc";

const OVERLAY_EVENT = "overlay_state_updated";
const MIN_DRAG_PX = 16;

interface DragBox {
  startX: number;
  startY: number;
  currX: number;
  currY: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function OverlayView() {
  const [payload, setPayload] = useState<OverlayStatePayload | null>(null);
  const [size, setSize] = useState({ width: window.innerWidth, height: window.innerHeight });
  const [drag, setDrag] = useState<DragBox | null>(null);
  const selectingRef = useRef(false);

  useEffect(() => {
    const isSelecting = payload?.selecting_region ?? false;
    selectingRef.current = isSelecting;
    if (!isSelecting) {
      setDrag(null);
    }
  }, [payload?.selecting_region]);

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
        if (selectingRef.current) {
          invoke("cancel_region_select").catch(() => {});
        } else {
          invoke("set_overlay_visible", { visible: false }).catch(() => {});
        }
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
    selecting_region: selectingRegion,
    crop_rect: cropRect,
    frame_width: frameWidth,
    frame_height: frameHeight,
  } = payload;
  const laidOutBoxes = layoutOverlayBoxes(blocks);
  const sizeLabel =
    frameWidth && frameHeight ? `${frameWidth}×${frameHeight}` : `${size.width}×${size.height}`;

  const handleSelectorPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = clamp(event.clientX - bounds.left, 0, bounds.width);
    const y = clamp(event.clientY - bounds.top, 0, bounds.height);
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({ startX: x, startY: y, currX: x, currY: y });
  };

  const handleSelectorPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!drag) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const x = clamp(event.clientX - bounds.left, 0, bounds.width);
    const y = clamp(event.clientY - bounds.top, 0, bounds.height);
    setDrag((prev) => (prev ? { ...prev, currX: x, currY: y } : null));
  };

  const handleSelectorPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (!drag) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    const left = Math.min(drag.startX, drag.currX);
    const top = Math.min(drag.startY, drag.currY);
    const width = Math.abs(drag.currX - drag.startX);
    const height = Math.abs(drag.currY - drag.startY);
    setDrag(null);

    if (width < MIN_DRAG_PX || height < MIN_DRAG_PX || bounds.width <= 0 || bounds.height <= 0) {
      return;
    }

    const x = clamp(left / bounds.width, 0, 0.98);
    const y = clamp(top / bounds.height, 0, 0.98);
    const rect: NormalizedRect = {
      x,
      y,
      width: clamp(width / bounds.width, 0.02, 1 - x),
      height: clamp(height / bounds.height, 0.02, 1 - y),
    };
    invoke("set_capture_region", { rect }).catch(() => {});
  };

  const dragStyle = drag
    ? {
        left: `${Math.min(drag.startX, drag.currX)}px`,
        top: `${Math.min(drag.startY, drag.currY)}px`,
        width: `${Math.abs(drag.currX - drag.startX)}px`,
        height: `${Math.abs(drag.currY - drag.startY)}px`,
      }
    : null;

  return (
    <div
      className={isLocked && !selectingRegion ? "overlay-canvas" : "overlay-canvas is-unlocked"}
      role="region"
      aria-label="In-Place translation overlay"
    >
      {/* Hide window chrome completely while locked in click-through mode */}
      {!isLocked && !selectingRegion && (
        <div className="overlay-drag-bar" data-tauri-drag-region>
          <span data-tauri-drag-region>{sizeLabel}</span>
          <button
            type="button"
            className="overlay-hide-btn"
            onClick={() => {
              invoke("snap_overlay_to_picked_window").catch(() => {
                invoke("set_overlay_fullscreen", { enabled: !fullscreen }).catch(() => {});
              });
            }}
          >
            Snap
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

      {/* Show saved crop outline only while unlocked or redrawing — never while locked */}
      {(!isLocked || selectingRegion) && cropRect && !drag && (
        <div
          className="region-active-outline"
          style={{
            left: `${cropRect.x * 100}%`,
            top: `${cropRect.y * 100}%`,
            width: `${cropRect.width * 100}%`,
            height: `${cropRect.height * 100}%`,
          }}
        />
      )}

      {selectingRegion && (
        <div
          className="region-selector-layer"
          onPointerDown={handleSelectorPointerDown}
          onPointerMove={handleSelectorPointerMove}
          onPointerUp={handleSelectorPointerUp}
          onPointerCancel={() => setDrag(null)}
        >
          <div className="region-toolbar" onPointerDown={(event) => event.stopPropagation()}>
            <span>Drag over text area</span>
            <button
              type="button"
              className="overlay-hide-btn"
              onClick={() => {
                invoke("set_capture_region", { rect: null }).catch(() => {});
              }}
            >
              Full Source
            </button>
            <button
              type="button"
              className="overlay-hide-btn"
              onClick={() => {
                invoke("cancel_region_select").catch(() => {});
              }}
            >
              Cancel
            </button>
          </div>
          {dragStyle && <div className="region-drag-box" style={dragStyle} />}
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
