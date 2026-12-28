# Отчёт проверки source ZIP сборки №4

**Снимок:** 2026-12-16, ветка `arena/653b3cd0-ai-lokai`, `HEAD` `8f4dfefedcf2aaec68270d3406c3bf62b767dd7b` плюс незакоммиченные исправления shutdown lifecycle, workspace-предупреждения, панели активности и архива чатов. Архив содержит текущее рабочее дерево на момент сборки поверх указанного HEAD; Git history в ZIP не входит.

## Артефакты

- `FIX4_BUILD_SOURCE.zip`: **439 151 bytes**, **55 членов** (54 payload + `FIX4_SOURCE_MANIFEST.json`).
- SHA-256: **`9fb9e7b06c5304f9c5372cffc50b67b498abc13df48d2cbb8c60a5fb420403c5`**.
- Sidecar `FIX4_BUILD_SOURCE.zip.sha256` содержит то же значение; проверка `sha256sum -c` пройдена.
- Отдельные source archives: `B21_BUILD_SOURCE.zip` — **54 файла, 435 447 bytes**; `B2_DESKTOP_TEST.zip` — **43 файла, 404 410 bytes**. Fix4 строится отдельным builder'ом и не является переименованием B2.1 ZIP.
- Все три ZIP — локальные ignored artifacts, не добавлены в Git. В составе Fix4 есть актуальный Desktop `/desktop/`, backend B1/API, Arena, voice, model и Blender lifecycle, frontend и build inputs. Нет retired standalone launchers/CLI picker, root legacy web UI, экспериментального `/desktop-b1/` UI/test и `web/` payload.

## Исправление закрытия Desktop

В коде разделены два сервера: HTTP runtime интерфейса Desktop работает в том же процессе EXE и штатно закрывается всегда; локальный сервер модели KoboldCpp запускается отдельно и хранится в `WebManager.local_model_lifecycle` по прямому `Popen` handle. До исправления `WebManager.close()` безусловно вызывал `LocalModelLifecycle.close()`, который пытался завершить этот принадлежащий ему дочерний процесс. Владелец сообщил, что сервер оставался после выхода; фактический PID/тип оставшегося процесса в Windows здесь не снимался, поэтому причина наблюдения не объявляется подтверждённой.

Теперь перед закрытием диалог «Завершить работу сервера?» показывается только для живого дочернего процесса, принадлежащего этому Desktop; внешний или неидентифицированный сервер и отсутствие собственного процесса не вызывают вопроса. «Да» выбрано по умолчанию, Win32 message-filter меняет и фокус, и default-button для Enter при нажатии стрелок. «Нет» закрывает Desktop, освобождая Popen ownership без сигнала модели. «Да» ждёт остановки до 8 секунд; если остановка не подтверждена, после закрытия окна показывается предупреждение, что процесс может продолжить работу. Синтетические unit-тесты проверяют оба пути и сообщение об ошибке, но не являются проверкой реального Win32 диалога или EXE.

## Проверки архивов

- `FIX4_BUILD_ARCHIVE="$PWD/FIX4_BUILD_SOURCE.zip" python -m unittest discover -s tests -p 'test_fix4_source_archive.py' -q` — **2 tests, OK на фактическом ZIP**. Проверены CRC/manifest/per-file SHA, безопасные уникальные имена, исключение user data и бинарников, отсутствие retired путей, import closure, clean extraction и изолированный `python -I` import/API/catalog smoke. Smoke из чистой распаковки также поднял loopback HTTP runtime и проверил `/desktop/`, `app.js` и CSRF-защищённый B1 state.
- `B21_BUILD_ARCHIVE="$PWD/B21_BUILD_SOURCE.zip" python -m unittest discover -s tests -p 'test_b21_source_archive.py' -q` — **2 tests, OK на фактическом 54-файловом ZIP**.
- `B2_TEST_ARCHIVE="$PWD/B2_DESKTOP_TEST.zip" python -m unittest discover -s tests -p 'test_b2_local.py' -q` — **6 tests, OK на фактическом 43-файловом ZIP**. B2 local browser E2E также запускался из этой распаковки.
- Дополнительный inventory-проход подтвердил для каждого ZIP `ZipFile.testzip() is None`, наличие актуальных Desktop/backend файлов, отсутствие удалённых UI/launcher путей и каталога `web/`.
- Targeted secret-pattern scan по текстовым файлам Fix4 нашёл один шаблон `Bearer` в комментарии `runtime_paths.py` («bearer; do not inspect contents»); это false positive, не секрет/credential. Автоматические archive tests дополнительно исключают credential files и user data.

## Регрессия после cleanup и аудита translator (предыдущий снимок)

- `python -m unittest discover -s tests -p 'test_*.py' -q` — **381 tests, OK, 1 skipped**; `python -m unittest discover -s windows_app/tests -p 'test_*.py' -q` — **3 OK**.
- Targeted close/lifecycle tests: `test_b21_desktop.py` — **22 OK**; `test_b21_model_lifecycle.py` — **14 OK**; `test_b21_backend_lifecycle.py` — **1 OK**. These verify both Yes/No shutdown routing, the default-Yes message-box flags and keyboard choice mapping, and that No relinquishes only the owned model process while the Desktop HTTP server still closes.
- `run_live_e2e.py` — OK, включая проверку, что retired legacy API routes (в том числе `POST /api/translate`) недоступны, удалённый `/desktop-b1/` отвечает 404, а текущие `/desktop/` и B1 workflow работают.
- B2 local archive E2E, B2.1 settings E2E (`first`/`second`) и migration Chromium E2E (`first`/`second`) завершились успешно с loopback synthetic providers. `python -m py_compile` и Node syntax/activity checks — OK.
- Аудит не нашёл callers старого `WebManager.translate`: не было UI/route/indirect-dispatch пути. Удалены его prompt/limits/method и `translation_busy` plumbing; B1 translator action остаётся unknown/400, а локальный opt-in dictionary не использует LLM. Permission stdin fallback в `agent.py` сохранён: `ask_permission` по-прежнему вызывает его вне Web mode; `tests/test_permission_timeout.py` покрывает TTY/pipe timeout и доступность следующего ввода.

