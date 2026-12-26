//! Linux Wayland OS shell stubs for overlays and global hotkeys.

use super::{
    HotkeyAction, HotkeyManager, OverlayController, PlatformBundle, PlatformCapabilities,
    PlatformError, PlatformId,
};

struct LinuxOverlayController;

impl OverlayController for LinuxOverlayController {
    fn set_click_through(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "Wayland compositor click-through input region",
        ))
    }

    fn set_exclude_from_capture(&self, _label: &str, _enabled: bool) -> Result<(), PlatformError> {
        // Wayland provides no equivalent to WDA_EXCLUDEFROMCAPTURE.
        Err(PlatformError::Unsupported(
            "exclude-from-capture is unavailable on Wayland",
        ))
    }

    fn set_visible(&self, _label: &str, _visible: bool) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented("Wayland overlay visibility"))
    }
}

struct LinuxHotkeyManager;

impl HotkeyManager for LinuxHotkeyManager {
    fn register(&self, _action: HotkeyAction, _accelerator: &str) -> Result<(), PlatformError> {
        Err(PlatformError::NotImplemented(
            "xdg-desktop-portal GlobalShortcuts registration",
        ))
    }

    fn unregister_all(&self) -> Result<(), PlatformError> {
        Ok(())
    }
}

/// Builds the Linux Wayland OS shell adapter bundle.
pub fn build_bundle() -> PlatformBundle {
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Linux,
            overlay_exclude_from_capture: false,
            global_hotkeys_supported: false,
        },
        overlay: Box::new(LinuxOverlayController),
        hotkeys: Box::new(LinuxHotkeyManager),
    }
}
