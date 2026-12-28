// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

// Prevents an extra console window on Windows in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    toucantl_lib::run();
}
