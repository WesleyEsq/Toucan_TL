// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

//! Linux Wayland OS shell adapter with KDE Plasma 6 KWin overlay placement via D-Bus.

use std::fs::{self, OpenOptions};
use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicU64, Ordering};

use super::{
    HotkeyAction, HotkeyManager, LogicalRect, OverlayController, PlatformBundle,
    PlatformCapabilities, PlatformError, PlatformId,
};

static SCRIPT_COUNTER: AtomicU64 = AtomicU64::new(1);

fn binary_in_path(name: &str) -> bool {
    let Some(path_var) = std::env::var_os("PATH") else {
        return false;
    };
    std::env::split_paths(&path_var).any(|dir| dir.join(name).is_file())
}

fn is_kde_wayland_available() -> bool {
    let desktop = std::env::var("XDG_CURRENT_DESKTOP").unwrap_or_default();
    let is_kde = desktop.to_ascii_lowercase().contains("kde");
    let has_wayland = std::env::var_os("WAYLAND_DISPLAY").is_some();
    is_kde && has_wayland && binary_in_path("gdbus")
}

/// Extracts the integer script ID from `gdbus` output like `(1,)` or `(int32 1,)`.
pub(crate) fn parse_kwin_load_script_id(output: &str) -> Option<i64> {
    let trimmed = output.trim();
    let inner = trimmed.strip_prefix('(')?.strip_suffix(')')?;
    let first = inner.split(',').next()?.trim();
    let token = first.split_whitespace().last()?;
    token.parse::<i64>().ok()
}

/// Extracts a numeric value for `key` from a `gdbus`-formatted GVariant dict string.
fn extract_gvariant_number(text: &str, key: &str) -> Option<f64> {
    let needle = format!("'{key}': <");
    let start = text.find(&needle)? + needle.len();
    let rest = &text[start..];
    let end = rest.find('>')?;
    let raw = rest[..end].trim();
    let num_token = raw.split_whitespace().last()?;
    num_token.parse::<f64>().ok()
}

/// Parses `org.kde.KWin.queryWindowInfo` GVariant output into a `LogicalRect`.
pub(crate) fn parse_kwin_window_info(output: &str) -> Result<LogicalRect, PlatformError> {
    let trimmed = output.trim();
    if trimmed == "({},)" || trimmed == "{}" || trimmed.is_empty() {
        return Err(PlatformError::Cancelled);
    }

    let x = extract_gvariant_number(trimmed, "x")
        .ok_or_else(|| PlatformError::Failed("KWin window info missing 'x'".to_string()))?;
    let y = extract_gvariant_number(trimmed, "y")
        .ok_or_else(|| PlatformError::Failed("KWin window info missing 'y'".to_string()))?;
    let w = extract_gvariant_number(trimmed, "width")
        .ok_or_else(|| PlatformError::Failed("KWin window info missing 'width'".to_string()))?;
    let h = extract_gvariant_number(trimmed, "height")
        .ok_or_else(|| PlatformError::Failed("KWin window info missing 'height'".to_string()))?;

    let width = w.round().max(0.0) as u32;
    let height = h.round().max(0.0) as u32;
    if width == 0 || height == 0 {
        return Err(PlatformError::Cancelled);
    }

    Ok(LogicalRect {
        x: x.round() as i32,
        y: y.round() as i32,
        width,
        height,
    })
}

struct TempKwinScript {
    path: PathBuf,
    plugin_name: String,
    loaded: bool,
}

impl Drop for TempKwinScript {
    fn drop(&mut self) {
        if self.loaded {
            let _ = Command::new("gdbus")
                .args([
                    "call",
                    "--session",
                    "--dest",
                    "org.kde.KWin",
                    "--object-path",
                    "/Scripting",
                    "--method",
                    "org.kde.kwin.Scripting.unloadScript",
                    &self.plugin_name,
                ])
                .output();
        }
        let _ = fs::remove_file(&self.path);
    }
}

