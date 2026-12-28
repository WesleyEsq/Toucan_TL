// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

/**
 * IPC contract mirrors for the Tauri shell status payload, overlay state, and engine states.
 */

export type PlatformId = "windows" | "linux" | "unsupported";

export type EngineStatus =
  | { kind: "stopped" }
  | { kind: "starting" }
  | { kind: "ready"; version: string }
  | { kind: "error"; message: string };

export type SessionState =
  | { kind: "idle" }
  | { kind: "waiting_permission" }
  | { kind: "watching" }
  | { kind: "snipping" }
  | { kind: "translating"; seq_id: number }
  | { kind: "paused"; reason: string }
  | { kind: "error"; code: string; message: string };

export interface PlatformCapabilities {
  platform: PlatformId;
  overlay_exclude_from_capture: boolean;
  global_hotkeys_supported: boolean;
  overlay_auto_placement: boolean;
  window_picker_supported: boolean;
}

export interface LogicalRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export type CaptureSourceType = "monitor" | "window" | "virtual" | "unknown";

export interface CaptureTarget {
  source_type: CaptureSourceType;
  x: number | null;
  y: number | null;
  width: number | null;
  height: number | null;
  mapping_id: string | null;
}

export interface AppStatusSnapshot {
  version: string;
  engine_status: EngineStatus;
  capabilities: PlatformCapabilities;
}

export interface NormalizedRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface OverlayBlock {
  id: string;
  text: string;
  source_text: string;
  bbox: NormalizedRect;
  orientation: "horizontal" | "vertical";
  backdrop_hex: string;
}

export interface OverlayStyle {
  padding_px: number;
  font_scale: number;
  backdrop_opacity: number;
  show_outlines: boolean;
  border_radius_px: number;
}

export interface OverlayStatePayload {
  visible: boolean;
  click_through: boolean;
  always_on_top: boolean;
  fullscreen: boolean;
  selecting_region: boolean;
  crop_rect: NormalizedRect | null;
  frame_width: number | null;
  frame_height: number | null;
  target: CaptureTarget | null;
  target_rect: LogicalRect | null;
  placement_status: string;
  preset_id: string;
  blocks: OverlayBlock[];
  style: OverlayStyle;
}

export type TranslationMode = "builtin_hymt3" | "ocr_only" | "local_openai" | "cloud_byok";
export type DataBoundary = "ocr_only" | "local_only" | "cloud_text";
export type LlamaBackend = "cpu" | "vulkan";

export interface TranslationConfig {
  mode: TranslationMode;
  base_url: string;
  model: string;
  source_lang: string;
  target_lang: string;
  stability_ms: number;
  llama_backend: LlamaBackend;
  data_boundary: DataBoundary;
  has_api_key: boolean;
  hymt3_installed: boolean;
  hymt3_installed_backends?: Record<LlamaBackend, boolean>;
  downloading: boolean;
}

export interface Hymt3DownloadProgress {
  stage: "runtime" | "model" | "complete" | "error";
  backend: LlamaBackend;
  done_bytes: number;
  total_bytes: number;
  done: boolean;
  error: string | null;
}

export interface EngineErrorEvent {
  code: string;
  message: string;
}