## Продолжение: reasoning провайдера, архив и регрессия Desktop

Workspace-предупреждение скрывается после первого сообщения в выбранном чате и не меняет permission policy. История чатов имеет отдельные обычную и архивную области; архивирование/восстановление сохраняет полную переписку и не перемещает workspace-файлы. Панель активности очищается на новом ходе. Desktop передаёт и показывает только строковый текст reasoning, пришедший как provider-событие текущего запроса; текст ограничен 24 000 символами и выводится как plain text. `reasoning_tokens` без текста и маркер без текста не открывают блок. Дельты потока и итоговый provider-текст не дублируются. Новый запрос очищает терминальное reasoning прошлого хода; API истории и архивный просмотр не добавляют его в сообщения переписки.

- `python -m unittest discover -s tests -p 'test_*.py' -q` — **385 tests, OK, 1 skipped**. Suite завершился с кодом 0; один нефатальный fixture-лог сообщил `[Errno 17] File exists` для `report.json`.
- `python -m unittest discover -s windows_app/tests -p 'test_*.py' -q` — **3 OK**; `node windows_app/tests/activity_contract.mjs`, Python compile-check, Node syntax-check и `git diff --check` — OK.
- `python windows_app/tests/run_migration_browser_e2e.py` — **first и second прошли** на loopback synthetic providers. Проверены точный provider reasoning через SSE и task dock, отсутствие блока при marker-only, очистка reasoning между ходами, permission panel, workspace-поведение и сохранение данных.
- Полный `windows_app/tests/run_live_e2e.py` завершился с кодом **0**: прошли B1 Desktop, все **18 DPI/zoom layouts**, performance для 100/500 чатов, восстановление `events_expired` без повторной отправки и сохранение позиции читателя.
- Архивный backend assertion подтверждён Python suite: архивный пустой чат сохраняет ID и следующий пустой чат получает новый ID. Archive browser-сценарий также проверяет отдельный просмотр, сохранение переписки и restore.
- Source ZIP пересобран: **55 files**. `python -m unittest tests.test_fix4_source_archive -q` — **2 OK**; проверены ZIP members/CRC, manifest, source doc и актуальный sidecar SHA в `FIX4_BUILD_SOURCE.zip.sha256`.

## Не проверено

Сценарий `build_windows.ps1`, PyInstaller и Windows CPython 3.11.18 не запускались. Ручная проверка закрытия EXE с WebView2 и реальным KoboldCpp не выполнена; также не подтверждены Credential Manager, native Explorer/clipboard/IME, реальный GGUF/Blender и внешние API.

## Повторная проверка после структурирования репозитория · 2026-12-16

Сборщики B2, B2.1 и Fix4 теперь используют индексированные пути документации и сохраняют ZIP в `artifacts/archives/`. Три архива пересобраны после удаления генерации изображений/YOLO и переноса документации и утилит:

- `B2_DESKTOP_TEST.zip` — 43 записи, **405 095 bytes**, SHA-256 `92c7ef416ee58113c1e9bc07812d7751521235fec6b2f975bdc6ef6d0610e302`.
- `B21_BUILD_SOURCE.zip` — 54 записи, **438 548 bytes**, SHA-256 `05c8425f504bc1327d25b559897f0156a40a091d991aca000279f12327d8a676`.
- `FIX4_BUILD_SOURCE.zip` — 55 записей, **437 943 bytes**, SHA-256 `213029e1273cc209593af008cb65690b9eeee6fcf8256ea8fa111274ab6e1066`; sidecar SHA-256 совпадает.

Для каждого фактического ZIP проверены CRC и отсутствие файлов генерации изображений/YOLO. Сборочные unittest `tests.test_b2_local`, `tests.test_b21_source_archive` и `tests.test_fix4_source_archive` — **10 OK**; B2 test валидирует свежий временный ZIP, а B2.1 и Fix4 проверены также против фактических архивов в `artifacts/archives/`. `python -m unittest discover -s tests -q` — **385 OK, 1 skipped**; `windows_app/tests` — **3 OK**. Python compile-check, Node syntax-check и проверка относительных Markdown-ссылок завершились успешно. В полном Python-наборе остаётся одно нефатальное сообщение fixture о существующем `report.json`; код завершения нулевой.

Повторный браузерный E2E B2 в этом Linux-окружении не завершился: временный Chromium не запускается из-за отсутствующей системной библиотеки `libnspr4.so`. Поэтому результат браузерного запуска относится к предыдущему историческому снимку выше; этот повторный прогон не подтверждён. Windows EXE/PyInstaller остаются непроверенными. Synthetic Chromium tests на Linux проверяют UI/API-контракты, но не являются Windows/WebView2 acceptance.
