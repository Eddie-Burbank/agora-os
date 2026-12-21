#!/bin/bash
set -euo pipefail

SCHEMA_DIR="/usr/share/glib-2.0/schemas"
OVERRIDE_FILE="${SCHEMA_DIR}/99-agora-panel.gschema.override"

# 1. Strip network@cinnamon.org from Cinnamon's default panel applets (ISO & new users)
python3 - "$OVERRIDE_FILE" <<'PYEOF'
import ast
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

out_path = Path(sys.argv[1])
applets = None

try:
    from gi.repository import Gio
    src = Gio.SettingsSchemaSource.get_default()
    schema = src.lookup("org.cinnamon", True) if src else None
    if schema and schema.has_key("enabled-applets"):
        applets = list(schema.get_key("enabled-applets").get_default_value().unpack())
except Exception:
    applets = None

if applets is None:
    xml_path = Path("/usr/share/glib-2.0/schemas/org.cinnamon.gschema.xml")
    if xml_path.is_file():
        tree = ET.parse(xml_path)
        for key in tree.findall(".//schema[@id='org.cinnamon']/key[@name='enabled-applets']"):
            default_el = key.find("default")
            if default_el is not None and default_el.text:
                applets = list(ast.literal_eval(default_el.text.strip()))
                break

if not applets:
    print("[WARN] org.cinnamon enabled-applets schema not found; skipping override.", file=sys.stderr)
    sys.exit(0)

filtered = [a for a in applets if "network@cinnamon.org" not in a]
gvariant = "[" + ", ".join("'" + a.replace("'", "\\'") + "'" for a in filtered) + "]"
out_path.write_text(f"[org.cinnamon]\nenabled-applets={gvariant}\n", encoding="utf-8")
print(f"[OK] Wrote {out_path} ({len(applets) - len(filtered)} network applet entry removed).")
PYEOF

if [ -d "$SCHEMA_DIR" ]; then
    glib-compile-schemas "$SCHEMA_DIR"
    echo "[OK] Recompiled GLib schemas."
fi

# 2. Suppress nm-applet autostart for all new/live users (survives package upgrades)
install -d -m 0755 /etc/skel/.config/autostart
cat > /etc/skel/.config/autostart/nm-applet.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Network
Hidden=true
DESKTOP
chmod 0644 /etc/skel/.config/autostart/nm-applet.desktop
echo "[OK] Masked nm-applet autostart in /etc/skel/.config/autostart/."

# 3. If run on an active VM via sudo, apply immediately to the live user's panel
TARGET_USER="${SUDO_USER:-}"
if [ -n "$TARGET_USER" ] && [ "$TARGET_USER" != "root" ]; then
    TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
    TARGET_UID="$(id -u "$TARGET_USER")"
    if [ -n "$TARGET_HOME" ] && [ -d "$TARGET_HOME" ]; then
        install -d -m 0755 -o "$TARGET_USER" -g "$TARGET_USER" "$TARGET_HOME/.config/autostart"
        install -m 0644 -o "$TARGET_USER" -g "$TARGET_USER" \
            /etc/skel/.config/autostart/nm-applet.desktop \
            "$TARGET_HOME/.config/autostart/nm-applet.desktop"
    fi

    BUS_SOCK="/run/user/${TARGET_UID}/bus"
    if [ -S "$BUS_SOCK" ] && command -v gsettings >/dev/null 2>&1; then
        CURRENT="$(sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="unix:path=${BUS_SOCK}" \
            gsettings get org.cinnamon enabled-applets 2>/dev/null || true)"
        if echo "$CURRENT" | grep -q "network@cinnamon.org"; then
            NEW_LIST="$(python3 - "$CURRENT" <<'PYEOF'
import ast
import sys
raw = sys.argv[1].strip()
if raw.startswith("@as "):
    raw = raw[4:].strip()
items = [a for a in ast.literal_eval(raw) if "network@cinnamon.org" not in a]
print("[" + ", ".join("'" + a.replace("'", "\\'") + "'" for a in items) + "]")
PYEOF
)"
            sudo -u "$TARGET_USER" DBUS_SESSION_BUS_ADDRESS="unix:path=${BUS_SOCK}" \
                gsettings set org.cinnamon enabled-applets "$NEW_LIST"
            echo "[OK] Removed network@cinnamon.org from live panel for ${TARGET_USER}."
        else
            echo "[OK] network@cinnamon.org already absent from ${TARGET_USER}'s panel."
        fi
    fi

    pkill -u "$TARGET_USER" -x nm-applet 2>/dev/null || true
fi
