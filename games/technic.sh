#!/usr/bin/env bash

# ==========================================
# Technic Launcher
# Supports Fedora (dnf/rpm) and apt-based
# distros (Debian, Ubuntu, Linux Mint Zena, etc.)
# Eclipse Temurin Java 8
#
# Must be run as a non-privileged user (not root).
# Uses sudo for privileged operations.
# Creates an XDG desktop entry on the fly.
# ==========================================

set -uo pipefail

# ------------------------------------------
# Must run as non-root so we can detect the user
# ------------------------------------------

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    echo "ERROR: This script must be run as a non-privileged user, not root." >&2
    exit 1
fi

# Detect the real non-privileged user
REAL_USER="${SUDO_USER:-$(id -un)}"
if [[ -z "$REAL_USER" || "$REAL_USER" == "root" ]]; then
    echo "ERROR: Could not detect a non-privileged user." >&2
    exit 1
fi

# Ensure HOME belongs to that user
if [[ -z "${HOME:-}" || "$HOME" == "/root" ]]; then
    HOME="$(getent passwd "$REAL_USER" | cut -d: -f6)"
    [[ -n "$HOME" && -d "$HOME" ]] || {
        echo "ERROR: Could not determine home directory for user $REAL_USER." >&2
        exit 1
    }
fi

JAR="$HOME/Downloads/TechnicLauncher.jar"
LOG_DIR="$HOME/.local/state/technic"
LOG_FILE="$LOG_DIR/technic.log"
DESKTOP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$DESKTOP_DIR/technic.desktop"

mkdir -p "$LOG_DIR" "$DESKTOP_DIR"
exec >> "$LOG_FILE" 2>&1

echo
echo "=========================================="
echo "Technic Launcher: $(date)"
echo "User: $REAL_USER  HOME: $HOME"
echo "=========================================="

notify_error() {
    echo "ERROR: $1"
    if command -v notify-send >/dev/null 2>&1; then
        notify-send -u critical "Technic Launcher" "$1"
    fi
}

fail() {
    notify_error "$1"
    exit 1
}

