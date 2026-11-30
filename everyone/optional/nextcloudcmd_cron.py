#!/usr/bin/env python3
"""
nextcloudcmd_cron.py — Generate and install a user cron job for nextcloudcmd.

Creates ~/.local/bin/nextcloudcmd-cron for the target user.
When run as root, --unpriv-user is required and all paths/settings
are written for that user.
The generated cron job never runs as root.
Stores non-sensitive settings in ~/.config/hierosoft/settings.json.
Password is stored reversibly (not plaintext) using a builtin-derived key.
"""


import argparse
import base64
import hashlib
import json
import os
import sys
from collections import OrderedDict
from pathlib import Path

print("This script is not tested. Downgrade to Nextcloud Desktop AppImage 3.12.5 to avoid OOM issue https://github.com/nextcloud/desktop/issues/11051", file=sys.stderr)
sys.exit(1)

try:
    from cryptography.fernet import Fernet

    HAS_FERNET = True
except ImportError:
    HAS_FERNET = False


SETTINGS_PATH = Path.home() / ".config" / "hierosoft" / "settings.json"
LOG_DIR = Path.home() / ".var" / "log"
INSTALL_LOG = LOG_DIR / "nextcloudcmd-cron-install.log"
CRON_SCRIPT_DIR = Path.home() / ".local" / "bin"


def get_target_user_and_home(unpriv: str | None) -> tuple[str, Path]:
    """Return (username, home) for the user we are installing for.
    Root must supply unpriv; non-root must not supply it.
    """
    euid = os.geteuid()
    if euid == 0:
        if not unpriv:
            raise SystemExit("ERROR: running as root requires --unpriv-user")
        # Resolve home of the given user
        import pwd

        try:
            pw = pwd.getpwnam(unpriv)
        except KeyError:
            raise SystemExit(f"ERROR: user {unpriv!r} does not exist")
        return unpriv, Path(pw.pw_dir)
    else:
        if unpriv:
            raise SystemExit(
                "ERROR: --unpriv-user is only valid when running as root"
            )
        return os.environ.get("USER", "unknown"), Path.home()


def log(msg: str, also_print: bool = True) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(INSTALL_LOG, "a", encoding="utf-8") as f:
        f.write(msg + "\n")
    if also_print:
        print(msg)


def load_settings() -> dict:
    if not SETTINGS_PATH.is_file():
        return OrderedDict()
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f, object_pairs_hook=OrderedDict)
        return data if isinstance(data, dict) else OrderedDict()
    except Exception as e:
        log(f"Warning: could not load settings.json: {e}")
        return OrderedDict()


def save_settings(data: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    # Preserve order
    ordered = OrderedDict(data)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(ordered, f, indent=2)
        f.write("\n")


def derive_key(app_key: str, salt: str) -> bytes:
    """Derive a 32-byte key using PBKDF2 (builtin)."""
    return hashlib.pbkdf2_hmac(
        "sha256", app_key.encode(), salt.encode(), 100_000, dklen=32
    )


def encrypt_password(password: str, app_key: str) -> str:
    """Reversible storage using Fernet if available, else base64 of
    XOR with derived key."""
    salt = hashlib.sha256(app_key.encode()).hexdigest()[:16]
    key = derive_key(app_key, salt)
    if HAS_FERNET:
        fernet_key = base64.urlsafe_b64encode(key)
        f = Fernet(fernet_key)
        token = f.encrypt(password.encode())
        return "fernet:" + token.decode()
    else:
        # Simple XOR fallback (not as strong, but builtin-only)
        pw_bytes = password.encode()
        xored = bytes(b ^ key[i % len(key)] for i, b in enumerate(pw_bytes))
        return "xor:" + base64.b64encode(xored).decode()


def decrypt_password(stored: str, app_key: str) -> str:
    if stored.startswith("fernet:") and HAS_FERNET:
        salt = hashlib.sha256(app_key.encode()).hexdigest()[:16]
        key = derive_key(app_key, salt)
        fernet_key = base64.urlsafe_b64encode(key)
        f = Fernet(fernet_key)
        return f.decrypt(stored[7:].encode()).decode()
    elif stored.startswith("xor:"):
        salt = hashlib.sha256(app_key.encode()).hexdigest()[:16]
        key = derive_key(app_key, salt)
        xored = base64.b64decode(stored[4:])
        plain = bytes(b ^ key[i % len(key)] for i, b in enumerate(xored))
        return plain.decode()
    raise ValueError("Unsupported password storage format")


def get_or_create_app_key(settings: dict, cloud_user: str) -> str:
    key_name = "HIEROSOFT_APP_KEY"
    if key_name in settings and settings[key_name]:
        return settings[key_name]
    # Worst-case fallback salt component
    fallback = f"+{cloud_user}+{os.environ.get('USER', 'unknown')}"
    new_key = hashlib.sha256(os.urandom(32) + fallback.encode()).hexdigest()
    settings[key_name] = new_key
    return new_key


def run_nextcloudcmd(
    local_folder: str, url: str, username: str, password: str
) -> int:
    """Reusable function that invokes nextcloudcmd. Returns exit code."""
    import subprocess

    cmd = [
        "nextcloudcmd",
        "--non-interactive",
        "--user",
        username,
        "--password",
        password,
        local_folder,
        url,
    ]
    log(
        f"Running: nextcloudcmd --non-interactive --user "
        f"{username} <local> <url>"
    )
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=3600
        )
        if result.returncode != 0:
            log(
                f"nextcloudcmd failed (code {result.returncode}): "
                f"{result.stderr.strip()}"
            )
        return result.returncode
    except Exception as e:
        log(f"Failed to run nextcloudcmd: {e}")
        return 1


