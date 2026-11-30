# -*- coding: utf-8 -*-
from __future__ import print_function

import os
import re
import sys

MODULE_DIR = os.path.dirname(os.path.realpath(__file__))
REPO_DIR = os.path.dirname(MODULE_DIR)

if __name__ == "__main__":
    sys.path.insert(0, REPO_DIR)

from linuxpreinstall.logging2 import getLogger  # noqa: E402
from linuxpreinstall.lplogging import echo0  # noqa: E402
from linuxpreinstall.sysdirs import sysdirs  # noqa: E402

logger = getLogger(__name__)

_, me = os.path.split(__file__)

# Default locations used by AppImageLauncher
APPS_DIR = os.path.join(sysdirs.get("HOME", os.path.expanduser("~")), "Applications")
BIN_DIR = os.path.join(sysdirs.get("HOME", os.path.expanduser("~")), ".local", "bin")

# Match common version/hash suffixes so we can strip them for the stable name
VERSION_RE = re.compile(
    r"[-_.]?"
    r"(?:v?\d+(?:\.\d+)*|"
    r"[0-9a-f]{7,40}|"
    r"x86_64|amd64|linux|appimage)"
    r"(?:[-_.][0-9a-f]{7,40})?",
    re.IGNORECASE,
)


def stable_name(filename):
    """Derive a short, versionless name from an AppImage filename."""
    stem = os.path.splitext(filename)[0]
    # Remove common version/hash/platform tokens
    cleaned = VERSION_RE.sub("", stem)
    # Collapse leftover separators and lowercase
    cleaned = re.sub(r"[-_.]+", "-", cleaned).strip("-_")
    return cleaned.lower() or stem.lower()


def ensure_bin_dir(bin_dir=None):
    """Create the bin directory if it does not exist."""
    if bin_dir is None:
        bin_dir = BIN_DIR
    if not os.path.isdir(bin_dir):
        try:
            os.makedirs(bin_dir)
        except OSError as ex:
            echo0("[{}] could not create {}: {}".format(me, bin_dir, ex))
            return False
    return True


def update_links(apps_dir=None, bin_dir=None):
    """Create or update versionless symlinks for AppImages.

    Returns a dict with keys: created, unchanged, missing_apps, errors.
    """
    if apps_dir is None:
        apps_dir = APPS_DIR
    if bin_dir is None:
        bin_dir = BIN_DIR

    result = {
        "created": 0,
        "unchanged": 0,
        "missing_apps": False,
        "errors": [],
    }

    if not os.path.isdir(apps_dir):
        echo0("[{}] No Applications directory at {}".format(me, apps_dir))
        result["missing_apps"] = True
        return result

    if not ensure_bin_dir(bin_dir):
        result["errors"].append("could not create {}".format(bin_dir))
        return result

    appimages = []
    try:
        for name in sorted(os.listdir(apps_dir)):
            if name.lower().endswith(".appimage"):
                appimages.append(os.path.join(apps_dir, name))
    except OSError as ex:
        echo0("[{}] cannot list {}: {}".format(me, apps_dir, ex))
        result["errors"].append(str(ex))
        return result

    if not appimages:
        echo0("[{}] No AppImages found in {}".format(me, apps_dir))
        return result

    for app in appimages:
        name = stable_name(os.path.basename(app))
        link = os.path.join(bin_dir, name)
        try:
            target = os.path.realpath(app)
        except OSError as ex:
            echo0("[{}] cannot resolve {}: {}".format(me, app, ex))
            result["errors"].append(str(ex))
            continue

        try:
            if os.path.islink(link):
                try:
                    current_resolved = os.path.realpath(link)
                except OSError:
                    current_resolved = os.readlink(link)
                if current_resolved == target:
                    echo0("[{}] ok   {} → {}".format(me, name, os.path.basename(target)))
                    result["unchanged"] += 1
                    continue
                os.unlink(link)

            os.symlink(target, link)
            echo0("[{}] link {} → {}".format(me, name, os.path.basename(target)))
            result["created"] += 1
        except OSError as ex:
            echo0("[{}] failed to link {}: {}".format(me, name, ex))
            result["errors"].append("{}: {}".format(name, ex))

    return result


def main(apps_dir=None, bin_dir=None):
    """Entry point used by the utilities script."""
    result = update_links(apps_dir=apps_dir, bin_dir=bin_dir)
    if result["missing_apps"]:
        return 1
    echo0("[{}] Done. {} symlink(s) created/updated in {}".format(
        me, result["created"], bin_dir or BIN_DIR))
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
