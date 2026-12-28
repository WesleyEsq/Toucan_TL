#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Wesley Esquivel

# Benchmark `tencent/Hy-MT3-1.8B-GGUF` (Apache 2.0) on CPU using a standalone
# prebuilt `llama-server` binary inside /tmp (zero system installs, zero PyTorch).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENGINE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${ENGINE_DIR}"

OCR_JSON="/tmp/ocr_samples.json"
LLAMA_DIR="/tmp/llama-cpp"
MODEL_DIR="/tmp/hymt3"
MODEL_FILE="${MODEL_DIR}/Hy-MT3-1.8B-Q4_K_M.gguf"
OUT_JSON="/tmp/bench_hymt3_1.8b.json"
PORT="${PORT:-18089}"
THREADS="${THREADS:-4}"
GPU_LAYERS=0

for arg in "$@"; do
  case "${arg}" in
    --vulkan)
      BACKEND="vulkan"
      GPU_LAYERS=99
      ;;
    --threads=*)
      THREADS="${arg#*=}"
      ;;
    -h|--help)
      echo "Usage: $0 [--vulkan] [--threads=N]"
      exit 0
      ;;
    *)
      echo "Unknown option: ${arg}" >&2
      exit 2
      ;;
  esac
done
BACKEND="${BACKEND:-cpu}"

echo "==> [1/4] Ensuring httpx in apps/engine/.venv"
if ! .venv/bin/python -c "import httpx" >/dev/null 2>&1; then
  uv pip install -e '.[translate]'
fi

echo "==> [2/4] Ensuring OCR benchmark baseline (${OCR_JSON})"
if [[ ! -s "${OCR_JSON}" ]]; then
  .venv/bin/toucantl-engine bench local_samples --lang ja --runs 1 > "${OCR_JSON}"
fi

echo "==> [3/4] Fetching prebuilt llama-server (${BACKEND}) + Hy-MT3-1.8B-Q4_K_M.gguf into /tmp"
.venv/bin/python - "${LLAMA_DIR}" "${MODEL_FILE}" "${BACKEND}" <<'PY'
import hashlib
import os
import re
import sys
import tarfile
from pathlib import Path
import httpx

llama_dir = Path(sys.argv[1])
model_file = Path(sys.argv[2])
backend = sys.argv[3]

def find_llama_server(root: Path) -> Path | None:
    for candidate in root.rglob("llama-server"):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None

def stream_download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    sha = hashlib.sha256()
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=300.0) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or 0)
            label = f" ({total / (1024 * 1024):.1f} MB)" if total else ""
            print(f"    [fetch] {dest.name}{label}")
            with tmp.open("wb") as handle:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    if chunk:
                        handle.write(chunk)
                        sha.update(chunk)
        os.replace(tmp, dest)
        print(f"    [ready] {dest.name} sha256={sha.hexdigest()[:16]}...")
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise

marker = llama_dir / f".backend_{backend}"
if not (marker.is_file() and find_llama_server(llama_dir)):
    print(f"  -> Finding recent ggml-org/llama.cpp Linux x64 ({backend}) release")
    rels = httpx.get(
        "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15",
        headers={"Accept": "application/vnd.github+json"},
        follow_redirects=True,
        timeout=30.0,
    )
    rels.raise_for_status()
    if backend == "vulkan":
        pattern = re.compile(r"^llama-.+-bin-ubuntu-vulkan-x64\.(tar\.gz|zip)$")
    else:
        pattern = re.compile(r"^llama-.+-bin-ubuntu-x64\.(tar\.gz|zip)$")

    match = None
    tag = None
    for release in rels.json():
        for asset in release.get("assets", []):
            if pattern.match(asset.get("name", "")):
                match = asset
                tag = release.get("tag_name")
                break
        if match is not None:
            break

    if match is None:
        sample = [
            (r.get("tag_name"), [a.get("name") for a in r.get("assets", [])[:4]])
            for r in rels.json()[:3]
        ]
        raise RuntimeError(f"Could not find Linux x64 {backend} archive. Recent releases: {sample}")

    print(f"    [match] {tag} -> {match['name']}")
    archive_path = llama_dir / match["name"]
    if not archive_path.is_file():
        stream_download(match["browser_download_url"], archive_path)

    print(f"    [extract] {archive_path.name}")
    if archive_path.name.endswith(".zip"):
        import zipfile

        with zipfile.ZipFile(archive_path, "r") as zf:
            zf.extractall(llama_dir)
        # Ensure extracted executables retain +x bit.
        for candidate in llama_dir.rglob("llama-server"):
            candidate.chmod(candidate.stat().st_mode | 0o111)
    else:
        with tarfile.open(archive_path, "r:gz") as tf:
            tf.extractall(llama_dir, filter="data")
    marker.write_text(match["name"], encoding="utf-8")
else:
    print(f"    [cached] llama-server ({backend})")

if model_file.is_file() and model_file.stat().st_size > 0:
    print(f"    [cached] {model_file.name} ({model_file.stat().st_size / (1024 * 1024):.1f} MB)")
