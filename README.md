# Brave Origin privacy configuration

A browser-scoped reduced font inventory and optional timezone override for Brave
Origin on CachyOS/Arch Linux. The goal is to reduce unnecessary fingerprint
signals while keeping the normal browser, extensions, and desktop fonts.

This is not a hardened browser fork or an anonymity guarantee. Brave's native
fingerprint protections remain the primary defense. A custom font set or timezone
can itself become a distinguishing signal; fewer exposed fonts do not necessarily
mean a larger anonymity set.

## Requirements

- Brave Origin installed with `/usr/bin/brave-origin` and
  `/usr/share/applications/brave-origin.desktop`.
- Python 3.11 or newer, Bash, Fontconfig, `pacman`, and the system timezone database.
- Arch packages: `fontconfig`, `inter-font`, `noto-fonts`, `noto-fonts-cjk`, `noto-fonts-emoji`.
- The enabled Fontconfig rules listed in [config/rules.txt](config/rules.txt).
  Package layouts and rule names may differ on other distributions or versions.
  Missing or unexpected inputs cause the generator to stop.

No font binaries or third-party configuration files are distributed here. The
generator copies the selected fonts and system rules from packages already
installed on your own machine.

## Generate and test

Run these commands as your regular desktop user:

```bash
git clone https://github.com/milan483/brave-origin-privacy-config.git
cd brave-origin-privacy-config
python3 build_config.py
```

The default output is `~/.local/share/brave-origin-privacy-config`. The generator
refuses to overwrite an existing output directory. It does not install packages,
modify the system timezone, read the browser profile, or change your default browser.
The output path must contain only ordinary ASCII path characters (letters,
numbers, underscores, dots, hyphens and slashes).

If a timezone override fits your location/network configuration, explicitly choose
one instead of the default generation command, for example:

```bash
python3 build_config.py --timezone Asia/Singapore
```

This is appropriate only if the intended timezone is UTC+08:00 with Singapore's
rules. It does not change the system clock. Do not blindly use a timezone that
conflicts with your network or scheduling needs. Omit the option to keep the
inherited timezone.

Inspect the generated font inventory and launcher before use:

```bash
bundle="$HOME/.local/share/brave-origin-privacy-config"
FONTCONFIG_FILE="$bundle/fonts.conf" fc-list -f '%{file}\n' | sort -u | wc -l
bash -n "$bundle/launch-brave-origin"
desktop-file-validate "$bundle/brave-origin.desktop"
python3 -m json.tool "$bundle/manifest.json" >/dev/null
```

The expected inventory is 46 font files (Inter, Noto Sans/Serif/Mono, CJK,
symbols and color emoji). Fontconfig can report more families or faces than files;
website-detected fonts and metrics are different measurements.

### Atomic output and provenance

The generator validates its inputs first, builds the bundle in a hidden temporary
directory beside the requested destination, and publishes it with Linux
`renameat2(RENAME_NOREPLACE)`. The destination appears only after the complete
bundle is ready. Existing files, directories and symlinks are never replaced.
If the platform does not provide atomic no-replace directory renames, generation
fails closed and removes its temporary staging directory.

A forced process termination or power loss can leave a hidden
`.bundle.tmp-*` staging directory. It is not the published bundle. Inspect it
and confirm no generator is still running before removing a stale staging
directory; the generator does not delete old temporary directories automatically.

Each bundle contains `manifest.json` with the generator and Python versions,
the selected timezone override, installed versions of core dependencies and actual
source-file owner packages, and SHA-256 hashes
for the selected fonts, Fontconfig rules, template and generated launch/config
files. It records font source filenames relative to the font root, not absolute
machine paths, and does not include a generation timestamp. The manifest helps
audit a bundle; it does not prove that installed package contents are authentic.
Keep generated manifests local unless you intentionally choose to disclose their
package and timezone information. Package ownership must be available through
`pacman`; unowned source files cause generation to fail.

Fully exit all Brave Origin processes, then launch:

```bash
"$bundle/launch-brave-origin"
```

The wrapper delegates to the packaged Brave Origin launcher with its usual
arguments, and does not add any flag to disable browser security or sandboxing.
It uses the package's normal profile selection. A running browser process may
ignore the environment of later invocations.

### Optional desktop integration

