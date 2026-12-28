// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

import assert from "node:assert/strict";
import { test } from "node:test";
import {
  estimateBoxFontPx,
  hexWithAlpha,
  layoutOverlayBoxes,
  parseHexRgb,
  pickReadableTextColor,
} from "./contrast.ts";

test("parseHexRgb handles valid hex and falls back safely", () => {
  assert.deepEqual(parseHexRgb("#246d00"), { r: 36, g: 109, b: 0 });
  assert.deepEqual(parseHexRgb("#FFFFFF"), { r: 255, g: 255, b: 255 });
  assert.deepEqual(parseHexRgb("invalid"), { r: 28, g: 29, b: 33 });
});

test("pickReadableTextColor chooses dark ink on light/pink backdrops and light ink on dark ones", () => {
  assert.equal(pickReadableTextColor("#f6f4f7"), "#141414");
  assert.equal(pickReadableTextColor("#fffa96"), "#141414");
  assert.equal(pickReadableTextColor("#f56c8a"), "#141414");
  assert.equal(pickReadableTextColor("#df6e52"), "#f7f7f7");
  assert.equal(pickReadableTextColor("#246d00"), "#f7f7f7");
  assert.equal(pickReadableTextColor("#000000"), "#f7f7f7");
});

test("hexWithAlpha clamps opacity to [0, 1]", () => {
  assert.equal(hexWithAlpha("#df6e52", 1.0), "rgba(223, 110, 82, 1.00)");
  assert.equal(hexWithAlpha("#000000", 1.5), "rgba(0, 0, 0, 1.00)");
  assert.equal(hexWithAlpha("#000000", -0.2), "rgba(0, 0, 0, 0.00)");
});

test("layoutOverlayBoxes widens narrow vertical bubbles without overlapping neighbors", () => {
  const boxes = layoutOverlayBoxes([
    {
      // Left edge vertical strip (Jotaro's "My evil spirit just now!")
      bbox: { x: 0.0114, y: 0.0253, width: 0.0386, height: 0.3216 },
      orientation: "vertical",
      text: 'My "evil spirit" just now!',
    },
    {
      // Right neighbor bubble ("Didn't you bastards see it?!")
      bbox: { x: 0.1286, y: 0.0175, width: 0.0729, height: 0.1598 },
      orientation: "vertical",
      text: "Didn't you bastards see it?!",
    },
  ]);

  const leftBox = boxes[0];
  const rightBox = boxes[1];
  assert.ok(leftBox && rightBox);
  assert.ok(leftBox.width > 0.0386);
  // Expanded left box must stop before the neighbor bubble on its right.
  assert.ok(leftBox.x + leftBox.width <= rightBox.x + 1e-6);
});

test("estimateBoxFontPx scales monotonically and respects bounds", () => {
  const normal = estimateBoxFontPx(0.7, 0.1, 640, 480, 40, 1.0);
  const larger = estimateBoxFontPx(0.7, 0.1, 640, 480, 40, 1.25);
  assert.ok(larger > normal);
  assert.ok(normal >= 10 && normal <= 32);
  assert.equal(estimateBoxFontPx(0.01, 0.01, 200, 200, 200, 1.0), 10);
});
