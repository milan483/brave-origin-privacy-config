# Repository instructions

This project generates an isolated Fontconfig bundle and launcher for Linux Brave Origin.
Do not access or publish browser profiles, credentials or raw fingerprints; do not
commit personal paths or third-party font files. Native tests may generate a
separate temporary bundle from installed font packages. Keep the generator non-privileged and
non-overwriting. Stage generated output separately and publish only a complete
bundle with atomic no-replace semantics. Keep manifests free of absolute machine
paths and browser-derived data. Preserve the browser's normal arguments and sandbox.

Use a dedicated branch and draft pull request for changes. Run
`python3 -m unittest discover -s tests -v`. For changes to Fontconfig or launch
integration, verify an isolated generated bundle with actual system packages
where available; distinguish native tests from synthetic fixtures and CI.
