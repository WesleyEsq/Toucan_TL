// SPDX-License-Identifier: Apache-2.0
// Copyright (C) 2026 Wesley Esquivel

import { useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type {
  DataBoundary,
  EngineErrorEvent,
  Hymt3DownloadProgress,
  LlamaBackend,
  TranslationConfig,
  TranslationMode,
} from "./types/ipc";

const HYMT3_PROGRESS_EVENT = "hymt3_download_progress";
const ENGINE_ERROR_EVENT = "engine_error";

type CustomEndpointMode = "local_openai" | "cloud_byok";

const DEFAULT_URLS: Record<CustomEndpointMode, string> = {
  local_openai: "http://127.0.0.1:11434/v1",
  cloud_byok: "https://api.openai.com/v1",
};

const DEFAULT_MODELS: Record<CustomEndpointMode, string> = {
  local_openai: "qwen2.5:7b",
  cloud_byok: "gpt-4o-mini",
};

function boundaryLabel(boundary: DataBoundary): string {
  switch (boundary) {
    case "ocr_only":
      return "OCR Only";
    case "local_only":
      return "Local Only";
    case "cloud_text":
      return "Cloud Text";
  }
}

function formatProgress(progress: Hymt3DownloadProgress): string {
  if (progress.stage === "complete") return "Ready";
  if (progress.stage === "error") return progress.error ?? "Download failed";
  const prefix = progress.stage === "runtime" ? "Runtime" : "Model";
  if (progress.total_bytes > 0) {
    const pct = Math.min(100, Math.round((progress.done_bytes / progress.total_bytes) * 100));
    const mb = (progress.done_bytes / (1024 * 1024)).toFixed(0);
    return `${prefix}: ${pct}% (${mb} MB)`;
  }
  const mb = (progress.done_bytes / (1024 * 1024)).toFixed(0);
  return `${prefix}: ${mb} MB`;
}

interface TranslatePanelProps {
  config: TranslationConfig | null;
  sourceLang: string;
  onError: (msg: string | null) => void;
}

export function TranslatePanel({ config, sourceLang, onError }: TranslatePanelProps) {
  const [mode, setMode] = useState<TranslationMode>(config?.mode ?? "builtin_hymt3");
  const [llamaBackend, setLlamaBackend] = useState<LlamaBackend>(config?.llama_backend ?? "cpu");
  const [draftUrls, setDraftUrls] = useState<Record<CustomEndpointMode, string>>(() => ({
    local_openai:
      config?.mode === "local_openai" ? config.base_url : DEFAULT_URLS.local_openai,
    cloud_byok: config?.mode === "cloud_byok" ? config.base_url : DEFAULT_URLS.cloud_byok,
  }));
  const [draftModels, setDraftModels] = useState<Record<CustomEndpointMode, string>>(() => ({
    local_openai:
      config?.mode === "local_openai" ? config.model : DEFAULT_MODELS.local_openai,
    cloud_byok: config?.mode === "cloud_byok" ? config.model : DEFAULT_MODELS.cloud_byok,
  }));
  const [targetLang, setTargetLang] = useState(config?.target_lang ?? "en");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [progress, setProgress] = useState<Hymt3DownloadProgress | null>(null);
  const pendingSaveRef = useRef(false);

  const activeEndpointMode: CustomEndpointMode =
    mode === "cloud_byok" ? "cloud_byok" : "local_openai";
  const baseUrl = draftUrls[activeEndpointMode];
  const model = draftModels[activeEndpointMode];

  useEffect(() => {
    if (!config) return;
    setMode(config.mode);
    setLlamaBackend(config.llama_backend);
    setTargetLang(config.target_lang);
    if (config.mode === "local_openai" || config.mode === "cloud_byok") {
      const cfgMode = config.mode;
      setDraftUrls((prev) => ({ ...prev, [cfgMode]: config.base_url }));
      setDraftModels((prev) => ({ ...prev, [cfgMode]: config.model }));
    }
    if (pendingSaveRef.current) {
      pendingSaveRef.current = false;
      setSaving(false);
      setApiKeyInput("");
      setSavedNotice("Saved");
    }
  }, [config]);

  useEffect(() => {
    let active = true;
    const unlistenProgress = listen<Hymt3DownloadProgress>(HYMT3_PROGRESS_EVENT, (event) => {
      if (!active) return;
      setProgress(event.payload);
      if (event.payload.stage === "error" && event.payload.error) {
        onError(event.payload.error);
      }
      if (event.payload.done && event.payload.stage === "complete") {
        setSavedNotice("Downloaded");
      }
    });
    const unlistenError = listen<EngineErrorEvent>(ENGINE_ERROR_EVENT, () => {
      if (!active) return;
      if (pendingSaveRef.current) {
        pendingSaveRef.current = false;
        setSaving(false);
        setSavedNotice(null);
      }
    });
    return () => {
      active = false;
      unlistenProgress.then((fn) => fn()).catch(() => {});
      unlistenError.then((fn) => fn()).catch(() => {});
    };
  }, [onError]);

  const handleModeChange = (nextMode: TranslationMode) => {
    setMode(nextMode);
    setSavedNotice(null);
  };

  const handleSave = async () => {
    onError(null);
    setSavedNotice(null);
    setSaving(true);
    pendingSaveRef.current = true;
    try {
      const params: Record<string, unknown> = {
        mode,
        llama_backend: llamaBackend,
        base_url: baseUrl.trim(),
        model: model.trim(),
        source_lang: sourceLang,
        target_lang: targetLang,
      };
      if (mode === "cloud_byok" && apiKeyInput.trim()) {
        params.api_key = apiKeyInput.trim();
      }
      await invoke("set_translation_config", { params });
    } catch (err: unknown) {
      pendingSaveRef.current = false;
      setSaving(false);
      onError(String(err));
    }
  };

  const handleDownload = async () => {
    onError(null);
    setSavedNotice(null);
    try {
      await invoke("download_hymt3", { llamaBackend });
    } catch (err: unknown) {
      onError(String(err));
    }
  };

  const handleCancelDownload = async () => {
    try {
      await invoke("cancel_hymt3_download");
    } catch (err: unknown) {
      onError(String(err));
    }
  };

  const handleClearKey = async () => {
    onError(null);
    setSavedNotice(null);
    try {
      await invoke("clear_translation_key");
      setApiKeyInput("");
      setSavedNotice("Key cleared");
    } catch (err: unknown) {
      onError(String(err));
    }
  };

  const isDownloading = (config?.downloading ?? false) || (progress !== null && !progress.done);
  const installed =
    config?.hymt3_installed_backends?.[llamaBackend] ?? config?.hymt3_installed ?? false;
  const pct =
    progress && progress.total_bytes > 0
      ? Math.min(100, Math.round((progress.done_bytes / progress.total_bytes) * 100))
      : 0;

  const previewBoundary: DataBoundary =
    mode === "ocr_only" ? "ocr_only" : mode === "cloud_byok" ? "cloud_text" : "local_only";
  const boundaryClass =
    previewBoundary === "local_only"
      ? "badge badge-local"
      : previewBoundary === "cloud_text"
        ? "badge badge-active"
        : "badge";

  return (
    <section className="compact-panel" role="tabpanel" aria-label="Translation provider">
      <div className="setting-row">
        <label className="setting-label" htmlFor="tr-mode">
          Mode
        </label>
        <select
          id="tr-mode"
          className="btn btn-sm"
          value={mode}
          onChange={(e) => handleModeChange(e.target.value as TranslationMode)}
        >
          <option value="builtin_hymt3">Offline (Hy-MT3)</option>
          <option value="cloud_byok">Cloud BYOK</option>
          <option value="local_openai">External Local</option>
          <option value="ocr_only">OCR Only</option>
        </select>
      </div>

      {mode === "builtin_hymt3" && (
        <>
          <div className="setting-row">
            <label className="setting-label" htmlFor="tr-backend">
              Device
            </label>
            <div className="header-row">
              <select
                id="tr-backend"
                className="btn btn-sm"
                value={llamaBackend}
                disabled={isDownloading}
                onChange={(e) => setLlamaBackend(e.target.value as LlamaBackend)}
              >
                <option value="cpu">CPU (0 VRAM)</option>
                <option value="vulkan">Vulkan GPU</option>
              </select>
              <select
                className="btn btn-sm"
                aria-label="Target language"
                value={targetLang}
                onChange={(e) => setTargetLang(e.target.value)}
              >
                <option value="en">→ EN</option>
                <option value="es">→ ES</option>
                <option value="fr">→ FR</option>
                <option value="de">→ DE</option>
                <option value="pt">→ PT</option>
              </select>
            </div>
          </div>

          {isDownloading ? (
            <div className="field-compact">
              <div className="setting-row">
                <span className="field-label">
                  {progress ? formatProgress(progress) : "Starting…"}
                </span>
                <button type="button" className="btn btn-sm" onClick={handleCancelDownload}>
                  Cancel
                </button>
              </div>
              <div className="progress-track" aria-hidden="true">
                <div className="progress-fill" style={{ width: `${pct}%` }} />
              </div>
            </div>
          ) : !installed ? (
            <div className="setting-row">
              <span className="field-label">Hy-MT3-1.8B · Apache 2.0</span>
              <button type="button" className="btn btn-sm btn-primary" onClick={handleDownload}>
                Download (~1.2 GB)
              </button>
            </div>
          ) : (
            <div className="setting-row">
              <span className="field-label">Hy-MT3-1.8B pack</span>
              <span className="saved-note">Ready</span>
            </div>
          )}
        </>
      )}

      {(mode === "local_openai" || mode === "cloud_byok") && (
        <>
          <div className="field-compact">
            <label className="field-label" htmlFor="tr-url">
              Endpoint
            </label>
            <input
              id="tr-url"
              type="text"
              className="text-input"
              value={baseUrl}
              onChange={(e) => {
                const next = e.target.value;
                setDraftUrls((prev) => ({ ...prev, [activeEndpointMode]: next }));
              }}
              placeholder={DEFAULT_URLS[mode]}
            />
          </div>

          <div className="primary-row">
            <input
              type="text"
              className="text-input"
              aria-label="Model name"
              value={model}
              onChange={(e) => {
                const next = e.target.value;
                setDraftModels((prev) => ({ ...prev, [activeEndpointMode]: next }));
              }}
              placeholder={DEFAULT_MODELS[mode]}
            />
            <select
              className="btn btn-sm"
              aria-label="Target language"
              value={targetLang}
              onChange={(e) => setTargetLang(e.target.value)}
            >
              <option value="en">→ EN</option>
              <option value="es">→ ES</option>
              <option value="fr">→ FR</option>
              <option value="de">→ DE</option>
              <option value="pt">→ PT</option>
            </select>
          </div>

          {mode === "cloud_byok" && (
            <div className="primary-row">
              <input
                type="password"
                className="text-input"
                aria-label="API key (stored in OS keyring)"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder={config?.has_api_key ? "Key saved in keyring" : "Paste API key"}
              />
              {config?.has_api_key && (
                <button type="button" className="btn btn-sm" onClick={handleClearKey}>
                  Clear
                </button>
              )}
            </div>
          )}
        </>
      )}

      <div className="panel-footer-actions space-between">
        <span className={boundaryClass} title="Data boundary for this provider">
          {boundaryLabel(previewBoundary)}
        </span>
        <div className="header-row">
          {savedNotice && <span className="saved-note">{savedNotice}</span>}
          <button
            type="button"
            className="btn btn-sm btn-primary"
            disabled={saving || isDownloading}
            onClick={handleSave}
          >
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </section>
  );
}
