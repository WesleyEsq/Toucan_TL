// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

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
    #[error("action cancelled by user")]
    Cancelled,
    #[error("platform command failed: {0}")]
    Failed(String),
}

/// Logical desktop coordinates and dimensions for placing the overlay surface.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct LogicalRect {
    pub x: i32,
    pub y: i32,
    pub width: u32,
    pub height: u32,
}

/// Geometry metadata emitted by the engine when a capture source is selected.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CaptureTarget {
    pub source_type: String,
    pub x: Option<i32>,
    pub y: Option<i32>,
    pub width: Option<u32>,
    pub height: Option<u32>,
    pub mapping_id: Option<String>,
}

impl CaptureTarget {
    /// Returns a complete logical rectangle when both position and positive size are known.
    pub fn logical_rect(&self) -> Option<LogicalRect> {
        match (self.x, self.y, self.width, self.height) {
            (Some(x), Some(y), Some(width), Some(height)) if width > 0 && height > 0 => {
                Some(LogicalRect {
                    x,
                    y,
                    width,
                    height,
                })
            }
            _ => None,
        }
    }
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
    pub overlay_auto_placement: bool,
    pub window_picker_supported: bool,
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

/// Native overlay window control port (click-through, topmost, capture exclusion, placement).
pub trait OverlayController: Send + Sync {
    fn set_click_through(&self, label: &str, enabled: bool) -> Result<(), PlatformError>;
    fn set_exclude_from_capture(&self, label: &str, enabled: bool) -> Result<(), PlatformError>;
    fn set_visible(&self, label: &str, visible: bool) -> Result<(), PlatformError>;
    fn place_overlay(
        &self,
        _overlay_title: &str,
        _rect: LogicalRect,
        _keep_above: bool,
    ) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("overlay placement"))
    }
    fn auto_place_on_window_size(
        &self,
        _overlay_title: &str,
        _main_title: &str,
        _width: u32,
        _height: u32,
        _keep_above: bool,
    ) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("window auto-placement"))
    }
    fn set_keep_above(&self, _overlay_title: &str, _enabled: bool) -> Result<(), PlatformError> {
        Err(PlatformError::Unsupported("keep-above override"))
    }
    fn pick_window_rect(&self) -> Result<LogicalRect, PlatformError> {
        Err(PlatformError::Unsupported("interactive window picker"))
    }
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
