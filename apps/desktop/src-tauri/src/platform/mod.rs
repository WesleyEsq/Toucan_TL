//! OS shell abstraction layer for overlays and global hotkeys.
//! All `#[cfg(target_os = ...)]` branching stays inside this module.

use serde::{Deserialize, Serialize};
use thiserror::Error;

#[cfg(target_os = "linux")]
mod linux;
#[cfg(not(any(target_os = "windows", target_os = "linux")))]
mod unsupported;
#[cfg(target_os = "windows")]
mod windows;

/// Errors produced by OS overlay or hotkey adapters.
#[derive(Debug, Error, Clone, PartialEq, Eq)]
pub enum PlatformError {
    #[error("feature is not supported on this platform: {0}")]
    Unsupported(&'static str),
    #[error("platform implementation pending: {0}")]
    NotImplemented(&'static str),
}

/// Identifies the host operating system family.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PlatformId {
    Windows,
    Linux,
    Unsupported,
}

/// OS shell capabilities reported to the Web UI.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlatformCapabilities {
    pub platform: PlatformId,
    pub overlay_exclude_from_capture: bool,
    pub global_hotkeys_supported: bool,
}

/// Action identifier bound to a global hotkey.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum HotkeyAction {
    SnipAndTranslate,
    FullScreenTranslate,
    ToggleWatchPause,
    ToggleClickThrough,
}

/// Native overlay window control port (click-through, topmost, capture exclusion).
pub trait OverlayController: Send + Sync {
    fn set_click_through(&self, label: &str, enabled: bool) -> Result<(), PlatformError>;
    fn set_exclude_from_capture(&self, label: &str, enabled: bool) -> Result<(), PlatformError>;
    fn set_visible(&self, label: &str, visible: bool) -> Result<(), PlatformError>;
}

/// Global hotkey registration port.
pub trait HotkeyManager: Send + Sync {
    fn register(&self, action: HotkeyAction, accelerator: &str) -> Result<(), PlatformError>;
    fn unregister_all(&self) -> Result<(), PlatformError>;
}

/// Composition bundle holding the active platform's OS shell adapters.
pub struct PlatformBundle {
    pub capabilities: PlatformCapabilities,
    pub overlay: Box<dyn OverlayController>,
    pub hotkeys: Box<dyn HotkeyManager>,
}

/// Constructs the OS shell adapter bundle for the current compile target.
pub fn create_platform_bundle() -> PlatformBundle {
    #[cfg(target_os = "windows")]
    {
        windows::build_bundle()
    }
    #[cfg(target_os = "linux")]
    {
        linux::build_bundle()
    }
    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    {
        unsupported::build_bundle()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn create_platform_bundle_matches_compile_target() {
        let bundle = create_platform_bundle();
        #[cfg(target_os = "linux")]
        {
            assert_eq!(bundle.capabilities.platform, PlatformId::Linux);
            assert!(!bundle.capabilities.overlay_exclude_from_capture);
        }
        #[cfg(target_os = "windows")]
        {
            assert_eq!(bundle.capabilities.platform, PlatformId::Windows);
            assert!(bundle.capabilities.overlay_exclude_from_capture);
            assert!(bundle.capabilities.global_hotkeys_supported);
        }
        #[cfg(not(any(target_os = "windows", target_os = "linux")))]
        {
            assert_eq!(bundle.capabilities.platform, PlatformId::Unsupported);
            assert!(!bundle.capabilities.overlay_exclude_from_capture);
        }
    }
}
