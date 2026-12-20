# Отчёт проверки source ZIP сборки №4

**Снимок:** 2026-12-16, ветка `arena/653b3cd0-ai-lokai`, базовый `HEAD` `7ca0649e57b6e8088596816c0fc18cfa2c9fd579`. Архив содержит текущее рабочее дерево поверх указанного HEAD; Git history в ZIP не входит.

## Артефакты

- `FIX4_BUILD_SOURCE.zip`: **433 453 bytes**, **55 членов** (54 payload + `FIX4_SOURCE_MANIFEST.json`).
- SHA-256: **`d09ee3a35942e91ce98276a4a5185940a126bd85a7c778ed453a9df2fb9d752b`**.
- Sidecar `FIX4_BUILD_SOURCE.zip.sha256` содержит то же значение; проверка `sha256sum -c` пройдена.
- Отдельные source archives: `B21_BUILD_SOURCE.zip` — **54 файла, 435 447 bytes**; `B2_DESKTOP_TEST.zip` — **43 файла, 404 410 bytes**. Fix4 строится отдельным builder'ом и не является переименованием B2.1 ZIP.
- Все три ZIP — локальные ignored artifacts, не добавлены в Git. В составе Fix4 есть актуальный Desktop `/desktop/`, backend B1/API, Arena, voice, model и Blender lifecycle, frontend и build inputs. Нет retired standalone launchers/CLI picker, root legacy web UI, экспериментального `/desktop-b1/` UI/test и `web/` payload.

## Проверки архивов

- `FIX4_BUILD_ARCHIVE="$PWD/FIX4_BUILD_SOURCE.zip" python -m unittest discover -s tests -p 'test_fix4_source_archive.py' -q` — **2 tests, OK на фактическом ZIP**. Проверены CRC/manifest/per-file SHA, безопасные уникальные имена, исключение user data и бинарников, отсутствие retired путей, import closure, clean extraction и изолированный `python -I` import/API/catalog smoke. Smoke из чистой распаковки также поднял loopback HTTP runtime и проверил `/desktop/`, `app.js` и CSRF-защищённый B1 state.
- `B21_BUILD_ARCHIVE="$PWD/B21_BUILD_SOURCE.zip" python -m unittest discover -s tests -p 'test_b21_source_archive.py' -q` — **2 tests, OK на фактическом 54-файловом ZIP**.
- `B2_TEST_ARCHIVE="$PWD/B2_DESKTOP_TEST.zip" python -m unittest discover -s tests -p 'test_b2_local.py' -q` — **6 tests, OK на фактическом 43-файловом ZIP**. B2 local browser E2E также запускался из этой распаковки.
- Дополнительный inventory-проход подтвердил для каждого ZIP `ZipFile.testzip() is None`, наличие актуальных Desktop/backend файлов, отсутствие удалённых UI/launcher путей и каталога `web/`.
- Targeted secret-pattern scan по текстовым файлам Fix4 нашёл один шаблон `Bearer` в комментарии `runtime_paths.py` («bearer; do not inspect contents»); это false positive, не секрет/credential. Автоматические archive tests дополнительно исключают credential files и user data.

## Регрессия после cleanup и аудита translator

- `python -m unittest discover -s tests -q` — **372 tests, OK, 1 skipped**; `python -m unittest discover -s windows_app/tests -q` — **3 OK**.
- `run_live_e2e.py` — OK, включая проверку, что retired legacy API routes (в том числе `POST /api/translate`) недоступны, удалённый `/desktop-b1/` отвечает 404, а текущие `/desktop/` и B1 workflow работают.
- B2 local archive E2E, B2.1 settings E2E (`first`/`second`) и migration Chromium E2E (`first`/`second`) завершились успешно с loopback synthetic providers. `python -m py_compile` и Node syntax/activity checks — OK.
- Аудит не нашёл callers старого `WebManager.translate`: не было UI/route/indirect-dispatch пути. Удалены его prompt/limits/method и `translation_busy` plumbing; B1 translator action остаётся unknown/400, а локальный opt-in dictionary не использует LLM. Permission stdin fallback в `agent.py` сохранён: `ask_permission` по-прежнему вызывает его вне Web mode; `tests/test_permission_timeout.py` покрывает TTY/pipe timeout и доступность следующего ввода.

## Не проверено

Сценарий `build_windows.ps1`, PyInstaller и Windows CPython 3.11.18 не запускались. Нет новой проверки EXE, WebView2, Credential Manager, native Explorer/clipboard/IME, реального KoboldCpp/GGUF/Blender и внешних API. Все новые browser/provider проверки использовали Chromium на Linux, synthetic/mocked зависимости и loopback servers; они не подтверждают Windows/WebView2 acceptance.
