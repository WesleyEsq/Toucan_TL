// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

/** Pure color-contrast and collision-clamped box-layout helpers for In-Place overlays. */

export interface RgbColor {
  r: number;
  g: number;
  b: number;
}

export interface RectNorm {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface LayoutBlockInput {
  bbox: RectNorm;
  orientation: "horizontal" | "vertical";
  text: string;
}

const FALLBACK_RGB: RgbColor = { r: 28, g: 29, b: 33 };

/** Parse a `#rrggbb` string safely, falling back to neutral charcoal if invalid. */
export function parseHexRgb(hex: string | null | undefined): RgbColor {
  if (!hex) return FALLBACK_RGB;
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex.trim());
  if (!match) return FALLBACK_RGB;
  return {
    r: Number.parseInt(match[1] ?? "1c", 16),
    g: Number.parseInt(match[2] ?? "1d", 16),
    b: Number.parseInt(match[3] ?? "21", 16),
  };
}

function channelToLinear(channel: number): number {
  const srgb = channel / 255;
  return srgb <= 0.03928 ? srgb / 12.92 : ((srgb + 0.055) / 1.055) ** 2.4;
}

/** Return WCAG relative luminance in [0, 1] for an RGB color. */
export function relativeLuminance(rgb: RgbColor): number {
  return (
    0.2126 * channelToLinear(rgb.r) +
    0.7152 * channelToLinear(rgb.g) +
    0.0722 * channelToLinear(rgb.b)
  );
}

/** Pick crisp dark or light foreground text for maximum legibility on a flat backdrop. */
export function pickReadableTextColor(backdropHex: string | null | undefined): string {
  const lum = relativeLuminance(parseHexRgb(backdropHex));
  return lum > 0.31 ? "#141414" : "#f7f7f7";
}

/** Format a hex backdrop color as an `rgba(...)` string with clamped opacity [0, 1]. */
export function hexWithAlpha(hex: string | null | undefined, opacity: number): string {
  const { r, g, b } = parseHexRgb(hex);
  const clamped = Math.max(0, Math.min(1, opacity));
  return `rgba(${r}, ${g}, ${b}, ${clamped.toFixed(2)})`;
}

function verticalOverlapRatio(a: RectNorm, b: RectNorm): number {
  const overlap = Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));
  const minH = Math.min(a.height, b.height);
  return minH > 0 ? overlap / minH : 0;
}

/**
 * Reflow narrow vertical CJK strips into readable horizontal boxes while strictly
 * clamping expansion so boxes never overlap neighboring bubbles or clip quotes.
 */
export function layoutOverlayBoxes(blocks: readonly LayoutBlockInput[]): RectNorm[] {
  const margin = 0.005;
  const neighborGap = 0.006;

  return blocks.map((block, idx) => {
    const src = block.bbox;
    const isVertical = block.orientation === "vertical";

    // Desired horizontal span before neighbor clamping.
    let targetLeft: number;
    let targetRight: number;
    if (isVertical) {
      const desiredW = Math.min(
        0.16,
        Math.max(src.width, 0.055 + Math.min(block.text.length, 32) * 0.0024),
      );
      const cx = src.x + src.width / 2;
      targetLeft = Math.max(margin, cx - desiredW / 2);
      targetRight = Math.min(1 - margin, targetLeft + desiredW);
      targetLeft = Math.max(margin, targetRight - desiredW);
    } else {
      // Tiny horizontal safety pad covers stray opening/closing brackets without swelling UI buttons.
      const padX = block.text.length >= 12 ? 0.01 : 0.004;
      targetLeft = Math.max(margin, src.x - padX);
      targetRight = Math.min(1 - margin, src.x + src.width + padX);
    }

    // Clamp against vertically overlapping neighbors using their original centers/edges.
    const srcCenterX = src.x + src.width / 2;
    let minLeft = margin;
    let maxRight = 1 - margin;

    for (let j = 0; j < blocks.length; j += 1) {
      if (j === idx) continue;
      const other = blocks[j];
      if (!other) continue;
      const ob = other.bbox;
      if (verticalOverlapRatio(src, ob) < 0.2) continue;

      const otherCenterX = ob.x + ob.width / 2;
      if (otherCenterX < srcCenterX) {
        // Neighbor is to our left; never cross past the midpoint between our inner edges.
        const limit = Math.max(ob.x + ob.width, (ob.x + ob.width + src.x) / 2);
        minLeft = Math.max(minLeft, Math.min(src.x, limit + neighborGap));
      } else if (otherCenterX > srcCenterX) {
        // Neighbor is to our right; never cross past the midpoint between our inner edges.
        const limit = Math.min(ob.x, (src.x + src.width + ob.x) / 2);
        maxRight = Math.min(maxRight, Math.max(src.x + src.width, limit - neighborGap));
      }
    }

    const finalLeft = Math.max(minLeft, Math.min(src.x, targetLeft));
    const finalRight = Math.min(maxRight, Math.max(src.x + src.width, targetRight));
    const finalWidth = Math.max(src.width, finalRight - finalLeft);

    return {
      x: finalLeft,
      y: src.y,
      width: Math.min(1 - finalLeft - margin, finalWidth),
      height: src.height,
    };
  });
}

/** Estimate a readable font size (in px) inside a normalized overlay box. */
export function estimateBoxFontPx(
  boxWidthNorm: number,
  boxHeightNorm: number,
  containerWidthPx: number,
  containerHeightPx: number,
  textLength: number,
  fontScale: number,
): number {
  const boxW = Math.max(32, boxWidthNorm * containerWidthPx);
  const boxH = Math.max(20, boxHeightNorm * containerHeightPx);
  const areaPerChar = (boxW * boxH) / Math.max(1, textLength);
  const areaFit = Math.sqrt(areaPerChar) * 0.62;
  const heightCap = boxH * 0.68;
  const raw = Math.min(areaFit, heightCap) * fontScale;
  return Math.round(Math.max(10, Math.min(32, raw)) * 10) / 10;
}
