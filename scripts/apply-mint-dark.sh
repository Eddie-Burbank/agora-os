#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Run with sudo."
    exit 1
fi

DESKTOP_USER="${SUDO_USER:-$(id -nu 1000)}"
DESKTOP_HOME="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"
DESKTOP_UID="$(id -u "$DESKTOP_USER")"

# Auto-detect best installed Mint-Y GTK theme and icon theme
GTK_THEME="Adwaita-dark"
if [[ -d /usr/share/themes/Mint-Y-Dark ]]; then
    GTK_THEME="Mint-Y-Dark"
fi

ICON_THEME="Adwaita"
for cand in Mint-Y-Dark Mint-Y-Green Mint-Y Papirus-Dark; do
    if [[ -d "/usr/share/icons/$cand" ]]; then
        ICON_THEME="$cand"
        break
    fi
done

CURSOR_THEME="Adwaita"
for cand in Bibata-Modern-Classic DMZ-Black Adwaita; do
    if [[ -d "/usr/share/icons/$cand" ]]; then
        CURSOR_THEME="$cand"
        break
    fi
done

echo "[INFO] Applying GTK_THEME='$GTK_THEME' ICON_THEME='$ICON_THEME' CURSOR='$CURSOR_THEME' (user=$DESKTOP_USER)"

# 1. System-wide dconf profile & unlocked defaults
mkdir -p /etc/dconf/profile /etc/dconf/db/local.d
if [[ ! -f /etc/dconf/profile/user ]] || ! grep -q '^system-db:local$' /etc/dconf/profile/user; then
    cat > /etc/dconf/profile/user <<'DCONF_PROF'
user-db:user
system-db:local
DCONF_PROF
fi

cat > /etc/dconf/db/local.d/01-agora-mint-dark <<DCONF_DB
[org/cinnamon/theme]
name='${GTK_THEME}'

[org/cinnamon/desktop/interface]
gtk-theme='${GTK_THEME}'
icon-theme='${ICON_THEME}'
cursor-theme='${CURSOR_THEME}'
color-scheme='prefer-dark'

[org/cinnamon/desktop/wm/preferences]
theme='${GTK_THEME}'

[org/cinnamon/desktop/background]
picture-options='none'
primary-color='#000000'
secondary-color='#000000'
color-shading-type='solid'

[org/gnome/desktop/interface]
gtk-theme='${GTK_THEME}'
icon-theme='${ICON_THEME}'
cursor-theme='${CURSOR_THEME}'
color-scheme='prefer-dark'

[org/gnome/desktop/wm/preferences]
theme='${GTK_THEME}'
DCONF_DB

dconf update

# Helper to write GTK/Qt files to both /etc/skel and current user
write_user_and_skel() {
    local rel="$1"
    local content="$2"
    for base in /etc/skel "$DESKTOP_HOME"; do
        local dest="${base}/${rel}"
        mkdir -p "$(dirname "$dest")"
        printf '%s' "$content" > "$dest"
        if [[ "$base" == "$DESKTOP_HOME" ]]; then
            chown "$DESKTOP_USER:$DESKTOP_USER" "$(dirname "$dest")" "$dest"
        fi
    done
}

# 2. GTK 3 (system + /etc/skel + current user)
GTK3_INI="[Settings]
gtk-theme-name=${GTK_THEME}
gtk-icon-theme-name=${ICON_THEME}
gtk-cursor-theme-name=${CURSOR_THEME}
gtk-application-prefer-dark-theme=1
"
mkdir -p /etc/gtk-3.0
printf '%s' "$GTK3_INI" > /etc/gtk-3.0/settings.ini
write_user_and_skel ".config/gtk-3.0/settings.ini" "$GTK3_INI"

# 3. GTK 4 / libadwaita settings + Mint-Y-Dark stylesheet links (if shipped)
GTK4_INI="[Settings]
gtk-theme-name=${GTK_THEME}
gtk-icon-theme-name=${ICON_THEME}
gtk-cursor-theme-name=${CURSOR_THEME}
gtk-application-prefer-dark-theme=1
"
write_user_and_skel ".config/gtk-4.0/settings.ini" "$GTK4_INI"

if [[ -d "/usr/share/themes/${GTK_THEME}/gtk-4.0" ]]; then
    for base in /etc/skel "$DESKTOP_HOME"; do
        mkdir -p "${base}/.config/gtk-4.0"
        for item in gtk.css gtk-dark.css assets; do
            if [[ -e "/usr/share/themes/${GTK_THEME}/gtk-4.0/${item}" ]]; then
                ln -sfn "/usr/share/themes/${GTK_THEME}/gtk-4.0/${item}" "${base}/.config/gtk-4.0/${item}"
            fi
        done
        if [[ "$base" == "$DESKTOP_HOME" ]]; then
            chown -hR "$DESKTOP_USER:$DESKTOP_USER" "${base}/.config/gtk-4.0"
        fi
    done
