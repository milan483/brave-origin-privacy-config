import errno
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

from build_config import (
    FONT_FILES,
    PACKAGE_NAMES,
    RULE_FILES,
    atomic_publish,
    generate,
    parse_pacman_package_versions,
    query_pacman_package_versions,
)


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="brave-config-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fonts = self.root / "source-fonts"
        self.rules = self.root / "rules"
        self.rules.mkdir()
        self.out = self.root / "bundle"
        for name in FONT_FILES:
            path = self.fonts / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        for name in RULE_FILES:
            (self.rules / name).write_text("<fontconfig/>")
        self.desktop = self.root / "system.desktop"
        self.desktop.write_text(
            "[Desktop Entry]\nName=Brave Origin\nExec=brave-origin %U\n"
            "Actions=new-window;new-private-window;\n"
            "[Desktop Action new-window]\nExec=brave-origin\n"
            "[Desktop Action new-private-window]\nExec=brave-origin --incognito\n"
        )
        self.browser = self.root / "mock-browser"
        self.browser.write_text(
            '#!/bin/bash\nprintf "%s\\n" "$FONTCONFIG_FILE" "$TZ" "$@"\n'
        )
        self.browser.chmod(0o700)

    def build(self, tz=None, package_versions=None):
        return generate(
            self.out,
            self.fonts,
            self.rules,
            self.desktop,
            self.browser,
            tz,
            package_versions,
        )

    def test_bundle_wrapper_and_manifest(self):
        packages = {
            "fontconfig": "2:2.18.4-1.1",
            "inter-font": "4.1-1",
            "ttf-dejavu": "2.37-8",
        }
        self.build("Asia/Singapore", packages)
        self.assertEqual(len(FONT_FILES), 46)
        self.assertEqual(
            {p.name for p in (self.out / "fonts").iterdir()},
            {Path(name).name for name in FONT_FILES},
        )
        self.assertEqual(
            {p.name for p in (self.out / "conf.d").iterdir()},
            set(RULE_FILES),
        )
        xml = ET.parse(self.out / "fonts.conf").getroot()
        self.assertEqual(xml.findtext("dir"), str(self.out / "fonts"))
        self.assertEqual(xml.findtext("include"), str(self.out / "conf.d"))

        wrapper = self.out / "launch-brave-origin"
        subprocess.run(["bash", "-n", wrapper], check=True)
        lines = subprocess.check_output(
            [wrapper, "--incognito", "https://example.org/a b"],
            text=True,
        ).splitlines()
        self.assertEqual(
            lines,
            [
                str(self.out / "fonts.conf"),
                "Asia/Singapore",
                "--incognito",
                "https://example.org/a b",
            ],
        )
        execs = [
            line
            for line in (self.out / "brave-origin.desktop").read_text().splitlines()
            if line.startswith("Exec=")
        ]
        self.assertEqual(
            execs,
            [
                f"Exec={wrapper} %U",
                f"Exec={wrapper}",
                f"Exec={wrapper} --incognito",
            ],
        )

        manifest_path = self.out / "manifest.json"
        manifest_text = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["timezone_override"], "Asia/Singapore")
        self.assertEqual(manifest["source_package_versions"], packages)
        self.assertEqual(len(manifest["fonts"]), len(FONT_FILES))
        self.assertEqual(len(manifest["fontconfig_rules"]), len(RULE_FILES))
        self.assertNotIn(str(self.root), manifest_text)
        for item in manifest["fonts"]:
            actual = hashlib.sha256(
                (self.out / "fonts" / item["filename"]).read_bytes()
            ).hexdigest()
            self.assertEqual(item["sha256"], actual)
        for item in manifest["fontconfig_rules"]:
            actual = hashlib.sha256(
                (self.out / "conf.d" / item["filename"]).read_bytes()
            ).hexdigest()
            self.assertEqual(item["sha256"], actual)
        for name, expected in manifest["generated_files"].items():
            actual = hashlib.sha256((self.out / name).read_bytes()).hexdigest()
            self.assertEqual(expected, actual)
        self.assertEqual(
            {p.name for p in self.root.glob(".bundle.tmp-*")},
            set(),
        )

    def test_no_timezone_override(self):
        self.build()
        env = dict(os.environ, TZ="UTC")
        lines = subprocess.check_output(
            [self.out / "launch-brave-origin"],
            env=env,
            text=True,
        ).splitlines()
        self.assertEqual(lines[1], "UTC")
        manifest = json.loads((self.out / "manifest.json").read_text())
        self.assertIsNone(manifest["timezone_override"])

    def test_existing_output_untouched(self):
        self.out.mkdir()
        sentinel = self.out / "keep"
        sentinel.write_text("unchanged")
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(sentinel.read_text(), "unchanged")

    def test_existing_output_symlink_untouched(self):
        target = self.root / "existing"
        target.mkdir()
        sentinel = target / "keep"
        sentinel.write_text("unchanged")
        self.out.symlink_to(target, target_is_directory=True)
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertTrue(self.out.is_symlink())
        self.assertEqual(sentinel.read_text(), "unchanged")

    def test_atomic_publish_moves_complete_directory(self):
        staging = self.root / ".staging"
        staging.mkdir()
        (staging / "complete").write_text("ready")
        atomic_publish(staging, self.out)
        self.assertFalse(staging.exists())
        self.assertEqual((self.out / "complete").read_text(), "ready")

    def test_atomic_publish_never_replaces_existing_destination(self):
        staging = self.root / ".staging"
        staging.mkdir()
        (staging / "new").write_text("new")
        self.out.mkdir()
        sentinel = self.out / "keep"
        sentinel.write_text("unchanged")
        with self.assertRaises(FileExistsError):
            atomic_publish(staging, self.out)
        self.assertEqual(sentinel.read_text(), "unchanged")
        self.assertTrue((staging / "new").is_file())

    def test_missing_atomic_rename_support_fails_closed_and_cleans(self):
        with mock.patch("build_config.ctypes.CDLL", return_value=object()):
            with self.assertRaises(OSError) as raised:
                self.build()
        self.assertEqual(raised.exception.errno, errno.ENOSYS)
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.glob(".bundle.tmp-*")), [])

    def test_output_race_does_not_replace_existing_destination(self):
        real_publish = atomic_publish

        def occupy_then_publish(staging, output):
            output.mkdir()
            (output / "keep").write_text("created by competing process")
            real_publish(staging, output)

        with mock.patch("build_config.atomic_publish", side_effect=occupy_then_publish):
            with self.assertRaises(FileExistsError):
                self.build()
        self.assertEqual(
            (self.out / "keep").read_text(),
            "created by competing process",
        )
        self.assertEqual(list(self.root.glob(".bundle.tmp-*")), [])

    def test_dangling_destination_symlink_race_does_not_follow_target(self):
        target = self.root / "unintended"
        real_resolve = Path.resolve

        def race(path, *args, **kwargs):
            if path == self.out and not path.is_symlink():
                path.symlink_to(target, target_is_directory=True)
            return real_resolve(path, *args, **kwargs)

        # Simulate a destination symlink appearing after the first check,
        # before a whole-path resolve could follow it.
        original = Path.is_symlink

        def inject(path):
            result = original(path)
            if path == self.out and not result:
                path.symlink_to(target, target_is_directory=True)
            return result

        with mock.patch.object(Path, "is_symlink", inject), mock.patch.object(Path, "resolve", race):
            with self.assertRaises((FileExistsError, ValueError)):
                self.build()
        self.assertTrue(self.out.is_symlink())
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".bundle.tmp-*")), [])

    def test_copy_failure_cleans_staging_and_leaves_output_absent(self):
        with mock.patch(
            "build_config.shutil.copyfile",
            side_effect=OSError("synthetic copy failure"),
        ):
            with self.assertRaisesRegex(OSError, "synthetic copy failure"):
                self.build()
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.glob(".bundle.tmp-*")), [])

    def test_missing_font_rejected_before_staging(self):
        (self.fonts / FONT_FILES[0]).unlink()
        with self.assertRaises(FileNotFoundError):
            self.build()
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.glob(".bundle.tmp-*")), [])

    def test_external_font_symlink_rejected(self):
        outside = self.root / "outside"
        outside.write_text("synthetic")
        font = self.fonts / FONT_FILES[0]
        font.unlink()
        font.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.root.glob(".bundle.tmp-*")), [])

    def test_rule_cannot_add_font_directory(self):
        (self.rules / RULE_FILES[0]).write_text(
            "<fontconfig><dir>/tmp</dir></fontconfig>"
        )
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_rule_cannot_include_other_configuration(self):
        (self.rules / RULE_FILES[0]).write_text(
            "<fontconfig><include>other.conf</include></fontconfig>"
        )
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_packaged_unbound_xsi_attribute(self):
        rule = (
            '<fontconfig><match><test><const xsi:nil="true"/></test></match></fontconfig>'
        )
        (self.rules / RULE_FILES[0]).write_text(rule)
        self.build()
        self.assertEqual(
            (self.out / "conf.d" / RULE_FILES[0]).read_text(),
            rule,
        )

    def test_entity_declaration_rejected(self):
        (self.rules / RULE_FILES[0]).write_text(
            '<!DOCTYPE fontconfig [<!ENTITY x "<dir>/tmp</dir>">]>'
            "<fontconfig>&x;</fontconfig>"
        )
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_missing_generated_config_refuses_to_launch(self):
        self.build()
        (self.out / "fonts.conf").unlink()
        result = subprocess.run(
            [self.out / "launch-brave-origin"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to launch", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_unsupported_exec_rejected(self):
        self.desktop.write_text("[Desktop Entry]\nExec=other-browser %U\n")
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_dbus_activation_rejected(self):
        self.desktop.write_text(
            "[Desktop Entry]\nExec=brave-origin %U\nDBusActivatable=true\n"
        )
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_unknown_timezone_rejected(self):
        with self.assertRaises(ValueError):
            self.build("Not/A_Timezone")
        self.assertFalse(self.out.exists())

    def test_package_version_parser(self):
        output = "\n".join(
            f"{name} {index}:1.2.3-4"
            for index, name in enumerate(PACKAGE_NAMES, start=1)
        )
        parsed = parse_pacman_package_versions(output)
        self.assertEqual(set(parsed), set(PACKAGE_NAMES))
        with self.assertRaises(ValueError):
            parse_pacman_package_versions("fontconfig 2.0-1")

    def test_package_query_includes_actual_source_owners(self):
        names = set(PACKAGE_NAMES) | {"ttf-dejavu"}
        results = [
            subprocess.CompletedProcess([], 0, stdout="ttf-dejavu\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="".join(
                f"{name} 1.0-1\n" for name in sorted(names)
            ), stderr=""),
        ]
        source = self.fonts / FONT_FILES[0]
        with mock.patch("build_config.subprocess.run", side_effect=results) as run:
            versions = query_pacman_package_versions([source])
        self.assertEqual(set(versions), names)
        self.assertEqual(run.call_args_list[0].args[0],
                         ["pacman", "-Qoq", "--", str(source.resolve())])
        self.assertEqual(run.call_args_list[1].args[0],
                         ["pacman", "-Q", "--", *sorted(names)])

    def test_package_query_rejects_unowned_source(self):
        with mock.patch("build_config.subprocess.run", return_value=
                        subprocess.CompletedProcess([], 1, stdout="", stderr="")):
            with self.assertRaises(RuntimeError):
                query_pacman_package_versions([self.fonts / FONT_FILES[0]])

    def test_invalid_package_metadata_rejected(self):
        with self.assertRaises(ValueError):
            self.build(package_versions={"invalid/package": "1.0-1"})

    def test_output_path_with_spaces_rejected_before_creation(self):
        output = self.root / "path with spaces" / "bundle"
        with self.assertRaises(ValueError):
            generate(
                output,
                self.fonts,
                self.rules,
                self.desktop,
                self.browser,
            )
        self.assertFalse(output.parent.exists())


if __name__ == "__main__":
    unittest.main()
