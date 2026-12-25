/**
 * IPC contract mirrors for the Rust core status payload.
 * Will be auto-generated from Rust serde types once IPC codegen is wired.
 */

export type PlatformId = "windows" | "linux" | "unsupported";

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
  capture_supported: boolean;
  overlay_exclude_from_capture: boolean;
  native_ocr_available: boolean;
  global_hotkeys_supported: boolean;
  secure_keyring_available: boolean;
}

export interface AppStatusSnapshot {
  version: string;
  session_id: number;
  session_state: SessionState;
  capabilities: PlatformCapabilities;
}
