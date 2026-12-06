"""Generate a separate, user-owned Brave Origin configuration bundle."""
import argparse
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from xml.parsers import expat
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CONFIG = Path(__file__).resolve().parent / "config"
GENERATOR_NAME = "brave-origin-privacy-config"
GENERATOR_VERSION = "0.2.0"
PACKAGE_NAMES = (
    "fontconfig",
    "inter-font",
    "noto-fonts",
    "noto-fonts-cjk",
    "noto-fonts-emoji",
)
AT_FDCWD = -100
RENAME_NOREPLACE = 1
PACKAGE_NAME_RE = r"[A-Za-z0-9][A-Za-z0-9@._+-]*"
PACKAGE_VERSION_RE = r"[A-Za-z0-9._:+-]+"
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
    # Fontconfig accepts the unbound xsi:nil attribute used by some packaged rules.
    # Expat without namespace processing matches that behavior and lets us reject
    # rules that could expand the bundle's font/configuration search paths.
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


def parse_pacman_package_versions(output, expected_names=PACKAGE_NAMES):
    versions = {}
    for line in output.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) != 2 or parts[0] not in expected_names or parts[0] in versions:
            raise ValueError("Unexpected pacman package-version output")
        versions[parts[0]] = parts[1]
    if set(versions) != set(expected_names):
        raise ValueError("Missing installed package-version information")
    return dict(sorted(versions.items()))


