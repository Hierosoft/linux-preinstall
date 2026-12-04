#!/usr/bin/env bash

# ==========================================
# java-17.sh
# Ensures OpenJDK 17 is installed on
# rpm-based (dnf/yum) or deb-based (apt)
# distributions, then runs all remaining
# arguments under that specific Java
# executable.
#
# Designed for use from a desktop launcher
# (non-root). When elevation is required it
# shows a desktop notification and prefers a
# GUI elevation tool (pkexec, gksudo, etc.).
#
# If Minecraft.jar or TechnicLauncher.jar
# exist in ~/Downloads, it also creates
# matching XDG desktop shortcuts named
# "Minecraft (Java 17)" or
# "Technic Launcher (Java 17)".
#
# Examples:
#   java-17.sh -version
#   java-17.sh -jar MyApp.jar
#   java-17.sh -cp . MyClass
# ==========================================

set -uo pipefail

# ------------------------------------------
# Desktop notification helper
# ------------------------------------------

notify() {
    local urgency="${1:-normal}"
    local title="${2:-java-17}"
    local message="${3:-}"
    if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]] && command -v notify-send >/dev/null 2>&1; then
        notify-send -u "$urgency" "$title" "$message" >/dev/null 2>&1 || true
    fi
    echo "$title: $message" >&2
}

fail() {
    notify critical "java-17 ERROR" "$*"
    exit 1
}

# ------------------------------------------
# Detect package manager / distro family
# ------------------------------------------

PKG_FAMILY=""
if command -v dnf >/dev/null 2>&1; then
    PKG_FAMILY="dnf"
elif command -v yum >/dev/null 2>&1; then
    PKG_FAMILY="yum"
elif command -v apt-get >/dev/null 2>&1 || [[ -f /etc/debian_version ]]; then
    PKG_FAMILY="apt"
else
    fail "Unsupported distribution. Requires an rpm-based (dnf/yum) or deb-based (apt) package manager."
fi

echo "Detected package family: $PKG_FAMILY" >&2

# ------------------------------------------
# Elevation helper (GUI preferred for desktop launchers)
# ------------------------------------------

# Returns the elevation command prefix in ELEVATE (empty if already root)
ELEVATE=()
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    GRAPHICAL=false
    if [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]]; then
        GRAPHICAL=true
    fi

    # Prefer GUI-style elevation tools when a graphical session is present
    if [[ "$GRAPHICAL" == "true" ]]; then
        if command -v pkexec >/dev/null 2>&1; then
            ELEVATE=(pkexec)
        elif command -v gksudo >/dev/null 2>&1; then
            ELEVATE=(gksudo --)
        elif command -v gksu >/dev/null 2>&1; then
            ELEVATE=(gksu --)
        elif command -v kdesudo >/dev/null 2>&1; then
            ELEVATE=(kdesudo --)
        elif command -v kdesu >/dev/null 2>&1; then
            ELEVATE=(kdesu --)
        elif command -v lxqt-sudo >/dev/null 2>&1; then
            ELEVATE=(lxqt-sudo)
        elif command -v sudo >/dev/null 2>&1; then
            ELEVATE=(sudo)
        else
            fail "Not running as root and no elevation tool (pkexec, gksudo, sudo, ...) is available."
        fi
    else
        # Non-graphical: fall back to sudo
        if command -v sudo >/dev/null 2>&1; then
            ELEVATE=(sudo)
        else
            fail "Not running as root and sudo is not available."
        fi
    fi
fi