fi

# 4. GTK 2 legacy apps
GTK2_RC="gtk-theme-name=\"${GTK_THEME}\"
gtk-icon-theme-name=\"${ICON_THEME}\"
gtk-cursor-theme-name=\"${CURSOR_THEME}\"
gtk-application-prefer-dark-theme=1
"
write_user_and_skel ".gtkrc-2.0" "$GTK2_RC"

# 5. Session environment (GTK + Qt platform theme detection)
mkdir -p /etc/environment.d
QT_PLUGIN=""
if find /usr/lib -name 'libqt6ct.so' -o -name 'libqt5ct.so' 2>/dev/null | grep -q .; then
    QT_PLUGIN="qt5ct"
    if find /usr/lib -name 'libqt6ct.so' 2>/dev/null | grep -q .; then
        QT_CONF="[Appearance]
icon_theme=${ICON_THEME}
standard_dialogs=gtk3
style=Fusion
"
        write_user_and_skel ".config/qt6ct/qt6ct.conf" "$QT_CONF"
        write_user_and_skel ".config/qt5ct/qt5ct.conf" "$QT_CONF"
    fi
elif find /usr/lib -name 'libqgtk3.so' 2>/dev/null | grep -q .; then
    QT_PLUGIN="gtk3"
fi

{
    echo "GTK_THEME=${GTK_THEME}"
    if [[ -n "$QT_PLUGIN" ]]; then
        echo "QT_QPA_PLATFORMTHEME=${QT_PLUGIN}"
    fi
} > /etc/environment.d/90-agora-theme.conf

# 6. LightDM login greeter (optional dark match)
if [[ -f /etc/lightdm/lightdm-gtk-greeter.conf ]]; then
    mkdir -p /etc/lightdm/lightdm-gtk-greeter.conf.d
    cat > /etc/lightdm/lightdm-gtk-greeter.conf.d/99-agora-dark.conf <<GREETER
[greeter]
theme-name = ${GTK_THEME}
icon-theme-name = ${ICON_THEME}
cursor-theme-name = ${CURSOR_THEME}
background = #000000
GREETER
elif [[ -d /etc/lightdm ]]; then
    if dpkg -s slick-greeter >/dev/null 2>&1; then
        cat > /etc/lightdm/slick-greeter.conf <<SLICK
[Greeter]
draw-user-backgrounds=false
background=#000000
theme-name=${GTK_THEME}
icon-theme-name=${ICON_THEME}
SLICK
    fi
fi

# 7. Apply live to current desktop session (if DBus is available)
DBUS_ADDR="unix:path=/run/user/${DESKTOP_UID}/bus"
if [[ -S "/run/user/${DESKTOP_UID}/bus" ]]; then
    run_gs() {
        sudo -u "$DESKTOP_USER" DBUS_SESSION_BUS_ADDRESS="$DBUS_ADDR" gsettings "$@" 2>/dev/null || true
    }
    run_gs set org.cinnamon.theme name "$GTK_THEME"
    run_gs set org.cinnamon.desktop.interface gtk-theme "$GTK_THEME"
    run_gs set org.cinnamon.desktop.interface icon-theme "$ICON_THEME"
    run_gs set org.cinnamon.desktop.interface cursor-theme "$CURSOR_THEME"
    run_gs set org.cinnamon.desktop.interface color-scheme 'prefer-dark'
    run_gs set org.cinnamon.desktop.wm.preferences theme "$GTK_THEME"
    run_gs set org.cinnamon.desktop.background picture-options 'none'
    run_gs set org.cinnamon.desktop.background primary-color '#000000'
    run_gs set org.cinnamon.desktop.background secondary-color '#000000'
    run_gs set org.cinnamon.desktop.background color-shading-type 'solid'
    run_gs set org.gnome.desktop.interface gtk-theme "$GTK_THEME"
    run_gs set org.gnome.desktop.interface icon-theme "$ICON_THEME"
    run_gs set org.gnome.desktop.interface cursor-theme "$CURSOR_THEME"
    run_gs set org.gnome.desktop.interface color-scheme 'prefer-dark'
fi

echo "[DONE] System-wide Mint-Y-Dark theme applied. Log out/in once for all apps to pick up environment.d."
