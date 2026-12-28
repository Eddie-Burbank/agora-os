#!/usr/bin/env bash
set -euo pipefail
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

if [[ "${EUID}" -ne 0 ]]; then
  echo "error: run with sudo: sudo bash $0" >&2
  exit 1
fi

AGORA_CONNECT="/usr/local/bin/agora-connect"
BASE_DIR="/opt/agora/searxng"
SRC_DIR="${BASE_DIR}/searxng-src"
VENV_DIR="${BASE_DIR}/venv"
ETC_DIR="/etc/searxng"
SETTINGS_FILE="${ETC_DIR}/settings.yml"

echo "[1/5] Installing Debian build dependencies via agora-ns..."
"${AGORA_CONNECT}" apt-get update
"${AGORA_CONNECT}" apt-get install -y --no-install-recommends \
  python3-dev python3-babel python3-venv git build-essential \
  libxslt-dev zlib1g-dev libffi-dev libssl-dev ca-certificates openssl

echo "[2/5] Creating agora-searxng system user..."
if ! id -u agora-searxng >/dev/null 2>&1; then
  useradd --system --no-create-home --home-dir "${BASE_DIR}" \
    --shell /usr/sbin/nologin --comment "Agora OS local SearXNG" agora-searxng
fi

install -d -o root -g root -m 0755 "${BASE_DIR}" "${ETC_DIR}"

echo "[3/5] Cloning SearXNG source via agora-ns..."
if [[ ! -d "${SRC_DIR}/.git" ]]; then
  "${AGORA_CONNECT}" git clone --depth 1 https://github.com/searxng/searxng.git "${SRC_DIR}"
else
  echo "[info] Existing checkout found at ${SRC_DIR}, skipping clone."
fi

echo "[4/5] Building venv and installing SearXNG + gunicorn..."
if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
  python3 -m venv "${VENV_DIR}"
fi
"${AGORA_CONNECT}" "${VENV_DIR}/bin/pip" install --no-cache-dir -U \
  pip setuptools wheel pyyaml msgspec typing-extensions pybind11 gunicorn
"${AGORA_CONNECT}" "${VENV_DIR}/bin/pip" install --no-cache-dir \
  --use-pep517 --no-build-isolation -e "${SRC_DIR}"

echo "[5/5] Writing minimal single-user /etc/searxng/settings.yml..."
SECRET_KEY="$(openssl rand -hex 32)"
if [[ ! -f "${SETTINGS_FILE}" ]]; then
  cat > "${SETTINGS_FILE}" <<EOF
use_default_settings: true

general:
  debug: false
  instance_name: "Agora Search"

search:
  formats:
    - html
    - json

server:
  secret_key: "${SECRET_KEY}"
  limiter: false
  image_proxy: false
  method: "GET"

outgoing:
  request_timeout: 6.0
  max_request_timeout: 10.0
EOF
  chown agora-searxng:root "${SETTINGS_FILE}"
  chmod 0600 "${SETTINGS_FILE}"
else
  echo "[info] Keeping existing ${SETTINGS_FILE} (ensure search.formats includes json and server.limiter is false)."
fi

# Ensure read-only ownership under /opt/agora/searxng
chown -R root:root "${BASE_DIR}"

echo "[done] SearXNG installed. Next: install sandbox/agora-searxng.service and start it."