# Run a command with elevation if needed. First arg is a short description for the notification.
run_elevated() {
    local desc="$1"
    shift
    if [[ ${#ELEVATE[@]} -gt 0 ]]; then
        notify normal "java-17" "Elevation required to $desc. Please approve the privilege prompt."
        if ! "${ELEVATE[@]}" "$@"; then
            fail "Failed to $desc (elevation or command failed)."
        fi
    else
        if ! "$@"; then
            fail "Failed to $desc."
        fi
    fi
}

# ------------------------------------------
# Check whether OpenJDK 17 is already installed
# ------------------------------------------

INSTALLED=false
if [[ "$PKG_FAMILY" == "dnf" || "$PKG_FAMILY" == "yum" ]]; then
    if rpm -q java-17-openjdk >/dev/null 2>&1; then
        INSTALLED=true
    fi
elif [[ "$PKG_FAMILY" == "apt" ]]; then
    if dpkg -s openjdk-17-jdk >/dev/null 2>&1 || dpkg -s openjdk-17-jre >/dev/null 2>&1; then
        INSTALLED=true
    fi
fi

if [[ "$INSTALLED" == "false" ]]; then
    echo "OpenJDK 17 is missing. Installing..." >&2

    if [[ "$PKG_FAMILY" == "dnf" ]]; then
        run_elevated "install java-17-openjdk" dnf install -y java-17-openjdk
    elif [[ "$PKG_FAMILY" == "yum" ]]; then
        run_elevated "install java-17-openjdk" yum install -y java-17-openjdk
    elif [[ "$PKG_FAMILY" == "apt" ]]; then
        echo "Updating package lists..." >&2
        run_elevated "update package lists" apt-get update
        run_elevated "install openjdk-17-jdk" apt-get install -y openjdk-17-jdk
    fi
else
    echo "OpenJDK 17 is already installed." >&2
fi

# ------------------------------------------
# Locate the OpenJDK 17 java executable
# ------------------------------------------

JAVA=""

if [[ "$PKG_FAMILY" == "dnf" || "$PKG_FAMILY" == "yum" ]]; then
    JAVA=$(rpm -ql java-17-openjdk 2>/dev/null | grep -E '/bin/java$' | head -n 1 || true)
elif [[ "$PKG_FAMILY" == "apt" ]]; then
    # Prefer the JDK package file list; fall back to JRE
    JAVA=$(dpkg -L openjdk-17-jdk 2>/dev/null | grep -E '/bin/java$' | head -n 1 || true)
    if [[ -z "$JAVA" ]]; then
        JAVA=$(dpkg -L openjdk-17-jre 2>/dev/null | grep -E '/bin/java$' | head -n 1 || true)
    fi
fi

# Fallback: search /usr/lib/jvm for a Java that reports version 17
if [[ -z "$JAVA" || ! -x "$JAVA" ]]; then
    while IFS= read -r candidate; do
        [[ -x "$candidate" ]] || continue
        VERSION=$("$candidate" -version 2>&1 | head -n 1 || true)
        if [[ "$VERSION" == *'"17.'* || "$VERSION" == *'version "17'* ]]; then
            JAVA="$candidate"
            break
        fi
    done < <(find -L /usr/lib/jvm -type f -name java -executable 2>/dev/null || true)
fi

[[ -n "$JAVA" && -x "$JAVA" ]] || fail "Could not locate the OpenJDK 17 java executable."

echo "Using Java: $JAVA" >&2
"$JAVA" -version >&2

# ------------------------------------------
# Create desktop shortcuts for known jars in ~/Downloads
# ------------------------------------------

# Resolve absolute path of this script for Exec lines
SCRIPT_ABS="$(readlink -f "$0" 2>/dev/null || realpath "$0" 2>/dev/null || echo "$0")"
if [[ ! "$SCRIPT_ABS" = /* ]]; then
    SCRIPT_ABS="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
fi

# Determine the real non-privileged user's home (for desktop files)
REAL_HOME="${HOME:-}"
if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    if [[ -n "${SUDO_USER:-}" && "$SUDO_USER" != "root" ]]; then
        REAL_HOME="$(getent passwd "$SUDO_USER" | cut -d: -f6 || true)"
    fi
fi
if [[ -z "$REAL_HOME" || "$REAL_HOME" == "/root" ]]; then
    REAL_USER="${SUDO_USER:-$(id -un)}"
    if [[ "$REAL_USER" != "root" ]]; then
        REAL_HOME="$(getent passwd "$REAL_USER" | cut -d: -f6 || true)"
    fi
fi
[[ -n "$REAL_HOME" && -d "$REAL_HOME" ]] || REAL_HOME="${HOME:-$PWD}"

DOWNLOADS="$REAL_HOME/Downloads"
APPS_DIR="$REAL_HOME/.local/share/applications"
mkdir -p "$APPS_DIR" 2>/dev/null || true

create_desktop() {
    local jar_path="$1"
    local name="$2"
    local desktop_file="$3"
    local icon="${4:-}"

    [[ -f "$jar_path" ]] || return 0

    local icon_line=""
    if [[ -n "$icon" && -f "$icon" ]]; then
        icon_line="Icon=$icon"
    fi

    cat > "$desktop_file" <<EOF
[Desktop Entry]
Type=Application
Name=$name
Comment=Launch with OpenJDK 17
Exec="$SCRIPT_ABS" -jar "$jar_path"
$icon_line
Terminal=false
StartupNotify=true
Categories=Game;
EOF
    chmod 644 "$desktop_file" 2>/dev/null || true
    echo "Desktop shortcut written: $desktop_file ($name)" >&2
}

# Technic Launcher — use official-style flags via a dedicated wrapper
TECHNIC_JAR="$DOWNLOADS/TechnicLauncher.jar"
if [[ -f "$TECHNIC_JAR" ]]; then
    TECHNIC_DIR="$REAL_HOME/.technic"
    mkdir -p "$TECHNIC_DIR"
    TECHNIC_WRAPPER="$TECHNIC_DIR/technic-launcher-java17"
    cat > "$TECHNIC_WRAPPER" <<EOF
#!/bin/sh
exec "$JAVA" -Djava.net.preferIPv4Stack=true -Dawt.useSystemAAFontSettings=lcd -Dswing.aatext=true -jar '$TECHNIC_JAR' "\$@"
EOF
    chmod +x "$TECHNIC_WRAPPER"
    echo "Technic Java 17 wrapper written: $TECHNIC_WRAPPER" >&2

    TECHNIC_DESKTOP="$APPS_DIR/technic-java17.desktop"
    TECHNIC_ICON="$REAL_HOME/.local/share/icons/net.technicpack.launcher.png"
    icon_line=""
    if [[ -f "$TECHNIC_ICON" ]]; then
        icon_line="Icon=$TECHNIC_ICON"
    fi
    cat > "$TECHNIC_DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Technic Launcher (Java 17)
Comment=Install and play Minecraft modpacks with OpenJDK 17
Exec=$TECHNIC_WRAPPER
$icon_line
Terminal=false
StartupNotify=true
Categories=Game;
StartupWMClass=com-hierosoft-technicpack-launcher-LauncherMain
EOF
    chmod 644 "$TECHNIC_DESKTOP" 2>/dev/null || true
    echo "Desktop shortcut written: $TECHNIC_DESKTOP (Technic Launcher (Java 17))" >&2
fi

# Minecraft
create_desktop \
    "$DOWNLOADS/Minecraft.jar" \
    "Minecraft (Java 17)" \
    "$APPS_DIR/minecraft-java17.desktop"

# ------------------------------------------
# Run the provided arguments under that Java
# ------------------------------------------

if [[ $# -eq 0 ]]; then
    echo "No arguments provided. OpenJDK 17 is ready." >&2
    exit 0
fi

exec "$JAVA" "$@"
