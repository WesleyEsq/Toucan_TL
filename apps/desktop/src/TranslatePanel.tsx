import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import type { DataBoundary, TranslationConfig, TranslationMode } from "./types/ipc";

const DEFAULT_URLS: Record<Exclude<TranslationMode, "ocr_only">, string> = {
  local_openai: "http://127.0.0.1:11434/v1",
  cloud_byok: "https://api.openai.com/v1",
};

const DEFAULT_MODELS: Record<Exclude<TranslationMode, "ocr_only">, string> = {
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

interface TranslatePanelProps {
  config: TranslationConfig | null;
  sourceLang: string;
  onError: (msg: string | null) => void;
}

export function TranslatePanel({ config, sourceLang, onError }: TranslatePanelProps) {
  const [mode, setMode] = useState<TranslationMode>(config?.mode ?? "ocr_only");
  const [baseUrl, setBaseUrl] = useState(config?.base_url ?? DEFAULT_URLS.local_openai);
  const [model, setModel] = useState(config?.model ?? DEFAULT_MODELS.local_openai);
  const [targetLang, setTargetLang] = useState(config?.target_lang ?? "en");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!config) return;
    setMode(config.mode);
    setBaseUrl(config.base_url);
    setModel(config.model);
    setTargetLang(config.target_lang);
  }, [config]);

  const handleModeChange = (nextMode: TranslationMode) => {
    setMode(nextMode);
    setSavedNotice(null);
    if (nextMode !== "ocr_only") {
      setBaseUrl(DEFAULT_URLS[nextMode]);
      setModel(DEFAULT_MODELS[nextMode]);
    }
  };

  const handleSave = async () => {
    onError(null);
    setSavedNotice(null);
    setSaving(true);
    try {
      const params: Record<string, unknown> = {
        mode,
        base_url: baseUrl.trim(),
        model: model.trim(),
        source_lang: sourceLang,
        target_lang: targetLang,
      };
      if (mode === "cloud_byok" && apiKeyInput.trim()) {
        params.api_key = apiKeyInput.trim();
      }
      await invoke("set_translation_config", { params });
      // Clear secret input immediately after forwarding to the OS keyring.
      setApiKeyInput("");
      setSavedNotice("Saved");
    } catch (err: unknown) {
      onError(String(err));
    } finally {
      setSaving(false);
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

  const previewBoundary: DataBoundary =
    mode === "ocr_only" ? "ocr_only" : mode === "local_openai" ? "local_only" : "cloud_text";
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
          <option value="ocr_only">OCR Only</option>
          <option value="local_openai">Local (Ollama)</option>
          <option value="cloud_byok">Cloud BYOK</option>
        </select>
      </div>

      {mode !== "ocr_only" && (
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
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder={DEFAULT_URLS[mode]}
            />
          </div>

          <div className="primary-row">
            <input
              type="text"
              className="text-input"
              aria-label="Model name"
              value={model}
              onChange={(e) => setModel(e.target.value)}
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
            disabled={saving}
            onClick={handleSave}
          >
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </section>
  );
}
