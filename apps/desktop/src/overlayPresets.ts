// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

import type { OverlayBlock } from "./types/ipc";

export interface OverlayPreset {
  id: string;
  label: string;
  hint: string;
  blocks: OverlayBlock[];
}

/** Real Spike 1 RapidOCR bounding boxes and sampled backdrops paired with English text. */
export const OVERLAY_PRESETS: OverlayPreset[] = [
  {
    id: "vn_dialogue",
    label: "Visual Novel (vn_dialogue.jpg)",
    hint: "Warm orange nameplate + translucent gradient dialogue box.",
    blocks: [
      {
        id: "vn-name",
        source_text: "佳織",
        text: "Kaori",
        bbox: { x: 0.0578, y: 0.6271, width: 0.0813, height: 0.0604 },
        orientation: "horizontal",
        backdrop_hex: "#d38d43",
      },
      {
        id: "vn-line",
        source_text: "「あまね、朝からそんな大声、近所迷惑でしょ」",
        text: "\"Amane, yelling like that this early is going to bother the neighbors.\"",
        bbox: { x: 0.0547, y: 0.7188, width: 0.7469, height: 0.0708 },
        orientation: "horizontal",
        backdrop_hex: "#df6e52",
      },
      {
        id: "vn-auto",
        source_text: "auto",
        text: "auto",
        bbox: { x: 0.8953, y: 0.9146, width: 0.1031, height: 0.0833 },
        orientation: "horizontal",
        backdrop_hex: "#de7c85",
      },
    ],
  },
  {
    id: "retro_pc98_zoo",
    label: "Retro PC-98 (retro_pc98_zoo.png)",
    hint: "Dark green dialogue choices + vertical date badge.",
    blocks: [
      {
        id: "zoo-loc",
        source_text: "園内",
        text: "Zoo",
        bbox: { x: 0.1108, y: 0.0879, width: 0.0966, height: 0.0795 },
        orientation: "horizontal",
        backdrop_hex: "#c86d36",
      },
      {
        id: "zoo-year",
        source_text: "94",
        text: "'94",
        bbox: { x: 0.8807, y: 0.1883, width: 0.0511, height: 0.0795 },
        orientation: "horizontal",
        backdrop_hex: "#a44924",
      },
      {
        id: "zoo-date",
        source_text: "年4月24日",
        text: "Apr 24",
        bbox: { x: 0.8835, y: 0.251, width: 0.0483, height: 0.3556 },
        orientation: "vertical",
        backdrop_hex: "#b69249",
      },
      {
        id: "zoo-c1",
        source_text: "動物は自然の中が一番だね。」",
        text: "\"Animals belong in the wild.\"",
        bbox: { x: 0.2074, y: 0.6946, width: 0.5568, height: 0.0711 },
        orientation: "horizontal",
        backdrop_hex: "#246d00",
      },
      {
        id: "zoo-c2",
        source_text: "でも動物園がないとなぁ。",
        text: "\"Still, I'd miss having a zoo.\"",
        bbox: { x: 0.2045, y: 0.7615, width: 0.5341, height: 0.0711 },
        orientation: "horizontal",
        backdrop_hex: "#246d00",
      },
      {
        id: "zoo-c3",
        source_text: "「全然。捕まるほうが悪いんだよ。」",
        text: "\"Not really. Their fault for getting caught.\"",
        bbox: { x: 0.1761, y: 0.8285, width: 0.6705, height: 0.0669 },
        orientation: "horizontal",
        backdrop_hex: "#246d00",
      },
    ],
  },
  {
    id: "manga_spread",
    label: "B&W Manga (manga_spread.jpg)",
    hint: "8 merged vertical speech bubbles with light paper backdrops.",
    blocks: [
      {
        id: "m-1",
        source_text: "ああああー",
        text: "AAAAH—!",
        bbox: { x: 0.4029, y: 0.154, width: 0.0271, height: 0.1345 },
        orientation: "vertical",
        backdrop_hex: "#fcfafc",
      },
      {
        id: "m-2",
        source_text: "うばわれちまったな…なぜ？どうやって",
        text: "It's been stolen... Why? How?!",
        bbox: { x: 0.2286, y: 0.1618, width: 0.0743, height: 0.1111 },
        orientation: "vertical",
        backdrop_hex: "#edebee",
      },
      {
        id: "m-3",
        source_text: "たいへんだ",
        text: "This is bad!",
        bbox: { x: 0.2214, y: 0.2749, width: 0.0343, height: 0.1404 },
        orientation: "vertical",
        backdrop_hex: "#fefefe",
      },
      {
        id: "m-4",
        source_text: "てめーら見えなかったのか！",
        text: "Didn't you bastards see it?!",
        bbox: { x: 0.1286, y: 0.0175, width: 0.0729, height: 0.1598 },
        orientation: "vertical",
        backdrop_hex: "#f6f4f7",
      },
      {
        id: "m-5",
        source_text: "見えないのなら",
        text: "If you can't see it...",
        bbox: { x: 0.1486, y: 0.4347, width: 0.0671, height: 0.0916 },
        orientation: "vertical",
        backdrop_hex: "#fefefe",
      },
      {
        id: "m-6",
        source_text: "じょ…",
        text: "Jo...",
        bbox: { x: 0.0843, y: 0.7563, width: 0.0586, height: 0.1774 },
        orientation: "vertical",
        backdrop_hex: "#fefefe",
      },
      {
        id: "m-7",
        source_text: "どうだ",
        text: "How's this?",
        bbox: { x: 0.06, y: 0.4366, width: 0.0243, height: 0.0721 },
        orientation: "vertical",
        backdrop_hex: "#fdfcfd",
      },
      {
        id: "m-8",
        source_text: "今のおれの「悪霊」が！",
        text: "My \"evil spirit\" just now!",
        bbox: { x: 0.0114, y: 0.0253, width: 0.0386, height: 0.3216 },
        orientation: "vertical",
        backdrop_hex: "#f6f5f7",
      },
    ],
  },
];

export const DEFAULT_OVERLAY_STYLE = {
  padding_px: 8,
  font_scale: 1.0,
  backdrop_opacity: 1.0,
  show_outlines: false,
  border_radius_px: 6,
};
