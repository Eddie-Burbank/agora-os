#!/usr/bin/env bash
set -euo pipefail

# Run as the regular `agora` user (uses `agora-connect` only for network steps,
# and `sudo` only for system installs/users).
BUILD_ROOT="${HOME}/.cache/agora-llm-build"
PREFIX="/opt/agora/llm"
STATE_DIR="/var/lib/agora/llm"
JOBS="$(nproc)"

echo "[1/5] Installing build dependencies via agora-ns..."
sudo agora-connect apt-get update
sudo agora-connect apt-get install -y --no-install-recommends \
  build-essential cmake git pkg-config ca-certificates curl \
  python3-venv python3-pip pipewire-audio wireplumber alsa-utils libgomp1

echo "[2/5] Creating agora-llm user and directories..."
if ! id -u agora-llm >/dev/null 2>&1; then
  sudo useradd --system --no-create-home --shell /usr/sbin/nologin --gid agora agora-llm
fi
sudo install -d -o root -g root -m 0755 "${PREFIX}" "${PREFIX}/bin"
sudo install -d -o root -g agora -m 2770 "${STATE_DIR}" "${STATE_DIR}/models" "${STATE_DIR}/whisper" "${STATE_DIR}/voices"

mkdir -p "${BUILD_ROOT}"

echo "[3/5] Building CPU-only llama-server (-DGGML_CUDA=OFF -DGGML_NATIVE=OFF)..."
if [[ ! -d "${BUILD_ROOT}/llama.cpp/.git" ]]; then
  agora-connect git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "${BUILD_ROOT}/llama.cpp"
fi
sudo chown -R "$(id -u):$(id -g)" "${BUILD_ROOT}/llama.cpp"
cmake -S "${BUILD_ROOT}/llama.cpp" -B "${BUILD_ROOT}/llama.cpp/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_CUDA=OFF \
  -DGGML_NATIVE=OFF \
  -DBUILD_SHARED_LIBS=OFF \
  -DLLAMA_BUILD_TESTS=OFF \
  -DLLAMA_BUILD_EXAMPLES=OFF \
  -DLLAMA_BUILD_SERVER=ON
cmake --build "${BUILD_ROOT}/llama.cpp/build" --target llama-server -j "${JOBS}"
sudo install -o root -g root -m 0755 \
  "${BUILD_ROOT}/llama.cpp/build/bin/llama-server" "${PREFIX}/bin/llama-server"

echo "[4/5] Building CPU-only whisper-cli..."
if [[ ! -d "${BUILD_ROOT}/whisper.cpp/.git" ]]; then
  agora-connect git clone --depth 1 https://github.com/ggml-org/whisper.cpp.git "${BUILD_ROOT}/whisper.cpp"
fi
sudo chown -R "$(id -u):$(id -g)" "${BUILD_ROOT}/whisper.cpp"
cmake -S "${BUILD_ROOT}/whisper.cpp" -B "${BUILD_ROOT}/whisper.cpp/build" \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_CUDA=OFF \
  -DGGML_NATIVE=OFF \
  -DBUILD_SHARED_LIBS=OFF \
  -DWHISPER_BUILD_TESTS=OFF \
  -DWHISPER_BUILD_EXAMPLES=ON
cmake --build "${BUILD_ROOT}/whisper.cpp/build" --target whisper-cli -j "${JOBS}"
sudo install -o root -g root -m 0755 \
  "${BUILD_ROOT}/whisper.cpp/build/bin/whisper-cli" "${PREFIX}/bin/whisper-cli"

echo "[5/5] Installing piper-tts (OHF-Voice/piper1-gpl) into ${PREFIX}/piper-venv..."
sudo python3 -m venv "${PREFIX}/piper-venv"
sudo agora-connect "${PREFIX}/piper-venv/bin/pip" install --no-cache-dir --upgrade pip piper-tts

echo "Done. Installed binaries:"
ls -lh "${PREFIX}/bin/"