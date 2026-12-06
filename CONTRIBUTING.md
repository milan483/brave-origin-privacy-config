# Contributing

## Scope and compatibility

This project generates a browser-scoped Fontconfig bundle and launcher for Brave
Origin on CachyOS/Arch Linux. Keep changes focused on that purpose. Avoid adding
runtime dependencies, services, privileged operations, browser-profile access or
unrelated browser modifications without a clear requirement.

Preserve these project constraints:

- The generator runs as the regular desktop user and never requests elevation.
- Existing output paths are not overwritten.
- A published bundle is complete; generation failures must not expose partial output.
- The launcher preserves Brave Origin's arguments and normal sandbox behavior.
- Timezone selection remains optional and does not change the system timezone.
- Browser profiles, credentials, raw fingerprints, personal paths and third-party
  font binaries must not enter Git history, PRs or release artifacts.

## Branches and pull requests

- Do not implement directly on `main`.
- Use a focused `feat/`, `fix/`, `refactor/` or `chore/` branch based on the
  current `main`.
- Open a pull request with a clear scope and validation evidence.
- Keep changes reviewable. Split independent changes when doing so avoids
  coupling unrelated behavior.
- Do not include generated bundles, installed font files, local configuration,
  browser data or machine-specific paths in commits.

## Development environment

Requirements:

- Python 3.11 or newer
- Bash
- Fontconfig
- CachyOS/Arch package metadata for native package-version inspection

There are no third-party Python runtime dependencies.

Run the regression suite from the repository root:

```bash
python3 -m unittest discover -s tests -v
```

The unit tests use synthetic font files, synthetic Fontconfig rules and a mock
browser executable. They must not read a real browser profile or use real
fingerprint results.

For changes to Fontconfig or launcher integration, the repository instructions
also require validation of an isolated generated bundle with installed system
packages where available. Distinguish native integration results from synthetic
unit tests and hosted CI. Do not add font binaries or generated bundles to the
repository.

## Implementation and tests

- Add regression coverage for each testable behavior change.
- Test both allowed behavior and failure/invalid-input behavior.
- For validators and guards, include invalid fixtures and valid controls.
- Keep test fixtures synthetic and small.
- Preserve argument boundaries; do not interpolate browser arguments into shell
  source.
- Keep generated manifests free of absolute machine paths and browser-derived
  fingerprint data.
- Update README instructions when user-visible setup, requirements or rollback
  behavior changes.

## Pull request description

Include:

- What changed and why.
- Affected execution paths and important invariants, or why that analysis is
  not applicable.
- Tests and commands actually run.
- Exact tested commit when available.
- Native checks, hosted CI results and any skipped or unverified validation.
- Compatibility, licensing or provenance considerations for third-party assets.

Never report a test or native check as passing unless it was actually executed.
