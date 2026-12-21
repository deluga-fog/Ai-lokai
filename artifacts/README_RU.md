# Архивы сборок и тестовых исходников

В [`archives/`](archives/) хранятся упакованные исходные снимки и временный пакет для B2 preview:

- `B2_DESKTOP_TEST.zip` — B2 preview source archive. Пересобирается командой `python windows_app/tests/build_b2_test_archive.py`.
- `B21_BUILD_SOURCE.zip` — исходники для пробной B2.1 Windows-сборки. Пересобирается командой `python windows_app/tests/build_b21_source.py`.
- `FIX4_BUILD_SOURCE.zip` и `FIX4_BUILD_SOURCE.zip.sha256` — отдельный Fix4 source snapshot и его SHA-256 sidecar. Пересобираются командой `python windows_app/tests/build_fix4_source.py`.

Архивы не являются готовыми EXE и не содержат моделей или пользовательских данных. После изменения исходников архивы нужно пересобрать; отчёты и границы проверок собраны в [`../docs/reports/`](../docs/reports/).
