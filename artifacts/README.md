# Build and source archives

[`archives/`](archives/) contains packaged source snapshots and a temporary B2 preview package:

- `B2_DESKTOP_TEST.zip` — B2 preview source archive. Rebuild with `python windows_app/tests/build_b2_test_archive.py`.
- `B21_BUILD_SOURCE.zip` — source for the experimental B2.1 Windows build. Rebuild with `python windows_app/tests/build_b21_source.py`.
- `FIX4_BUILD_SOURCE.zip` and `FIX4_BUILD_SOURCE.zip.sha256` — a separate Fix4 source snapshot and its SHA-256 sidecar. Rebuild with `python windows_app/tests/build_fix4_source.py`.

These archives are not ready-to-run EXEs and do not contain models or user data. Rebuild them after changing the source. Reports and test boundaries are collected under [`../docs/reports/`](../docs/reports/); those historical reports are currently in Russian.
