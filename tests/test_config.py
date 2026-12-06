import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

from build_config import FONT_FILES, RULE_FILES, generate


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

    def build(self, tz=None):
        return generate(self.out, self.fonts, self.rules, self.desktop, self.browser, tz)

    def test_bundle_and_wrapper(self):
        self.build("Asia/Singapore")
        self.assertEqual(len(FONT_FILES), 46)
        self.assertEqual({p.name for p in (self.out / "fonts").iterdir()},
                         {Path(name).name for name in FONT_FILES})
        self.assertEqual({p.name for p in (self.out / "conf.d").iterdir()}, set(RULE_FILES))
        xml = ET.parse(self.out / "fonts.conf").getroot()
        self.assertEqual(xml.findtext("dir"), str(self.out / "fonts"))
        self.assertEqual(xml.findtext("include"), str(self.out / "conf.d"))
        wrapper = self.out / "launch-brave-origin"
        subprocess.run(["bash", "-n", wrapper], check=True)
        lines = subprocess.check_output([wrapper, "--incognito", "https://example.org/a b"],
                                        text=True).splitlines()
        self.assertEqual(lines, [str(self.out / "fonts.conf"), "Asia/Singapore",
                                 "--incognito", "https://example.org/a b"])
        execs = [line for line in (self.out / "brave-origin.desktop").read_text().splitlines()
                 if line.startswith("Exec=")]
        self.assertEqual(execs, [f"Exec={wrapper} %U", f"Exec={wrapper}",
                                 f"Exec={wrapper} --incognito"])

    def test_no_timezone_override(self):
        self.build()
        env = dict(os.environ, TZ="UTC")
        lines = subprocess.check_output([self.out / "launch-brave-origin"],
                                        env=env, text=True).splitlines()
        self.assertEqual(lines[1], "UTC")

    def test_existing_output_untouched(self):
        self.out.mkdir()
        sentinel = self.out / "keep"
        sentinel.write_text("unchanged")
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(sentinel.read_text(), "unchanged")

    def test_missing_font_rejected_before_write(self):
        (self.fonts / FONT_FILES[0]).unlink()
        with self.assertRaises(FileNotFoundError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_external_font_symlink_rejected(self):
        outside = self.root / "outside"
        outside.write_text("synthetic")
        font = self.fonts / FONT_FILES[0]
        font.unlink()
        font.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_rule_cannot_add_font_directory(self):
        (self.rules / RULE_FILES[0]).write_text("<fontconfig><dir>/tmp</dir></fontconfig>")
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_rule_cannot_include_other_configuration(self):
        (self.rules / RULE_FILES[0]).write_text("<fontconfig><include>other.conf</include></fontconfig>")
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_packaged_unbound_xsi_attribute(self):
        rule = '<fontconfig><match><test><const xsi:nil="true"/></test></match></fontconfig>'
        (self.rules / RULE_FILES[0]).write_text(rule)
        self.build()
        self.assertEqual((self.out / "conf.d" / RULE_FILES[0]).read_text(), rule)

    def test_entity_declaration_rejected(self):
        (self.rules / RULE_FILES[0]).write_text(
            '<!DOCTYPE fontconfig [<!ENTITY x "<dir>/tmp</dir>">]><fontconfig>&x;</fontconfig>'
        )
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_missing_generated_config_refuses_to_launch(self):
        self.build()
        (self.out / "fonts.conf").unlink()
        result = subprocess.run([self.out / "launch-brave-origin"],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to launch", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_unsupported_exec_rejected(self):
        self.desktop.write_text("[Desktop Entry]\nExec=other-browser %U\n")
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_dbus_activation_rejected(self):
        self.desktop.write_text("[Desktop Entry]\nExec=brave-origin %U\nDBusActivatable=true\n")
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.out.exists())

    def test_unknown_timezone_rejected(self):
        with self.assertRaises(ValueError):
            self.build("Not/A_Timezone")
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
