"""Generate a separate, user-owned Brave Origin configuration bundle."""
import argparse
import os
from pathlib import Path
import re
import shlex
import shutil
import xml.etree.ElementTree as ET
from xml.parsers import expat
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CONFIG = Path(__file__).resolve().parent / "config"
WEIGHTS = ("Black", "Bold", "Light", "Medium", "Regular", "Thin")
FONT_FILES = (
    ["inter/Inter.ttc", "noto/NotoColorEmoji.ttf", "noto/NotoSansSymbols2-Regular.ttf"]
    + [
        f"noto/{family}-{style}.ttf"
        for family in ("NotoSans", "NotoSerif")
        for weight in WEIGHTS
        for style in (weight, "Italic" if weight == "Regular" else weight + "Italic")
    ]
    + [
        f"noto/{family}-{weight}.ttf"
        for family in ("NotoSansMono", "NotoSansSymbols")
        for weight in WEIGHTS
    ]
    + [
        f"noto-cjk/NotoSansCJK-{weight}.ttc"
        for weight in (*WEIGHTS, "DemiLight")
    ]
)
RULE_FILES = (CONFIG / "rules.txt").read_text(encoding="utf-8").splitlines()
FORBIDDEN_RULE_TAGS = {"include", "dir", "cachedir", "reset-dirs", "remap-dir"}


def checked_file(path, roots):
    resolved = path.resolve(strict=True)
    if not resolved.is_file() or not any(resolved.is_relative_to(root) for root in roots):
        raise ValueError(f"Invalid or out-of-scope source: {path.name}")
    return resolved


def rule_bytes(path, roots):
    data = checked_file(path, roots).read_bytes()
    # Fontconfig's XML parser accepts the unbound xsi:nil attribute used by
    # some packaged rules. Expat without namespace processing matches that
    # behavior while retaining structural validation and rejecting path edits.
    parser = expat.ParserCreate()
    tags = []

    def start(tag, attrs):
        tags.append(tag)
        if tag.rsplit(":", 1)[-1] in FORBIDDEN_RULE_TAGS:
            raise ValueError(f"Fontconfig rule changes search paths: {path.name}")

    def entity(*args):
        raise ValueError(f"Entity declaration in Fontconfig rule: {path.name}")

    parser.StartElementHandler = start
    parser.EntityDeclHandler = entity
    parser.Parse(data, True)
    if not tags or tags[0] != "fontconfig":
        raise ValueError(f"Invalid Fontconfig rule root: {path.name}")
    return data


def desktop_entry(text, launcher):
    # Keep the package's existing desktop actions, MIME types and translations.
    if re.search(r"(?mi)^DBusActivatable\s*=\s*true\s*$", text):
        raise ValueError("D-Bus activation would bypass the launcher")
    result = []
    count = 0
    for line in text.splitlines():
        if line.startswith("Exec="):
            updated, matched = re.subn(
                r"^Exec=(?:/usr/bin/)?brave-origin(?= |$)", f"Exec={launcher}", line
            )
            if not matched:
                raise ValueError("Unsupported packaged desktop Exec command")
            line = updated
            count += 1
        result.append(line)
    if not count:
        raise ValueError("No desktop launch commands found")
    return "\n".join(result) + "\n"


def generate(output, font_root, rules_root, desktop, browser, timezone=None):
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError("Output already exists; refusing to overwrite it")
    output = output.resolve()
    # Desktop Exec and Fontconfig XML are generated without shell interpolation.
    # Restrict paths instead of attempting to escape arbitrary desktop syntax.
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(output)):
        raise ValueError("Output path contains unsupported characters")
    if timezone:
        try:
            ZoneInfo(timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Unknown IANA timezone") from exc
    browser = Path(browser)
    if not browser.is_absolute() or not browser.is_file() or not os.access(browser, os.X_OK):
        raise ValueError("Brave Origin executable is missing or not executable")
    font_root = Path(font_root).resolve(strict=True)
    rules_root = Path(rules_root).resolve(strict=True)
    fonts = [checked_file(font_root / name, (font_root,)) for name in FONT_FILES]
    if len({p.name for p in fonts}) != len(FONT_FILES):
        raise ValueError("Duplicate font filenames")
    # On Arch, enabled system rules are symlinks into conf.avail.
    rules = {
        name: rule_bytes(
            rules_root / name, (rules_root, Path("/usr/share/fontconfig/conf.avail").resolve())
        )
        for name in RULE_FILES
    }
    launcher = output / "launch-brave-origin"
    desktop_text = desktop_entry(Path(desktop).read_text(encoding="utf-8"), launcher)
    xml = (CONFIG / "fonts.conf.in").read_text(encoding="utf-8").replace("@ROOT@", str(output))
    ET.fromstring(xml)
    lines = ["#!/usr/bin/env bash", "set -euo pipefail",
             "export FONTCONFIG_FILE=" + shlex.quote(str(output / "fonts.conf"))]
    lines.extend([
        'if [[ ! -r "$FONTCONFIG_FILE" || ! -d ' + shlex.quote(str(output / "fonts"))
        + " || ! -d " + shlex.quote(str(output / "conf.d")) + " ]]; then",
        '  printf "%s\\n" "Missing scoped font configuration; refusing to launch." >&2',
        "  exit 1",
        "fi",
    ])
    if timezone:
        lines.append("export TZ=" + shlex.quote(timezone))
    lines.append("exec " + shlex.quote(str(browser)) + ' "$@"')

    # All source validation precedes writing. Never replace existing bundles.
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for sub in ("fonts", "conf.d", "cache"):
        (output / sub).mkdir()
    for font in fonts:
        shutil.copyfile(font, output / "fonts" / font.name)
    for name, data in rules.items():
        (output / "conf.d" / name).write_bytes(data)
    (output / "fonts.conf").write_text(xml, encoding="utf-8")
    launcher.write_text("\n".join(lines) + "\n", encoding="utf-8")
    launcher.chmod(0o700)
    (output / "brave-origin.desktop").write_text(desktop_text, encoding="utf-8")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=Path.home() / ".local/share/brave-origin-privacy-config")
    parser.add_argument("--timezone", help="Optional IANA zone; otherwise keep the inherited timezone")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run as your desktop user, not root")
    try:
        result = generate(args.output, "/usr/share/fonts", "/etc/fonts/conf.d",
                          "/usr/share/applications/brave-origin.desktop",
                          "/usr/bin/brave-origin", args.timezone)
    except (OSError, ValueError, ET.ParseError, expat.ExpatError) as exc:
        parser.exit(1, f"Cannot generate bundle: {exc}\n")
    print(f"Generated {len(FONT_FILES)} font files and {len(RULE_FILES)} rules in {result}")
    print("No desktop entry was installed; review and launch the generated wrapper first.")


if __name__ == "__main__":
    main()
