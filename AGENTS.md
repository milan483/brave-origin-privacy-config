# Repository instructions

This project generates an isolated Fontconfig bundle and launcher for Linux Brave Origin.
Do not read, copy, modify or publish browser profiles, credentials, raw fingerprints,
personal paths, or third-party font files. Keep the generator non-privileged and
non-overwriting. Preserve the browser's normal arguments and sandbox.

Use a dedicated branch and draft pull request for changes. Run
`python3 -m unittest discover -s tests -v`. For changes to Fontconfig or launch
integration, verify an isolated generated bundle with actual system packages
where available; distinguish native tests from synthetic fixtures and CI.
