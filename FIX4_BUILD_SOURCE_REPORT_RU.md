# Отчёт проверки source ZIP сборки №4

**Снимок:** 2026-12-16, ветка `arena/653b3cd0-ai-lokai`, исходный `HEAD` `b75a0309c62d23d0223aee05a112ee73e72d68f7`. Архив включает текущие изменения рабочего дерева поверх этого HEAD; Git history в ZIP не входит.

## Артефакт

- Файл: `FIX4_BUILD_SOURCE.zip`
- Размер: **498 917 bytes**
- Членов ZIP: **62** (61 source/assets payload + `FIX4_SOURCE_MANIFEST.json`)
- SHA-256: **`c80edf6b5d1c3a8f5654bd94a6112455b12fa8dd437788c6d9bfbf058eef8c6b`**
- Companion: `FIX4_BUILD_SOURCE.zip.sha256`
- Архив отдельный от `Fix4-Resume.zip` (требования) и `B21_BUILD_SOURCE.zip` (B2.1); у него свой builder `windows_app/tests/build_fix4_source.py` и in-archive file/size/SHA manifest. Архив не добавлен в Git.

## Проверки

- `python -m unittest tests.test_fix4_source_archive` — **2 tests, OK**; builder создаёт архив во временном каталоге, проверяет структуру/manifest, зависимости, PyInstaller hidden imports, ресурсные SVG, исключения бинарных/пользовательских данных и project-local import closure.
- `FIX4_BUILD_ARCHIVE="$PWD/FIX4_BUILD_SOURCE.zip" python -m unittest tests.test_fix4_source_archive` — **2 tests, OK на фактическом deliverable ZIP**; содержимое извлечено в новый временный каталог, импорты выполнены через `python -I` без `PYTHONPATH` и без импорта исходников из репозитория. Synthetic adapter проверил state/capabilities/skills/projects, каталог с временным GGUF-заголовком, отсутствие изменения этого файла, словарь по умолчанию выключен, Blender не запускается и версия не probe'ится. Также поднят loopback HTTP-сервер из распаковки: GET `/desktop/` и `/desktop/app.js`, CSRF-защищённый POST `/api/b1` с успешным state response.
- Полная регрессия: `python -m unittest discover -s tests -p 'test_*.py'` — **394 tests, OK, 1 skipped**; `windows_app/tests` — **3 OK**; UI permission-race, Web archive activity, Desktop activity contract — OK. `git diff --check` — OK.
- Дополнительная проверка `zipfile.testzip()` — ошибок нет, имена членов уникальны, всего 62; sidecar checksum сверена повторно.
- Targeted scan содержимого ZIP: нет `.env`, данных чатов/workspaces/ledger, requirements archive, AWS/GitHub/OpenAI-like token или bearer secret patterns; запрещённые модели/бинарники отсекаются builder/test.
- `FIX4_BUILD_RU.md` внутри архива описывает безопасную распаковку и Windows build command. Он прямо предупреждает, что Linux/Chromium source/import smoke не является реальной Windows сборкой.

## Не проверено

`build_windows.ps1`, PyInstaller и Windows CPython 3.11.18 не запускались; нет проверки EXE, WebView2, Windows Credential Manager, Explorer/native clipboard, реального KoboldCpp/GGUF/Blender и внешних API. Архив прошёл только source/ZIP/isolated-import smoke на Linux; Windows/WebView2 acceptance остаётся необходимой. ZIP и checksum созданы, но не закоммичены и не запушены.