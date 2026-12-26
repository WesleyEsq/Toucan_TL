/**
 * IPC contract mirrors for the Tauri shell status payload and Python engine states.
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
