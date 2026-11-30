#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Install the latest AppImageLauncher from GitHub releases.

Uses linuxpreinstall.morerepos for platform/architecture matching
and records the chosen asset under updaters.programs in
~/.config/hierosoft/settings.json.
"""
from __future__ import print_function

import os
import shutil
import subprocess
import sys
import tempfile

REPO = "TheAssassin/AppImageLauncher"
API_URL = "https://api.github.com/repos/{}/releases".format(REPO)

# Fault-tolerant module discovery when run from the repo tree.
if __name__ == "__main__":
    SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
    REPO_DIR = os.path.dirname(SCRIPTS_DIR)
    sys.path.insert(0, REPO_DIR)

from linuxpreinstall.morerepos import (  # noqa: E402
    current_platform,
    get_latest_release,
    record_updater,
    select_asset,
)


def run(cmd, check=True):
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=check)


def install_deb(path):
    run(["sudo", "apt", "install", "-y", "libfuse2t64"])
    run(["sudo", "dpkg", "-i", path])
    run(["sudo", "apt", "--fix-broken", "install", "-y"])


def install_rpm(path):
    if shutil.which("dnf"):
        run(["sudo", "dnf", "install", "-y", path])
    elif shutil.which("zypper"):
        run(["sudo", "zypper", "install", "-y", path])
    elif shutil.which("yum"):
        run(["sudo", "yum", "install", "-y", path])
    else:
        run(["sudo", "rpm", "-i", path])


def install_appimage(path):
    dest = os.path.expanduser("~/.local/bin/AppImageLauncher")
    parent = os.path.dirname(dest)
    if not os.path.isdir(parent):
        os.makedirs(parent)
    shutil.copy2(path, dest)
    os.chmod(dest, 0o755)
    print("Installed AppImage to {}".format(dest))
    print("You may want to add ~/.local/bin to your PATH if it is not already.")
    return dest


def main():
    system, machine = current_platform()
    print("Host: {} / {}".format(system, machine))
    print("Fetching releases...")

    latest = get_latest_release(API_URL)
    if not latest:
        print("No releases found.", file=sys.stderr)
        return 1

    # select_asset expects a list of release objects
    info, err = select_asset([latest], system=system, machine=machine)
    if err:
        print(err, file=sys.stderr)
        return 1

    asset = info.get("raw") or {}
    url = info.get("url") or asset.get("browser_download_url")
    name = info.get("name") or asset.get("name")
    pkg = info.get("package")
    version = info.get("version")

    print("Selected: {} ({})".format(name, pkg or "unknown"))

    updater = os.path.realpath(__file__)

    with tempfile.TemporaryDirectory() as tmp:
        local_path = os.path.join(tmp, name)
        print("Downloading {}".format(url))
        try:
            import urllib.request
            urllib.request.urlretrieve(url, local_path)
        except Exception as ex:
            print("Download failed: {}".format(ex), file=sys.stderr)
            return 1

        src_path = local_path
        if pkg == "deb":
            install_deb(local_path)
            program_key = "appimagelauncher"
        elif pkg == "rpm":
            install_rpm(local_path)
            program_key = "appimagelauncher"
        elif pkg == "appimage":
            src_path = install_appimage(local_path)
            program_key = "appimagelauncher-AppImage"
        else:
            print("Unsupported package type: {}".format(pkg), file=sys.stderr)
            return 1

        ok = record_updater(
            program_key=program_key,
            architecture=machine,
            installer_url=url,
            updater=updater,
            src_path=src_path,
            version=version,
        )
        if not ok:
            print("Failed to record updater entry for {}".format(program_key),
                  file=sys.stderr)
            return 1
        print("Recorded updater entry for {}".format(program_key))

    print("\nAppImageLauncher installed.")
    if pkg != "appimage":
        print("You can disable the daemon later with:")
        print("  systemctl --user disable --now appimagelauncherd.service")
    return 0


if __name__ == "__main__":
    sys.exit(main())
