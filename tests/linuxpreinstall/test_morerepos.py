#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Tests for linuxpreinstall.morerepos matching the design specifications.

Covers:
- program id from hyphenated names (stop at version or arch, join with ".")
- version from URL path or tag
- Darwin acceptance of pkg/app/dmg containing macos/osx
- hard-fail only on explicit arch mismatch, explicit package mismatch,
  or AppImage-only on non-Linux
- OrderedDict construction and object_pairs_hook loading
"""
from __future__ import print_function

import os
import sys
import unittest
import json
import tempfile

from collections import OrderedDict

# Make the repository importable when running from the source tree
TESTS_SUB_DIR = os.path.dirname(os.path.realpath(__file__))
REPO_DIR = os.path.dirname(os.path.dirname(TESTS_SUB_DIR))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from linuxpreinstall.morerepos import (  # noqa: E402
    program_id_from_name,
    classify_asset,
    version_from_url_or_tag,
    select_asset,
    asset_matches,
    load_settings,
    save_settings,
    record_updater,
    settings_path,
)


class TestProgramId(unittest.TestCase):

    def test_hyphenated_name_stops_at_platform_and_arch(self):
        # Spec: boscaceoil-blue-linux-x86_64.zip -> "boscaceoil.blue"
        name = "boscaceoil-blue-linux-x86_64.zip"
        self.assertEqual(program_id_from_name(name), "boscaceoil.blue")

    def test_simple_name(self):
        self.assertEqual(
            program_id_from_name("appimagelauncher_3.0.0-beta-2_amd64.deb"),
            "appimagelauncher",
        )

    def test_stops_at_version_token(self):
        self.assertEqual(
            program_id_from_name("my-tool-1.2.3-linux-x86_64.tar.gz"),
            "my.tool",
        )

    # Edge cases drawn from nopackage local_machine.json (unique patterns)
    def test_multi_hyphen_before_version(self):
        # live-usb-maker-qt-21.11... -> live.usb.maker.qt
        self.assertEqual(
            program_id_from_name(
                "live-usb-maker-qt-21.11.glibc2.28-x86_64.AppImage"
            ),
            "live.usb.maker.qt",
        )
        # yubikey-manager-qt-1.2.5-linux.AppImage -> yubikey.manager.qt
        self.assertEqual(
            program_id_from_name("yubikey-manager-qt-1.2.5-linux.AppImage"),
            "yubikey.manager.qt",
        )

    def test_eez_studio_hyphen_to_dot(self):
        self.assertEqual(
            program_id_from_name("EEZ-Studio-0.28.0.AppImage"),
            "eez.studio",
        )

    def test_underscore_name_then_version(self):
        # openxcom_git_2024_06_25_0105-... -> openxcom.git
        self.assertEqual(
            program_id_from_name(
                "openxcom_git_2024_06_25_0105-x86_64.AppImage"
            ),
            "openxcom.git",
        )

    def test_underscore_v_prefix_version(self):
        # Godot_v3.6-stable_x11.64 -> godot
        self.assertEqual(
            program_id_from_name("Godot_v3.6-stable_x11.64"),
            "godot",
        )
        # Redot_v26.1-stable_linux_x64 -> redot
        self.assertEqual(
            program_id_from_name("Redot_v26.1-stable_linux_x64"),
            "redot",
        )

    def test_platform_token_stops_even_underscore(self):
        # OrcaSlicer_Linux_AppImage_... -> orcaslicer
        self.assertEqual(
            program_id_from_name(
                "OrcaSlicer_Linux_AppImage_Ubuntu2404_V2.4.0-alpha.AppImage"
            ),
            "orcaslicer",
        )

    def test_gimp_appimage_release_keeps_release(self):
        # GIMP_AppImage-release-2.10.22-... -> gimp.appimage.release
        self.assertEqual(
            program_id_from_name(
                "GIMP_AppImage-release-2.10.22-withplugins-x86_64.AppImage"
            ),
            "gimp.appimage.release",
        )

    def test_camelcase_no_separators(self):
        self.assertEqual(
            program_id_from_name("LVGLProjectCreator.AppImage"),
            "lvglprojectcreator",
        )

    def test_lowercase_always(self):
        self.assertEqual(
            program_id_from_name("GIMP-3.0.4-x86_64.AppImage"),
            "gimp",
        )
        self.assertEqual(
            program_id_from_name("Cursor-0.49.5-x86_64.AppImage"),
            "cursor",
        )
        self.assertEqual(
            program_id_from_name("StargateDAW-24.02.2-linux-x86_64.AppImage"),
            "stargate",  # known_luids override
        )

    def test_known_luids_override(self):
        # stargatedaw -> stargate (nopackage known_luids)
        self.assertEqual(
            program_id_from_name("StargateDAW-24.02.2-linux-x86_64.AppImage"),
            "stargate",
        )
        # descent3.release -> descent3
        self.assertEqual(
            program_id_from_name("Descent3-Release-1.5.0-linux.zip"),
            "descent3",
        )

    def test_icons_override_luid(self):
        # ultimaker.cura -> cura (nopackage icons override)
        self.assertEqual(
            program_id_from_name("UltiMaker-Cura-5.10.0-linux-X64.AppImage"),
            "cura",
        )

    def test_more_servers_keeps_full_id(self):
        # more-servers.sh -> more.servers (not truncated to "more")
        self.assertEqual(
            program_id_from_name("more-servers.sh"),
            "more.servers",
        )

    def test_es_de_keeps_full_id(self):
        # ES-DE_x64.AppImage -> es.de (not truncated to "es")
        self.assertEqual(
            program_id_from_name("ES-DE_x64.AppImage"),
            "es.de",
        )


class TestVersionFromUrl(unittest.TestCase):

    def test_version_from_url_path(self):
        url = (
            "https://github.com/YuriSizov/boscaceoil-blue/releases/download/"
            "3.1.2-stable/boscaceoil-blue-linux-x86_64.zip"
        )
        self.assertEqual(version_from_url_or_tag(url), "3.1.2-stable")

    def test_version_from_tag_preferred(self):
        url = "https://example.com/releases/download/1.0/file.zip"
        self.assertEqual(version_from_url_or_tag(url, tag="v2.5.0"), "2.5.0")


class TestClassifyAsset(unittest.TestCase):

    def test_boscaceoil_example(self):
        url = (
            "https://github.com/YuriSizov/boscaceoil-blue/releases/download/"
            "3.1.2-stable/boscaceoil-blue-linux-x86_64.zip"
        )
        info = classify_asset("boscaceoil-blue-linux-x86_64.zip", url)
        self.assertEqual(info["program_id"], "boscaceoil.blue")
        self.assertEqual(info["version"], "3.1.2-stable")
        self.assertEqual(info["platform"], "Linux")
        self.assertEqual(info["architecture"], "x86_64")
        self.assertEqual(info["package"], "zip")
        self.assertIsInstance(info, OrderedDict)


class TestDarwinMatching(unittest.TestCase):

    def test_pkg_with_macos_ok_on_darwin(self):
        info = classify_asset("SomeApp-macos.pkg")
        self.assertTrue(asset_matches(info, "Darwin", "x86_64"))

    def test_app_with_osx_ok_on_darwin(self):
        info = classify_asset("SomeApp-osx.app")
        self.assertTrue(asset_matches(info, "Darwin", "arm64"))

    def test_linux_deb_rejected_on_darwin(self):
        info = classify_asset("tool-linux-x86_64.deb")
        self.assertFalse(asset_matches(info, "Darwin", "x86_64"))


class TestHardFailConditions(unittest.TestCase):

    def _releases(self, assets):
        return [OrderedDict([
            ("tag_name", "1.0.0"),
            ("assets", assets),
        ])]

    def test_explicit_arch_mismatch_fails(self):
        assets = [
            OrderedDict([
                ("name", "tool-linux-aarch64.deb"),
                ("browser_download_url", "https://ex/a.deb"),
            ]),
        ]
        info, err = select_asset(
            self._releases(assets), system="Linux", machine="x86_64"
        )
        self.assertIsNone(info)
        self.assertIsNotNone(err)
        self.assertIn("architecture", err.lower())

    def test_appimage_only_on_windows_fails(self):
        assets = [
            OrderedDict([
                ("name", "tool-x86_64.AppImage"),
                ("browser_download_url", "https://ex/a.AppImage"),
            ]),
        ]
        info, err = select_asset(
            self._releases(assets), system="Windows", machine="x86_64"
        )
        self.assertIsNone(info)
        self.assertIsNotNone(err)
        self.assertIn("AppImage", err)

    def test_matching_deb_succeeds(self):
        assets = [
            OrderedDict([
                ("name", "appimagelauncher_3.0.0-beta-2_amd64.deb"),
                ("browser_download_url",
                 "https://github.com/TheAssassin/AppImageLauncher/"
                 "releases/download/continuous/"
                 "appimagelauncher_3.0.0-beta-2_amd64.deb"),
            ]),
        ]
        info, err = select_asset(
            self._releases(assets), system="Linux", machine="x86_64"
        )
        self.assertIsNone(err)
        self.assertIsNotNone(info)
        self.assertEqual(info["package"], "deb")
        self.assertEqual(info["architecture"], "x86_64")


class TestSettingsJson(unittest.TestCase):

    def test_ordereddict_roundtrip(self):
        tmp = tempfile.mkdtemp()
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = tmp
        try:
            ok = record_updater(
                program_key="appimagelauncher",
                architecture="x86_64",
                installer_url="https://example.com/a.deb",
                updater="/tmp/appimagelauncher.py",
                src_path="/tmp/a.deb",
                version="3.0.0",
            )
            self.assertTrue(ok)
            data = load_settings()
            self.assertIsInstance(data, OrderedDict)
            self.assertIn("updaters", data)
            programs = data["updaters"]["programs"]
            self.assertIn("appimagelauncher", programs)
            entry = programs["appimagelauncher"]
            self.assertEqual(entry["architecture"], "x86_64")
            self.assertEqual(entry["updater"], "/tmp/appimagelauncher.py")
            self.assertEqual(entry["version"], "3.0.0")
            # Confirm object_pairs_hook path by re-reading raw
            path = settings_path()
            with open(path, "r") as f:
                raw = json.load(f, object_pairs_hook=OrderedDict)
            self.assertIsInstance(raw, OrderedDict)
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old


if __name__ == "__main__":
    unittest.main()