fn run_kwin_script(js_source: &str, tag: &str) -> Result<(), PlatformError> {
    if !is_kde_wayland_available() {
        return Err(PlatformError::Unsupported(
            "KWin scripting is only available on KDE Plasma Wayland with gdbus",
        ));
    }

    let seq = SCRIPT_COUNTER.fetch_add(1, Ordering::Relaxed);
    let pid = std::process::id();
    let plugin_name = format!("toucantl_{tag}_{pid}_{seq}");
    let base_dir = std::env::var_os("XDG_RUNTIME_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir);
    let path = base_dir.join(format!("{plugin_name}.js"));

    {
        let mut file = OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&path)
            .map_err(|err| PlatformError::Failed(format!("failed to create KWin script: {err}")))?;
        file.write_all(js_source.as_bytes())
            .map_err(|err| PlatformError::Failed(format!("failed to write KWin script: {err}")))?;
    }

    let mut guard = TempKwinScript {
        path: path.clone(),
        plugin_name: plugin_name.clone(),
        loaded: false,
    };

    let path_str = path.to_string_lossy().to_string();
    let load_out = Command::new("gdbus")
        .args([
            "call",
            "--session",
            "--dest",
            "org.kde.KWin",
            "--object-path",
            "/Scripting",
            "--method",
            "org.kde.kwin.Scripting.loadScript",
            &path_str,
            &plugin_name,
        ])
        .output()
        .map_err(|err| PlatformError::Failed(format!("gdbus loadScript failed: {err}")))?;

    if !load_out.status.success() {
        let stderr = String::from_utf8_lossy(&load_out.stderr);
        return Err(PlatformError::Failed(format!(
            "KWin loadScript failed: {}",
            stderr.trim()
        )));
    }
    guard.loaded = true;

    let stdout = String::from_utf8_lossy(&load_out.stdout);
    let Some(script_id) = parse_kwin_load_script_id(&stdout) else {
        return Err(PlatformError::Failed(format!(
            "unexpected KWin script id: {}",
            stdout.trim()
        )));
    };

    let script_obj = format!("/Scripting/Script{script_id}");
    let run_out = Command::new("gdbus")
        .args([
            "call",
            "--session",
            "--dest",
            "org.kde.KWin",
            "--object-path",
            &script_obj,
            "--method",
            "org.kde.kwin.Script.run",
        ])
        .output()
        .map_err(|err| PlatformError::Failed(format!("gdbus script run failed: {err}")))?;

    if !run_out.status.success() {
        let stderr = String::from_utf8_lossy(&run_out.stderr);
        return Err(PlatformError::Failed(format!(
            "KWin script run failed: {}",
            stderr.trim()
        )));
    }

    Ok(())
}

