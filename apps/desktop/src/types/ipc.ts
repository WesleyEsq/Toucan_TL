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
  frame_width: number | null;
  frame_height: number | null;
  preset_id: string;
  blocks: OverlayBlock[];
  style: OverlayStyle;
}