def query_pacman_package_versions(paths):
    # Include actual owners of copied inputs, not just the core dependencies.
    owners = subprocess.run(
        ["pacman", "-Qoq", "--", *(str(Path(path).resolve(strict=True)) for path in paths)],
        capture_output=True, text=True, check=False,
    )
    names = set(owners.stdout.splitlines())
    if owners.returncode != 0 or not names or any(
        not re.fullmatch(PACKAGE_NAME_RE, name) for name in names
    ):
        raise RuntimeError("Unable to identify installed packages owning bundle inputs")
    names.update(PACKAGE_NAMES)
    result = subprocess.run(
        ["pacman", "-Q", "--", *sorted(names)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Unable to query required installed package versions")
    return parse_pacman_package_versions(result.stdout, names)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_publish(staging, output):
    """Atomically publish a sibling directory without replacing any destination."""
    staging_path = Path(staging)
    output_path = Path(output)
    if staging_path.is_symlink() or output_path.is_symlink():
        raise ValueError("Staging and output paths must not be symlinks")
    if not staging_path.is_absolute() or not output_path.is_absolute():
        raise ValueError("Staging and output paths must be absolute")
    staging_parent = staging_path.parent.resolve(strict=True)
    output_parent = output_path.parent.resolve(strict=True)
    if staging_parent != output_parent:
        raise ValueError("Staging must be a sibling directory of the output")
    staging = staging_parent / staging_path.name
    output = output_parent / output_path.name
    if staging.is_symlink() or output.is_symlink() or not staging.is_dir():
        raise ValueError("Staging must be a real directory and output must not be a symlink")
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        renameat2 = libc.renameat2
    except AttributeError as exc:
        raise OSError(
            errno.ENOSYS,
            "atomic no-replace directory rename is unavailable",
        ) from exc

    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int
    result = renameat2(
        AT_FDCWD,
        os.fsencode(staging),
        AT_FDCWD,
        os.fsencode(output),
        RENAME_NOREPLACE,
    )
    if result == 0:
        return
    error = ctypes.get_errno()
    if error == errno.EEXIST:
        raise FileExistsError(error, os.strerror(error), str(output))
    raise OSError(error, os.strerror(error), str(output))


def build_manifest(staging, timezone, package_versions, template_bytes, rule_list_bytes):
    fonts = [
        {
            "source": source,
            "filename": Path(source).name,
            "sha256": sha256_file(staging / "fonts" / Path(source).name),
        }
        for source in FONT_FILES
    ]
    rules = [
        {"filename": name, "sha256": sha256_file(staging / "conf.d" / name)}
        for name in RULE_FILES
    ]
    generated = {
        name: sha256_file(staging / name)
        for name in ("fonts.conf", "launch-brave-origin", "brave-origin.desktop")
    }
    return {
        "schema_version": 1,
        "generator": {
            "name": GENERATOR_NAME,
            "version": GENERATOR_VERSION,
            "python_version": platform.python_version(),
        },
        "timezone_override": timezone,
        "source_package_versions": dict(sorted(package_versions.items())),
        "fontconfig_template_sha256": hashlib.sha256(template_bytes).hexdigest(),
        "rule_list_sha256": hashlib.sha256(rule_list_bytes).hexdigest(),
        "fonts": fonts,
        "fontconfig_rules": rules,
        "generated_files": generated,
    }


def generate(output, font_root, rules_root, desktop, browser, timezone=None,
             package_versions=None):
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError("Output already exists; refusing to overwrite it")
    # Resolve the parent only; do not follow a destination symlink created
    # between the initial existence check and atomic publication.
    output = output.parent.resolve() / output.name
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
    if len({path.name for path in fonts}) != len(FONT_FILES):
        raise ValueError("Duplicate font filenames")
    # On Arch, enabled system rules are symlinks into conf.avail.
    rules = {
        name: rule_bytes(
            rules_root / name,
            (rules_root, Path("/usr/share/fontconfig/conf.avail").resolve()),
        )
        for name in RULE_FILES
    }
    launcher = output / "launch-brave-origin"
    desktop_text = desktop_entry(Path(desktop).read_text(encoding="utf-8"), launcher)
    template_path = CONFIG / "fonts.conf.in"
    template_bytes = template_path.read_bytes()
    xml = template_bytes.decode("utf-8").replace("@ROOT@", str(output))
    ET.fromstring(xml)
    rule_list_bytes = (CONFIG / "rules.txt").read_bytes()
    packages = dict(package_versions or {})
    if any(
        not isinstance(name, str)
        or not re.fullmatch(PACKAGE_NAME_RE, name)
        or not isinstance(version, str)
        or not re.fullmatch(PACKAGE_VERSION_RE, version)
        for name, version in packages.items()
    ):
        raise ValueError("Invalid package-version metadata")

    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        "export FONTCONFIG_FILE=" + shlex.quote(str(output / "fonts.conf")),
        'if [[ ! -r "$FONTCONFIG_FILE" || ! -d '
        + shlex.quote(str(output / "fonts"))
        + " || ! -d "
        + shlex.quote(str(output / "conf.d"))
        + " ]]; then",
        '  printf "%s\\n" "Missing scoped font configuration; refusing to launch." >&2',
        "  exit 1",
        "fi",
    ]
    if timezone:
        lines.append("export TZ=" + shlex.quote(timezone))
    lines.append("exec " + shlex.quote(str(browser)) + ' "$@"')
    launcher_text = "\n".join(lines) + "\n"

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.tmp-", dir=output.parent))
    try:
        for subdirectory in ("fonts", "conf.d", "cache"):
            (staging / subdirectory).mkdir()
        for font in fonts:
            shutil.copyfile(font, staging / "fonts" / font.name)
        for name, data in rules.items():
            (staging / "conf.d" / name).write_bytes(data)
        (staging / "fonts.conf").write_text(xml, encoding="utf-8")
        (staging / "launch-brave-origin").write_text(launcher_text, encoding="utf-8")
        (staging / "launch-brave-origin").chmod(0o700)
        (staging / "brave-origin.desktop").write_text(desktop_text, encoding="utf-8")

        manifest = build_manifest(
            staging, timezone, packages, template_bytes, rule_list_bytes
        )
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        ET.parse(staging / "fonts.conf")
        json.loads((staging / "manifest.json").read_text(encoding="utf-8"))
        atomic_publish(staging, output)
    except BaseException:
        if staging.exists():
            try:
                shutil.rmtree(staging)
            except OSError as cleanup_error:
                raise RuntimeError(
                    "Generation failed and temporary staging cleanup also failed"
                ) from cleanup_error
        raise
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path.home() / ".local/share/brave-origin-privacy-config",
    )
    parser.add_argument(
        "--timezone",
        help="Optional IANA zone; otherwise keep the inherited timezone",
    )
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run as your desktop user, not root")
    try:
        sources = (
            [Path("/usr/share/fonts") / name for name in FONT_FILES]
            + [Path("/etc/fonts/conf.d") / name for name in RULE_FILES]
            + [Path("/usr/share/applications/brave-origin.desktop"), Path("/usr/bin/brave-origin")]
        )
        package_versions = query_pacman_package_versions(sources)
        result = generate(
            args.output,
            "/usr/share/fonts",
            "/etc/fonts/conf.d",
            "/usr/share/applications/brave-origin.desktop",
            "/usr/bin/brave-origin",
            args.timezone,
            package_versions,
        )
    except (OSError, ValueError, RuntimeError, ET.ParseError, expat.ExpatError) as exc:
        parser.exit(1, f"Cannot generate bundle: {exc}\n")
    print(
        f"Generated {len(FONT_FILES)} font files and {len(RULE_FILES)} rules "
        f"in {result}"
    )
    print("Wrote manifest.json with package versions and file hashes.")
    print("No desktop entry was installed; review and launch the generated wrapper first.")


if __name__ == "__main__":
    main()