fn json_str(value: &str) -> String {
    serde_json::to_string(value).unwrap_or_else(|_| "\"\"".to_string())
}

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

    fn place_overlay(
        &self,
        overlay_title: &str,
        rect: LogicalRect,
        keep_above: bool,
    ) -> Result<(), PlatformError> {
        let js = format!(
            "(function () {{\n\
               const title = {title};\n\
               const rect = {{ x: {x}, y: {y}, width: {w}, height: {h} }};\n\
               const keepAbove = {keep_above};\n\
               const wins = workspace.windowList();\n\
               const target = wins.find((w) => w.caption === title);\n\
               if (!target) return;\n\
               if (workspace.screens && workspace.screens.length > 0) {{\n\
                 const cx = rect.x + rect.width / 2;\n\
                 const cy = rect.y + rect.height / 2;\n\
                 const screen = workspace.screens.find((s) => {{\n\
                   const g = s.geometry;\n\
                   return g && cx >= g.x && cx < g.x + g.width && cy >= g.y && cy < g.y + g.height;\n\
                 }});\n\
                 if (screen && target.output !== screen) {{\n\
                   target.output = screen;\n\
                 }}\n\
               }}\n\
               target.keepAbove = keepAbove;\n\
               target.frameGeometry = rect;\n\
             }})();\n",
            title = json_str(overlay_title),
            x = rect.x,
            y = rect.y,
            w = rect.width,
            h = rect.height,
            keep_above = if keep_above { "true" } else { "false" },
        );
        run_kwin_script(&js, "place")
    }

    fn auto_place_on_window_size(
        &self,
        overlay_title: &str,
        main_title: &str,
        width: u32,
        height: u32,
        keep_above: bool,
    ) -> Result<(), PlatformError> {
        let js = format!(
            "(function () {{\n\
               const title = {title};\n\
               const mainTitle = {main_title};\n\
               const tw = {tw};\n\
               const th = {th};\n\
               const keepAbove = {keep_above};\n\
               const wins = workspace.windowList();\n\
               const overlay = wins.find((w) => w.caption === title);\n\
               if (!overlay) return;\n\
               const tol = 8;\n\
               const matches = wins.filter((w) => {{\n\
                 if (!w.normalWindow || w.minimized) return false;\n\
                 if (w.caption === title || w.caption === mainTitle) return false;\n\
                 const cg = w.clientGeometry || w.frameGeometry;\n\
                 const fg = w.frameGeometry;\n\
                 const dpr = (w.output && w.output.devicePixelRatio) ? w.output.devicePixelRatio : 1;\n\
                 const near = (g, scale) =>\n\
                   g &&\n\
                   Math.abs(Math.round(g.width * scale) - tw) <= tol &&\n\
                   Math.abs(Math.round(g.height * scale) - th) <= tol;\n\
                 return near(cg, 1) || near(cg, dpr) || near(fg, 1) || near(fg, dpr);\n\
               }});\n\
               if (matches.length !== 1) return;\n\
               const target = matches[0];\n\
               if (target.output && overlay.output !== target.output) {{\n\
                 overlay.output = target.output;\n\
               }}\n\
               overlay.keepAbove = keepAbove;\n\
               const tg = target.clientGeometry || target.frameGeometry;\n\
               overlay.frameGeometry = {{ x: tg.x, y: tg.y, width: tg.width, height: tg.height }};\n\
             }})();\n",
            title = json_str(overlay_title),
            main_title = json_str(main_title),
            tw = width,
            th = height,
            keep_above = if keep_above { "true" } else { "false" },
        );
        run_kwin_script(&js, "matchwin")
    }

    fn set_keep_above(&self, overlay_title: &str, enabled: bool) -> Result<(), PlatformError> {
        let js = format!(
            "(function () {{\n\
               const title = {title};\n\
               const keepAbove = {keep_above};\n\
               const wins = workspace.windowList();\n\
               const target = wins.find((w) => w.caption === title);\n\
               if (target) target.keepAbove = keepAbove;\n\
             }})();\n",
            title = json_str(overlay_title),
            keep_above = if enabled { "true" } else { "false" },
        );
        run_kwin_script(&js, "keepabove")
    }

    fn pick_window_rect(&self) -> Result<LogicalRect, PlatformError> {
        if !is_kde_wayland_available() {
            return Err(PlatformError::Unsupported(
                "interactive window picker requires KDE Plasma Wayland",
            ));
        }

        let out = Command::new("gdbus")
            .args([
                "call",
                "--session",
                "--dest",
                "org.kde.KWin",
                "--object-path",
                "/KWin",
                "--method",
                "org.kde.KWin.queryWindowInfo",
            ])
            .output()
            .map_err(|err| PlatformError::Failed(format!("queryWindowInfo failed: {err}")))?;

        if !out.status.success() {
            let stderr = String::from_utf8_lossy(&out.stderr);
            if stderr.to_ascii_lowercase().contains("cancel") {
                return Err(PlatformError::Cancelled);
            }
            return Err(PlatformError::Failed(format!(
                "queryWindowInfo failed: {}",
                stderr.trim()
            )));
        }

        let stdout = String::from_utf8_lossy(&out.stdout);
        parse_kwin_window_info(&stdout)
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
    let kde_kwin = is_kde_wayland_available();
    PlatformBundle {
        capabilities: PlatformCapabilities {
            platform: PlatformId::Linux,
            overlay_exclude_from_capture: false,
            global_hotkeys_supported: false,
            overlay_auto_placement: kde_kwin,
            window_picker_supported: kde_kwin,
        },
        overlay: Box::new(LinuxOverlayController),
        hotkeys: Box::new(LinuxHotkeyManager),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_kwin_load_script_id_variants() {
        assert_eq!(parse_kwin_load_script_id("(1,)\n"), Some(1));
        assert_eq!(parse_kwin_load_script_id("(int32 42,)\n"), Some(42));
        assert_eq!(parse_kwin_load_script_id("()"), None);
    }

    #[test]
    fn parses_kwin_window_info_gvariant_output() {
        let sample = "({'caption': <'Game'>, 'x': <double 1920.0>, 'y': <double 48.0>, 'width': <double 1280.0>, 'height': <double 720.0>},)\n";
        assert_eq!(
            parse_kwin_window_info(sample),
            Ok(LogicalRect {
                x: 1920,
                y: 48,
                width: 1280,
                height: 720,
            })
        );

        let ints =
            "({'x': <int32 0>, 'y': <int32 0>, 'width': <int32 1920>, 'height': <int32 1080>},)";
        assert_eq!(
            parse_kwin_window_info(ints),
            Ok(LogicalRect {
                x: 0,
                y: 0,
                width: 1920,
                height: 1080,
            })
        );

        assert_eq!(
            parse_kwin_window_info("({},)"),
            Err(PlatformError::Cancelled)
        );
    }
}