The generated desktop file preserves the package's launch actions, MIME
associations and translations, while routing its Exec commands through the
wrapper. Review it and install it only if there is no existing user override:

```bash
mkdir -p "$HOME/.local/share/applications"
entry="$HOME/.local/share/applications/brave-origin.desktop"
if [ ! -e "$entry" ] && [ ! -L "$entry" ]; then
  install -m 644 "$bundle/brave-origin.desktop" "$entry"
else
  printf '%s\n' 'Existing desktop override: review and merge manually.'
fi
```

On KDE, refresh the application cache with `kbuildsycoca6` if needed. Existing
default-browser associations using the same desktop ID should remain valid.
Direct binary invocations and independently generated web-app shortcuts may
bypass this wrapper; update those separately after reviewing their commands.
Do not overwrite existing user launchers without preserving them.

To roll back, fully exit Brave, remove only the desktop override you installed
(or restore your previous override), and reopen the normal packaged browser.
The generated bundle can then be removed separately. Do not delete the Brave
profile. Generate a fresh bundle at a different output path to test upgrades.

## Brave settings

Configure these in the browser UI; the generator deliberately does not rewrite
browser preferences:

- Use Brave's native fingerprint protection (Strict, where offered) and tracker blocking.
- Enable Global Privacy Control if available; respect site compatibility needs.
- Enable language fingerprinting protection where available.
- Prefer blocking third-party cookies and HTTPS upgrades.
- Restrict extension site access to necessary sites where compatible. Password
  managers and passkeys may require access to the login site or all sites.
  Test authentication before relying on restricted extension permissions.
- Avoid adding competing fingerprint-spoofing extensions.

## Verification

Run [BrowserLeaks](https://browserleaks.com/fonts),
[EFF Cover Your Tracks](https://coveryourtracks.eff.org/) and
[CreepJS](https://abrahamjuliot.github.io/creepjs/) if you choose to disclose
ordinary browser fingerprint information to those sites. Compare results before
and after a full restart. Measure the reported timezone in both the page and
worker contexts; inspect WebRTC separately. Test normal browsing and passkeys.
Same-site hash stability does not establish cross-site linkability or isolation.

The exact browser-visible font counts and fingerprint uniqueness depend on
browser version, fonts, font rules, test methodology, and the comparison
population. This repository does not publish individual fingerprints, IP
addresses, profile files or personal browsing history.

Automated checks use synthetic font/rule fixtures and a mock browser:

```bash
python3 -m unittest discover -s tests -v
```

Those checks verify generation, argument forwarding, timezone selection,
non-overwrite behavior, and rejection of invalid inputs. They do not establish
live Brave fingerprint effectiveness. Actual Fontconfig and desktop validation
requires a compatible Linux installation.


## Development

The project has no third-party Python runtime dependencies. Python 3.11 or newer
is supported.

Run the synthetic regression suite from the repository root:

```bash
python3 -m unittest discover -s tests -v
```

Tests use synthetic font files, Fontconfig rules and a mock browser. They do not
verify live Brave fingerprint effectiveness. For changes to Fontconfig or
launcher integration, follow the native validation requirement in
[AGENTS.md](AGENTS.md) and report native, synthetic and hosted-CI results
separately.

See [CONTRIBUTING.md](CONTRIBUTING.md) for branch, pull request, privacy and
validation conventions.

## Licensing

The original project code and documentation are licensed under MIT; see
[LICENSE](LICENSE). That license does not replace the licenses for third-party
fonts or system Fontconfig rules copied into a locally generated bundle.

For the core font and Fontconfig dependencies, the installed CachyOS package
metadata inspected for this setup reported:

| Package | Package license identifier |
|---|---|
| `fontconfig` | `HPND AND Unicode-DFS-2016` |
| `inter-font` | `OFL-1.1-RFN` |
| `noto-fonts` | `OFL-1.1-no-RFN` |
| `noto-fonts-cjk` | `OFL-1.1` |
| `noto-fonts-emoji` | `OFL-1.1-no-RFN` |

These identifiers came from the installed package metadata, not a full legal
review or a redistribution of the license texts. They may differ with package
versions or distributions. Check the license files shipped with the packages
you install, including any other packages providing selected Fontconfig rules.
This repository does not contain or redistribute the font binaries
or copied system Fontconfig rules.
