#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Maintain versionless symlinks in ~/.local/bin for AppImages managed by
AppImageLauncher (normally in ~/Applications).

For each *.AppImage it finds, it creates or updates a lowercase symlink
without the version/hash portion of the filename.

Example:
  ~/Applications/LibreMerge-1.6.0-x86_64_9a0c6ee....AppImage
  → ~/.local/bin/libremerge

Re-run after adding or updating AppImages.
"""
from __future__ import print_function

import os
import sys

# Fault-tolerant module discovery: parent of realpath to self is the
# repo root, so linuxpreinstall can be imported without being installed.
if __name__ == "__main__":
    SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
    REPO_DIR = os.path.dirname(SCRIPTS_DIR)
    sys.path.insert(0, REPO_DIR)

from linuxpreinstall.moreappimage import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