def generate_bash_script(
    cloud: str,
    url: str,
    user: str,
    password_stored: str,
    app_key: str,
    unpriv: str | None,
) -> tuple[str, Path]:
    script_name = "nextcloudcmd-cron"
    if unpriv:
        script_name = f"nextcloudcmd-cron-{unpriv}"
    script_path = CRON_SCRIPT_DIR / script_name

    # Detect whether /tmp is tmpfs so we can safely redirect
    # verbose output there
    tmp_is_tmpfs = False
    try:
        with open("/proc/mounts", "r", encoding="utf-8") as f:
            for line in f:
                parts = line.split()
                if (
                    len(parts) >= 3
                    and parts[1] == "/tmp"
                    and parts[2] == "tmpfs"
                ):
                    tmp_is_tmpfs = True
                    break
    except Exception:
        pass
    log_redirect = (
        "/tmp/nextcloudcmd-cron.log" if tmp_is_tmpfs else "/dev/null"
    )

    notify_user = unpriv or os.environ.get("USER", "unknown")
    display = os.environ.get("DISPLAY", ":0")

    bash = f"""#!/bin/bash
# Generated by nextcloudcmd_cron.py — do not edit by hand
# This script must never run as root.
set -u
if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: nextcloudcmd-cron must not run as root" >&2
    exit 1
fi
LOCAL="{cloud}"
URL="{url}"
USER="{user}"
NOTIFY_USER="{notify_user}"
DISPLAY="{display}"
export DISPLAY

# If any nextcloudcmd is already running, do nothing this round
if pgrep -f '[n]extcloudcmd' >/dev/null 2>&1; then
    exit 0
fi

# If the GUI client is running, notify and skip
if pgrep -f '[n]extcloud' >/dev/null 2>&1; then
    # Notify as the unprivileged user on the correct display
    if command -v notify-send >/dev/null 2>&1; then
        sudo -u "$NOTIFY_USER" DISPLAY="$DISPLAY" notify-send \
            "Nextcloud cron skipped" \
            "nextcloud desktop client is running; " \
            "skipping nextcloudcmd this run" \
            --icon=dialog-information 2>/dev/null || true
    fi
    exit 0
fi

# Run nextcloudcmd, redirecting output to tmpfs log or /dev/null
# to avoid SSD wear
# from thousands of "no change" lines
exec python3 -c '
import sys
sys.path.insert(0, "{Path(__file__).parent}")
from nextcloudcmd_cron import run_nextcloudcmd, decrypt_password, load_settings
settings = load_settings()
app_key = settings.get("HIEROSOFT_APP_KEY", "")
stored = (settings.get("CLOUD_PASSWORD_FERNET")
          or settings.get("CLOUD_PASSWORD_XOR") or "")
if not stored:
    print("No stored password", file=sys.stderr)
    sys.exit(1)
pw = decrypt_password(stored, app_key)
sys.exit(run_nextcloudcmd("{cloud}", "{url}", "{user}", pw))
' >"{log_redirect}" 2>&1
"""
    return bash, script_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Install nextcloudcmd cron job"
    )
    parser.add_argument("--cloud", help="Local Nextcloud folder (CLOUD)")
    parser.add_argument(
        "--server-url", dest="server_url", help="CLOUD_SERVER_URL"
    )
    parser.add_argument("--user", dest="cloud_user", help="CLOUD_USER")
    parser.add_argument(
        "--password", help="CLOUD_PASSWORD (will not be stored in plaintext)"
    )
    parser.add_argument(
        "--unpriv-user", help="UNPRIV_USER if installing for another user"
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove the generated cron wrapper and related settings",
    )
    args = parser.parse_args()

    # Resolve target user and rebind paths to that user's home
    target_user, target_home = get_target_user_and_home(args.unpriv_user)
    global SETTINGS_PATH, LOG_DIR, INSTALL_LOG, CRON_SCRIPT_DIR
    SETTINGS_PATH = target_home / ".config" / "hierosoft" / "settings.json"
    LOG_DIR = target_home / ".var" / "log"
    INSTALL_LOG = LOG_DIR / "nextcloudcmd-cron-install.log"
    CRON_SCRIPT_DIR = target_home / ".local" / "bin"

    if args.uninstall:
        settings = load_settings()
        script_name = "nextcloudcmd-cron"
        script_path = CRON_SCRIPT_DIR / script_name
        removed = []
        if script_path.is_file():
            script_path.unlink()
            removed.append(str(script_path))
        # Remove stored password keys and related settings
        keys_to_remove = [
            k for k in list(settings) if k.startswith("CLOUD_PASSWORD_")
        ]
        for k in keys_to_remove:
            del settings[k]
            removed.append(f"settings:{k}")
        if "CLOUD_SERVER_URL" in settings:
            del settings["CLOUD_SERVER_URL"]
            removed.append("settings:CLOUD_SERVER_URL")
        if "CLOUD_USER" in settings:
            del settings["CLOUD_USER"]
            removed.append("settings:CLOUD_USER")
        if (
            "sysdirs" in settings
            and isinstance(settings["sysdirs"], dict)
            and "CLOUD" in settings["sysdirs"]
        ):
            del settings["sysdirs"]["CLOUD"]
            removed.append("settings:sysdirs.CLOUD")
        if removed:
            save_settings(settings)
            log("Uninstalled: " + ", ".join(removed))
        else:
            log("Nothing to uninstall (no script or stored settings found)")
        log(
            "Note: remove the cron line manually with crontab -e "
            "if you added one."
        )
        return 0

    settings = load_settings()
    sysdirs = settings.get("sysdirs", OrderedDict())

    # Resolve CLOUD
    cloud = args.cloud or sysdirs.get("CLOUD")
    if not cloud:
        default = Path.home() / "Nextcloud"
        if default.is_dir():
            cloud = str(default)
        else:
            log(
                "ERROR: CLOUD missing. Specify --cloud or set "
                "sysdirs.CLOUD in settings.json"
            )
            return 1
    if not Path(cloud).is_dir():
        log(f"ERROR: CLOUD directory does not exist: {cloud}")
        return 1

    # Resolve URL
    url = args.server_url or settings.get("CLOUD_SERVER_URL")
    if not url:
        log(
            "ERROR: CLOUD_SERVER_URL missing. Specify "
            "--server-url or set in settings.json"
        )
        return 1

    # Resolve user
    cloud_user = args.cloud_user or settings.get("CLOUD_USER")
    if not cloud_user:
        log(
            "ERROR: CLOUD_USER missing. Specify --user or set in settings.json"
        )
        return 1

    # Resolve password
    password = args.password
    if not password:
        # Try to decrypt from settings
        app_key = settings.get("HIEROSOFT_APP_KEY")
        stored = None
        for k in settings:
            if k.startswith("CLOUD_PASSWORD_"):
                stored = settings[k]
                break
        if stored and app_key:
            try:
                password = decrypt_password(stored, app_key)
            except Exception:
                password = None
        if not password:
            log("ERROR: CLOUD_PASSWORD missing. Specify --password")
            return 1

    # Test login
    log("Testing login...")
    rc = run_nextcloudcmd(cloud, url, cloud_user, password)
    if rc != 0:
        log("ERROR: incorrect password or login failed. Specify --password")
        return 1

    # Success — prepare to save
    app_key = get_or_create_app_key(settings, cloud_user)
    encrypted = encrypt_password(password, app_key)
    prefix = "CLOUD_PASSWORD_FERNET" if HAS_FERNET else "CLOUD_PASSWORD_XOR"
    settings[prefix] = encrypted
    settings["CLOUD_SERVER_URL"] = url
    settings["CLOUD_USER"] = cloud_user
    if "sysdirs" not in settings:
        settings["sysdirs"] = OrderedDict()
    settings["sysdirs"]["CLOUD"] = cloud

    # Generate and install script (always for the non-root target user)
    bash_content, script_path = generate_bash_script(
        cloud,
        url,
        cloud_user,
        encrypted,
        app_key,
        target_user if os.geteuid() == 0 else None,
    )
    CRON_SCRIPT_DIR.mkdir(parents=True, exist_ok=True)
    script_path.write_text(bash_content)
    script_path.chmod(0o755)
    log(f"Installed cron script: {script_path}")

    # Install cron (user crontab)
    cron_line = f"15 3 * * * {script_path}\n"
    # Note: actual crontab install left as manual or extended here
    log("Cron line (add with crontab -e as the target user, never as root):")
    log(cron_line.strip())
    log(
        "To remove later: python3 nextcloudcmd_cron.py --uninstall"
        + (" --unpriv-user " + target_user if os.geteuid() == 0 else "")
    )

    save_settings(settings)
    log("Settings saved to settings.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
