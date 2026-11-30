# -*- coding: utf-8 -*-
"""Reusable helpers for GitHub releases and filename/platform matching.

Design patterns used here (also recorded in project directives):
- JSON is always loaded with object_pairs_hook=OrderedDict.
- New dicts are constructed as OrderedDict.
- Filename components are split on "-", but hyphens that belong to the
  program name (before the first version or architecture token) are
  joined with "." to form a stable program id.
- Version is preferred from the release tag / URL path when available.
- platform.system() and platform.machine() drive matching.
- Only fail hard when the remaining candidates are explicitly
  incompatible with the current platform or architecture.
"""
from __future__ import print_function

import json
import os
import platform
import re
import sys
import tempfile
import urllib.request

from collections import OrderedDict

try:
    from urllib.request import urlopen
except ImportError:
    from urllib2 import urlopen

MODULE_DIR = os.path.dirname(os.path.realpath(__file__))
REPO_DIR = os.path.dirname(MODULE_DIR)

if __name__ == "__main__":
    sys.path.insert(0, REPO_DIR)

from linuxpreinstall.logging2 import getLogger  # noqa: E402
from linuxpreinstall.lplogging import echo0  # noqa: E402
from linuxpreinstall.sysdirs import sysdirs  # noqa: E402

logger = getLogger(__name__)

_, me = os.path.split(__file__)

# Common architecture tokens (normalized)
ARCH_ALIASES = {
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "x64": "x86_64",
    "aarch64": "aarch64",
    "arm64": "aarch64",
    "armv7l": "armv7",
    "armv7": "armv7",
    "i386": "i386",
    "i686": "i386",
    "x86": "i386",
    "x11.64": "x86_64",  # seen in Godot_v3.6-stable_x11.64
    "linux64": "x86_64",
}

# Platform tokens found in filenames
PLATFORM_TOKENS = {
    "linux": "Linux",
    "windows": "Windows",
    "win": "Windows",
    "win32": "Windows",
    "win64": "Windows",
    "darwin": "Darwin",
    "macos": "Darwin",
    "osx": "Darwin",
    "mac": "Darwin",
}

# Package type by extension (lowercase)
PKG_BY_EXT = {
    ".deb": "deb",
    ".rpm": "rpm",
    ".appimage": "appimage",
    ".exe": "exe",
    ".msi": "msi",
    ".dmg": "dmg",
    ".pkg": "pkg",
    ".app": "app",
    ".zip": "zip",
    ".tar.gz": "tarball",
    ".tgz": "tarball",
    ".tar.xz": "tarball",
    ".tar.bz2": "tarball",
}


def normalize_arch(raw):
    """Return a canonical architecture string or None."""
    if not raw:
        return None
    key = raw.lower().replace("-", "_")
    return ARCH_ALIASES.get(key)


def current_platform():
    """Return (system, machine_norm) using the platform module."""
    system = platform.system()  # Linux, Windows, Darwin, ...
    machine = platform.machine() or ""
    return system, normalize_arch(machine) or machine.lower()


# Overrides from Hierosoft/nopackage (nopackage/__init__.py).
# known_luids: parsed id -> canonical luid
# icons: parsed id -> preferred icon/luid name (also overrides luid)
known_luids = {
    "stargatedaw": "stargate",  # appimage=stargatedaw others named stargate
    "descent3.release": "descent3",
}
icons = {
    "ultimaker.cura": "cura",
    "freecad": "org.freecadweb.FreeCAD",
}


def to_luid(name):
    """Lowercase and apply known_luids / icons overrides (nopackage style)."""
    luid = name.replace(" ", ".").lower()
    known = known_luids.get(luid)
    if known:
        return known
    # icons override also replaces the luid (nopackage does luid = try_icon)
    icon_override = icons.get(luid)
    if icon_override:
        return icon_override
    return luid