# Resolve absolute path of this script for the desktop entry
SCRIPT_ABS="$(readlink -f "$0" 2>/dev/null || realpath "$0" 2>/dev/null || echo "$0")"
if [[ ! "$SCRIPT_ABS" = /* ]]; then
    # Fallback if readlink/realpath failed
    SCRIPT_ABS="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
fi

# Create / refresh XDG desktop shortcut (absolute paths required)
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Technic Launcher
Comment=Launch Technic with Eclipse Temurin Java 8
Exec=$SCRIPT_ABS
Terminal=true
Categories=Game;
StartupNotify=true
EOF

chmod 644 "$DESKTOP_FILE"
echo "Desktop entry written: $DESKTOP_FILE"
echo "  Exec=$SCRIPT_ABS"

# Detect package manager / distro family
PKG_FAMILY=""
if command -v dnf >/dev/null 2>&1 && [[ -f /etc/fedora-release ]]; then
    PKG_FAMILY="dnf"
elif command -v apt-get >/dev/null 2>&1 || [[ -f /etc/debian_version ]]; then
    PKG_FAMILY="apt"
else
    fail "Unsupported distribution. Fedora or an apt-based distro (Debian/Ubuntu/Linux Mint) is required."
fi

echo "Detected package family: $PKG_FAMILY"

# Check launcher
[[ -f "$JAR" ]] || fail "TechnicLauncher.jar not found at $JAR"

# Check graphical environment
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    fail "No graphical display detected."
fi

# ------------------------------------------
# Check / install Temurin Java 8
# ------------------------------------------

JAVA_INSTALLED=false

if [[ "$PKG_FAMILY" == "dnf" ]]; then
    if rpm -q temurin-8-jdk >/dev/null 2>&1; then
        JAVA_INSTALLED=true
    fi
elif [[ "$PKG_FAMILY" == "apt" ]]; then
    if dpkg -s temurin-8-jdk >/dev/null 2>&1; then
        JAVA_INSTALLED=true
    fi
fi

if [[ "$JAVA_INSTALLED" == "false" ]]; then
    echo "Temurin Java 8 is missing. Installing..."

    if [[ "$PKG_FAMILY" == "dnf" ]]; then
        REPO_FILE="/etc/yum.repos.d/adoptium.repo"

        echo "Removing old Adoptium repository configuration..."
        if ! sudo rm -f "$REPO_FILE"; then
            fail "Could not remove old repository configuration."
        fi

        echo "Installing corrected Adoptium repository..."
        cat <<'EOF' | sudo tee "$REPO_FILE" >/dev/null
[Adoptium]
name=Eclipse Adoptium
baseurl=https://packages.adoptium.net/artifactory/rpm/fedora/$releasever/$basearch
enabled=1
gpgcheck=1
gpgkey=https://packages.adoptium.net/artifactory/api/gpg/key/public
EOF

        if [[ ! -f "$REPO_FILE" ]]; then
            fail "Could not create Adoptium repository."
        fi

        echo "Refreshing package metadata..."
        if ! sudo dnf makecache --refresh; then
            fail "Repository metadata refresh failed."
        fi

        echo "Installing Temurin Java 8..."
        if ! sudo dnf install -y temurin-8-jdk; then
            fail "Temurin Java 8 installation failed."
        fi

    elif [[ "$PKG_FAMILY" == "apt" ]]; then
        # Ensure prerequisites
        echo "Ensuring apt prerequisites (wget, apt-transport-https, gpg)..."
        if ! sudo apt-get install -y wget apt-transport-https gpg; then
            fail "Failed to install apt prerequisites."
        fi

        # Install GPG key
        echo "Installing Adoptium GPG key..."
        if ! wget -qO - https://packages.adoptium.net/artifactory/api/gpg/key/public \
            | gpg --dearmor \
            | sudo tee /etc/apt/trusted.gpg.d/adoptium.gpg >/dev/null; then
            fail "Failed to install Adoptium GPG key."
        fi

        # Determine codename (prefer Ubuntu codename for Linux Mint)
        CODENAME=""
        if [[ -f /etc/os-release ]]; then
            # shellcheck disable=SC1091
            source /etc/os-release
            if [[ -n "${UBUNTU_CODENAME:-}" ]]; then
                CODENAME="$UBUNTU_CODENAME"
            elif [[ -n "${VERSION_CODENAME:-}" ]]; then
                CODENAME="$VERSION_CODENAME"
            fi
        fi

        [[ -n "$CODENAME" ]] || fail "Could not determine distribution codename for Adoptium repository."

        echo "Configuring Adoptium apt repository for codename: $CODENAME"

        LIST_FILE="/etc/apt/sources.list.d/adoptium.list"
        if ! echo "deb https://packages.adoptium.net/artifactory/deb $CODENAME main" \
            | sudo tee "$LIST_FILE" >/dev/null; then
            fail "Could not create Adoptium apt repository list."
        fi

        echo "Updating package lists..."
        if ! sudo apt-get update; then
            fail "apt-get update failed."
        fi

        echo "Installing Temurin Java 8..."
        if ! sudo apt-get install -y temurin-8-jdk; then
            fail "Temurin Java 8 installation failed."
        fi
    fi
else
    echo "Temurin Java 8 is already installed."
fi

# ------------------------------------------
# Locate Java 8
# ------------------------------------------

JAVA=""

while IFS= read -r candidate; do
    [[ -x "$candidate" ]] || continue

    VERSION=$("$candidate" -version 2>&1 | head -1)

    if [[ "$VERSION" == *'"1.8.'* ]]; then
        JAVA="$candidate"
        break
    fi
done < <(
    find -L /usr/lib/jvm -type f \
        -name java -executable 2>/dev/null
)

[[ -n "$JAVA" ]] || fail "Java 8 executable not found."

# ------------------------------------------
# Verify Java
# ------------------------------------------

echo "Selected Java: $JAVA"
"$JAVA" -version

ARCH=$("$JAVA" -XshowSettings:properties -version 2>&1 |
    awk -F'= ' '/sun.arch.data.model/ {print $2; exit}')

[[ "$ARCH" == "64" ]] ||
    fail "Java 8 must be 64-bit."

# ------------------------------------------
# Launch Technic
# ------------------------------------------

echo "Launching Technic with Java 8..."

if "$JAVA" \
    -Djava.awt.headless=false \
    -jar "$JAR"; then
    STATUS=0
else
    STATUS=$?
fi

echo "Technic exited with status: $STATUS"

if [[ "$STATUS" -ne 0 ]]; then
    notify_error "Technic exited with code $STATUS. See $LOG_FILE"
fi

exit "$STATUS"
