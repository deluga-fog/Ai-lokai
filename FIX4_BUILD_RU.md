# Ai-lokai Desktop · source snapshot сборки №4

Этот архив — отдельный source snapshot результата работ Fix4 в ветке Desktop. Он не является входным `Fix4-Resume.zip` с требованиями, не совпадает с `B21_BUILD_SOURCE.zip` и не является готовым EXE или подтверждённой Windows-сборкой. Snapshot содержит исходный код текущего рабочего дерева, включая незакоммиченные исправления, принятые в этом сеансе.

## Состав и исключения

Включены текущие Desktop frontend/backend, shared `web_app.py` runtime/API, Windows build script и зависимости сборки, исходные Blender integration scripts, vendor licenses и инструкция. Удалённые standalone launchers, экспериментальный `/desktop-b1/` UI и legacy `web_ui.html`/`web/` assets в архив не попадают. Добавлен `FIX4_SOURCE_MANIFEST.json` с относительными путями, размерами и SHA-256 каждого файла payload; builder `windows_app/tests/build_fix4_source.py` также генерирует sidecar SHA-256 рядом с ZIP.

В архив намеренно не входят Git-метаданные, runtime/user data, история и рабочие папки, настройки/ключи/ledger, requirements archive, EXE/DLL, Python окружения, модели/GGUF/mmproj/safetensors, Blender application, KoboldCpp, локальный словарь данных и результаты тестов/скриншоты. Код опционального словаря присутствует; словарь не устанавливается автоматически. Внешние API и платные вызовы не выполнялись.

## Воспроизводимая Windows-сборка

1. Сначала проверьте SHA-256 архива по сопровождающему файлу `FIX4_BUILD_SOURCE.zip.sha256` вне ZIP.
2. Извлеките содержимое в новую отдельную папку на тестовой Windows-машине, не поверх `D:\AI`, существующей установки или пользовательского `B2_DATA`.
3. В PowerShell запустите из каталога исходников:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\windows_app\build\build_windows.ps1
   ```

4. Сценарий использует отдельные каталоги `.b21-build-env`, `.b21-build-work` и `b21-build-output` внутри распакованной папки. Имена и runtime data version `B2.1` оставлены в текущем build script; они не означают, что этот архив является B2.1 source archive. Сценарий ставит только зависимости сборки в приватное Python 3.11 окружение (либо в bootstrap подкаталог) и готовит PyInstaller onedir; он не скачивает модели/Blender/KoboldCpp и не меняет глобальный Python или `D:\AI`.
5. Для проверки EXE копируйте всю папку `Ai-lokai` из `b21-build-output\<run-id>` в новую тестовую папку. Нужны установленный WebView2 Runtime и локальный совместимый KoboldCpp только для последующего локального smoke; не включайте облачный Arena и не используйте пользовательские данные. При первом запуске Desktop может создать или мигрировать профиль в `%LOCALAPPDATA%\Ai-lokai\B2.1\data`; выполняйте проверку в отдельном Windows-профиле или после резервного копирования данных.

Сценарий требует доступа к интернету для build toolchain/dependencies, но не для модели или данных чата. Перед запуском сверьте PowerShell/build output на Windows; исходный `build_windows.ps1` не выполнялся в этой Linux-среде. Linux import/ZIP smoke, synthetic Chromium и тесты не доказывают успешный PyInstaller build, запуск EXE, Credential Manager, WebView2, реальный KoboldCpp/GGUF или Blender.

## Ограничения текущего snapshot

Сборка #4 не объявляется принятой для Windows. Не включены пользовательские данные и модели; не гарантируются OS sandbox, произвольные executable plugins, provider-side hard USD cap или реальное Blender rendering. Фактическое Windows/WebView2 acceptance остаётся отдельным шагом.