def program_id_from_name(filename):
    """Derive a stable lowercase program id (luid) from a release asset filename.

    Hyphens that appear before the first version or architecture token
    are treated as part of the program name and joined with ".".
    Underscores in the name portion are also joined with ".".
    Example: boscaceoil-blue-linux-x86_64.zip -> "boscaceoil.blue"
    Example: openxcom_git_2024_06_25_0105-x86_64.AppImage -> "openxcom.git"
    Example: yubikey-manager-qt-1.2.5-linux.AppImage -> "yubikey.manager.qt"

    Stops at the first version-like token, architecture token, or
    platform token (whether hyphen- or underscore-separated).
    Always returns lowercase, then applies known_luids / icons overrides.
    """
    stem = filename
    for ext in sorted(PKG_BY_EXT.keys(), key=len, reverse=True):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    else:
        stem = os.path.splitext(stem)[0]

    # Normalize separators so we can walk tokens uniformly
    tokens = re.split(r"[-_]", stem)
    name_parts = []
    for token in tokens:
        if not token:
            continue
        low = token.lower()
        # Stop at arch or platform
        if normalize_arch(low) or low in PLATFORM_TOKENS:
            break
        # Stop at version-like (digit start or v+digit)
        if re.match(r"^v?\d", low):
            break
        name_parts.append(token)
    if not name_parts:
        name_parts = [tokens[0]] if tokens else [stem]
    raw = ".".join(name_parts).lower()
    return to_luid(raw)


def version_from_url_or_tag(url, tag=None):
    """Extract a version string from a release URL path or tag."""
    if tag:
        return tag.lstrip("v")
    if not url:
        return None
    # .../releases/download/<version>/...
    m = re.search(r"/releases/download/([^/]+)/", url)
    if m:
        return m.group(1).lstrip("v")
    return None


def classify_asset(name, url=None, tag=None):
    """Return an OrderedDict describing one release asset."""
    info = OrderedDict()
    info["name"] = name
    info["url"] = url
    low = name.lower()

    pkg = None
    for ext, kind in sorted(PKG_BY_EXT.items(), key=lambda kv: -len(kv[0])):
        if low.endswith(ext):
            pkg = kind
            break
    info["package"] = pkg

    # Platform token
    plat = None
    for token, system in PLATFORM_TOKENS.items():
        if token in low.split("-") or token in low.split("_"):
            plat = system
            break
    # Darwin special case: any .pkg/.app/.dmg with macos/osx in the name
    if plat is None and pkg in ("pkg", "app", "dmg"):
        if "macos" in low or "osx" in low or "darwin" in low:
            plat = "Darwin"
    info["platform"] = plat

    # Architecture: prefer whole tokens that include underscores (x86_64, etc.)
    arch = None
    # First look for known multi-char arch tokens in the raw name
    for token in sorted(ARCH_ALIASES.keys(), key=len, reverse=True):
        if token in low.replace("-", "_"):
            arch = ARCH_ALIASES[token]
            break
    # Fallback: split and check individual parts
    if arch is None:
        for part in re.split(r"[-.]", low):
            n = normalize_arch(part)
            if n:
                arch = n
                break
    info["architecture"] = arch

    info["program_id"] = program_id_from_name(name)
    info["version"] = version_from_url_or_tag(url, tag)
    return info


def asset_matches(info, system, machine):
    """Return True if the asset is compatible with the current host."""
    plat = info.get("platform")
    arch = info.get("architecture")
    pkg = info.get("package")

    # Platform must match if explicit
    if plat and plat != system:
        return False

    # Architecture must match if explicit
    if arch and machine and arch != machine:
        return False

    # AppImage is Linux-only
    if pkg == "appimage" and system != "Linux":
        return False

    # Darwin: .pkg/.app/.dmg are fine even without a platform token
    if system == "Darwin" and pkg in ("pkg", "app", "dmg"):
        return True

    # Windows: prefer exe/msi
    if system == "Windows" and pkg in ("exe", "msi"):
        return True

    # Linux: deb/rpm/appimage/zip/tarball are candidates
    if system == "Linux" and pkg in ("deb", "rpm", "appimage", "zip", "tarball"):
        return True

    # No explicit mismatch
    return plat is None or plat == system


def get_latest_release(api_url):
    """Fetch the first (latest) release object as OrderedDict."""
    with urlopen(api_url) as resp:
        releases = json.load(resp, object_pairs_hook=OrderedDict)
    if not releases:
        return None
    return releases[0]


