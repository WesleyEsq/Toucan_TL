// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

//! Fallback OS shell bundle for unsupported compilation targets.

use super::{
    HotkeyAction, HotkeyManager, OverlayController, PlatformBundle, PlatformCapabilities,
    PlatformError, PlatformId,
};

struct UnsupportedPlatform;

impl OverlayController for UnsupportedPlatform {
    fn set_click_through(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay"))
    }

    fn set_exclude_from_capture(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay capture exclusion"))
    }

    fn set_visible(&self, _label: &str, _visible: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay"))
    }
}

impl HotkeyManager for UnsupportedPlatform {
    fn register(&self, _action: HotkeyAction, _accelerator: &str) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("global hotkeys"))
    }

    fn unregister_all(&self) -> Result<(), PlatformError> {
        Ok(())
    }
}

/// Builds a non-functional fallback bundle for unsupported OS targets.
pub fn build_bundle() -> PlatformBundle {
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Unsupported,
            overlay_exclude_from_capture: false,
            global_hotkeys_supported: false,
            overlay_auto_placement: false,
            window_picker_supported: false,
        },
        overlay: Box::new(UnsupportedPlatform),
        hotkeys: Box::new(UnsupportedPlatform),
    }
}
