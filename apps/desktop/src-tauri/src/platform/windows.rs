// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

//! Windows 10/11 OS shell stubs for Win32 overlays and global hotkeys.
//! Concrete Win32 calls (`WS_EX_TRANSPARENT`, `WDA_EXCLUDEFROMCAPTURE`, `RegisterHotKey`)
//! are implemented and verified on Windows in Phase 3.

use super::{
    HotkeyAction, HotkeyManager, OverlayController, PlatformBundle, PlatformCapabilities,
    PlatformError, PlatformId,
};

struct WindowsOverlayController;

impl OverlayController for WindowsOverlayController {
    fn set_click_through(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Win32 WS_EX_TRANSPARENT / WS_EX_LAYERED toggle",
        ))
    }

    fn set_exclude_from_capture(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Win32 SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)",
        ))
    }

    fn set_visible(&self, _label: &str, _visible: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("Win32 overlay visibility"))
    }
}

struct WindowsHotkeyManager;

impl HotkeyManager for WindowsHotkeyManager {
    fn register(&self, _action: HotkeyAction, _accelerator: &str) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("Win32 RegisterHotKey"))
    }

    fn unregister_all(&self) -> Result<(), PlatformError> {
        Ok(())
    }
}

/// Builds the Windows OS shell adapter bundle.
pub fn build_bundle() -> PlatformBundle {
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Windows,
            overlay_exclude_from_capture: true,
            global_hotkeys_supported: true,
            overlay_auto_placement: true,
            window_picker_supported: true,
        },
        overlay: Box::new(WindowsOverlayController),
        hotkeys: Box::new(WindowsHotkeyManager),
    }
}