else:
    print("  -> Downloading tencent/Hy-MT3-1.8B-GGUF (Q4_K_M, Apache 2.0)")
    url = "https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/main/Hy-MT3-1.8B-Q4_K_M.gguf"
    stream_download(url, model_file)
PY

LLAMA_SERVER="$(find "${LLAMA_DIR}" -type f -name llama-server -perm -u+x | head -n 1)"
if [[ -z "${LLAMA_SERVER}" ]]; then
  echo "llama-server binary not found under ${LLAMA_DIR}" >&2
  exit 1
fi
LLAMA_LIB_DIR="$(dirname "${LLAMA_SERVER}")"

SERVER_PID=""
cleanup() {
  if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
    kill "${SERVER_PID}" 2>/dev/null || true
    wait "${SERVER_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

echo "==> [4/4] Starting llama-server (backend=${BACKEND}, threads=${THREADS}, ngl=${GPU_LAYERS}) & benchmarking"
T_START_NS="$(date +%s%N)"
LD_LIBRARY_PATH="${LLAMA_LIB_DIR}${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}" \
  "${LLAMA_SERVER}" \
  -m "${MODEL_FILE}" \
  --host 127.0.0.1 \
  --port "${PORT}" \
  -c 2048 \
  -t "${THREADS}" \
  -ngl "${GPU_LAYERS}" \
  --log-disable >/tmp/llama_server_hymt3.log 2>&1 &
SERVER_PID="$!"

.venv/bin/python - "${OCR_JSON}" "${OUT_JSON}" "${PORT}" "${SERVER_PID}" "${T_START_NS}" "${BACKEND}" <<'PY'
import json
import statistics
import sys
import time
from pathlib import Path
import httpx

ocr_json = Path(sys.argv[1])
out_json = Path(sys.argv[2])
port = int(sys.argv[3])
server_pid = int(sys.argv[4])
t_start_ns = int(sys.argv[5])
backend = sys.argv[6]

base = f"http://127.0.0.1:{port}"
client = httpx.Client(timeout=60.0)

# Wait for model load (/health -> 200).
deadline = time.monotonic() + 120.0
while time.monotonic() < deadline:
    try:
        r = client.get(f"{base}/health")
        if r.status_code == 200:
            break
    except httpx.HTTPError:
        pass
    time.sleep(0.1)
else:
    raise RuntimeError("llama-server did not become healthy in 120s; see /tmp/llama_server_hymt3.log")

cold_load_ms = round((time.time_ns() - t_start_ns) / 1e6, 1)

def translate_one(text: str) -> str:
    # Official Hy-MT3 single-turn prompt (no system prompt, full language name).
    prompt = (
        "Translate the following text into English. Note that you only need to output "
        f"the translated result, without additional explanation: {text}"
    )
    resp = client.post(
        f"{base}/v1/chat/completions",
        json={
            "model": "Hy-MT3-1.8B",
            "temperature": 0.0,
            "max_tokens": 160,
            "messages": [{"role": "user", "content": prompt}],
        },
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()

def read_peak_rss_mb(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        return None
    return None

data = json.loads(ocr_json.read_text(encoding="utf-8"))
# Single warmup line so KV/kernel caches are hot.
_ = translate_one("テスト")

results = []
for entry in data.get("results", []):
    name = entry["image"]
    texts = [b["text"].strip() for b in entry.get("blocks", []) if b.get("text", "").strip()]
    pairs = []
    t0 = time.perf_counter()
    for s in texts:
        pairs.append({"source": s, "translated": translate_one(s)})
    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    results.append({
        "image": name,
        "block_count": len(texts),
        "total_ms": total_ms,
        "per_block_ms": round(total_ms / len(texts), 1) if texts else 0.0,
        "pairs": pairs,
    })

peak_rss_mb = read_peak_rss_mb(server_pid)
summary = {
    "provider": f"llama.cpp:Hy-MT3-1.8B-Q4_K_M ({backend})",
    "cold_load_ms": cold_load_ms,
    "peak_rss_mb": peak_rss_mb,
    "results": results,
}
out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

non_empty = [r["total_ms"] for r in results if r["block_count"] > 0]
avg_screen = round(sum(non_empty) / len(non_empty), 1) if non_empty else 0.0
all_blocks = sum(r["block_count"] for r in results)
total_all = sum(non_empty)
avg_block = round(total_all / all_blocks, 1) if all_blocks else 0.0

print("")
print("==================== BENCHMARK SUMMARY ====================")
print(
    f"\n[{summary['provider']}] cold_load={cold_load_ms}ms peak_rss={peak_rss_mb}MB "
    f"avg_screen={avg_screen}ms avg_per_block={avg_block}ms"
)
for r in results:
    print(f"  - {r['image']} ({r['block_count']} blocks, total={r['total_ms']}ms, {r['per_block_ms']}ms/block)")
    for pair in r["pairs"][:3]:
        print(f"      JA: {pair['source']}")
        print(f"      EN: {pair['translated']}")
print(f"\nFull JSON saved to: {out_json}")
PY