def select_asset(releases, system=None, machine=None):
    """Pick the best matching asset from a list of release objects.

    Returns (asset_info, error_message). error_message is None on success.
    Only returns a non-None error when the candidates are explicitly
    incompatible (explicit arch mismatch, explicit package mismatch, or
    the only remaining option is AppImage on a non-Linux host).
    """
    if system is None or machine is None:
        system, machine = current_platform()

    candidates = []
    explicit_arch = False
    explicit_pkg = False
    only_appimage = True

    for release in releases:
        tag = release.get("tag_name")
        for asset in release.get("assets", []):
            info = classify_asset(
                asset.get("name", ""),
                asset.get("browser_download_url"),
                tag,
            )
            info["raw"] = asset
            candidates.append(info)
            if info.get("architecture"):
                explicit_arch = True
            if info.get("package"):
                explicit_pkg = True
            if info.get("package") != "appimage":
                only_appimage = False

    matching = [c for c in candidates if asset_matches(c, system, machine)]

    if not matching:
        if explicit_arch and all(
            c.get("architecture") and c["architecture"] != machine
            for c in candidates
        ):
            return None, "No asset matches architecture {}".format(machine)
        if explicit_pkg and only_appimage and system != "Linux":
            return None, "Only AppImage assets found and host is not Linux"
        if explicit_pkg and not any(
            asset_matches(c, system, machine) for c in candidates
        ):
            return None, "No asset matches platform {}".format(system)
        return None, "No suitable asset found"

    # Prefer native packages, then continuous/gha, then first
    def rank(c):
        pkg = c.get("package") or ""
        native = 0 if pkg in ("deb", "rpm", "exe", "msi", "pkg", "dmg") else 1
        continuous = 0 if (
            "continuous" in (c.get("name") or "").lower()
            or "gha" in (c.get("name") or "").lower()
        ) else 1
        return (native, continuous)

    matching.sort(key=rank)
    return matching[0], None


def settings_path():
    """Return the path to ~/.config/hierosoft/settings.json (cross-platform)."""
    system = platform.system()
    if system == "Windows":
        base = os.environ.get("APPDATA") or sysdirs.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "hierosoft", "settings.json")
    # Linux and Darwin: XDG-style config
    config = os.environ.get("XDG_CONFIG_HOME")
    if not config:
        config = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(config, "hierosoft", "settings.json")


def load_settings():
    """Load settings.json as OrderedDict (object_pairs_hook)."""
    path = settings_path()
    if not os.path.isfile(path):
        return OrderedDict()
    try:
        with open(path, "r") as f:
            data = json.load(f, object_pairs_hook=OrderedDict)
        if not isinstance(data, dict):
            return OrderedDict()
        return data
    except Exception as ex:
        echo0("[{}] could not load {}: {}".format(me, path, ex))
        return OrderedDict()


def save_settings(data):
    """Write settings as OrderedDict (creates parent dirs).

    Atomic: write to a temporary file in the same directory, then only
    if that completes without error remove the target (if it exists)
    and rename the temp file into place. A failure leaves the previous
    target intact.
    """
    path = settings_path()
    parent = os.path.dirname(path)
    if not os.path.isdir(parent):
        try:
            os.makedirs(parent)
        except OSError as ex:
            echo0("[{}] could not create {}: {}".format(me, parent, ex))
            return False
    ordered = OrderedDict(data) if not isinstance(data, OrderedDict) else data
    # Temp file in the same directory so os.rename is atomic on the same fs
    tmp_fd, tmp_path = tempfile.mkstemp(
        prefix=".settings-", suffix=".json.tmp", dir=parent
    )
    try:
        with os.fdopen(tmp_fd, "w") as f:
            json.dump(ordered, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        # Only now replace the target
        if os.path.exists(path):
            os.remove(path)
        os.rename(tmp_path, path)
        return True
    except Exception as ex:
        echo0("[{}] could not save {}: {}".format(me, path, ex))
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False


def record_updater(program_key, architecture, installer_url, updater,
                   src_path, version=None):
    """Add or update an entry under updaters.programs in settings.json."""
    settings = load_settings()
    updaters = settings.get("updaters")
    if not isinstance(updaters, dict):
        updaters = OrderedDict()
        settings["updaters"] = updaters
    programs = updaters.get("programs")
    if not isinstance(programs, dict):
        programs = OrderedDict()
        updaters["programs"] = programs

    entry = OrderedDict()
    entry["architecture"] = architecture
    entry["installer_url"] = installer_url
    entry["updater"] = updater
    entry["src_path"] = src_path
    if version:
        entry["version"] = version

    programs[program_key] = entry
    return save_settings(settings)
