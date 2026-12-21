# Проверка Desktop на Windows

Эта инструкция заменяет ранний B1 checklist, который ссылался на удалённые CLI/picker, `tests/ui_permission_race.js` и legacy browser UI. Cleanup проверен в Linux; Windows/WebView2 и реальный KoboldCpp/Blender здесь не запускались. Выполняйте проверки в отдельной копии, не поверх `D:\AI` и не в каталоге с ценными данными. Не вызывайте платный Arena endpoint.

## 1. Локальные автоматические проверки

Из корня копии в PowerShell:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
python -m unittest discover -s tests -q
python -m unittest discover -s windows_app/tests -q
node --check windows_app/frontend/app.js
node --check windows_app/frontend/services/desktop-live.js
```

Для проверки необязательного Blender без Blender-файлов:

```powershell
python -m unittest discover -s tests -p 'test_b1_blender_optional.py' -v
```

Это проверяет код и синтетические fixtures, не установленный Blender и не WebView2.

## 2. Изолированные Chromium-проверки

Нужны Node.js, `playwright-core` и Chromium/Chrome. Установите пакет отдельно от копии приложения, например:

```powershell
npm install --prefix C:\desktop-test playwright-core
$env:NODE_PATH='C:\desktop-test\node_modules'
$env:CHROMIUM_PATH='C:\Program Files\Google\Chrome\Application\chrome.exe'
```

Синтетические прогоны изолируют копию программы и используют fake loopback provider; не запускают настоящий KoboldCpp, модель или платный API:

```powershell
python windows_app/tests/run_live_e2e.py
python windows_app/tests/run_b2_local_e2e.py
python windows_app/tests/run_b21_settings_e2e.py
python windows_app/tests/run_migration_browser_e2e.py
```

Запускайте по одному. E2E-скриптам нужны их loopback-порты (включая 5001, 5002 и 18765); до запуска убедитесь, что они свободны. Это Linux/Chromium-подобные синтетические проверки, не доказательство Windows WebView2-поведения.

## 3. Preview B2 на отдельной Windows-копии

Создайте чистую папку, например `D:\AI_B2`, вне `D:\AI` и всех его подпапок; не копируйте в неё старые чаты, ключи или права. Запустите `B2_START.bat`, который использует Python рядом с копией либо существующий `D:\AI\python\python.exe`, и откройте `/desktop/` на loopback-порту 18765. B2 пишет тестовые данные только в свою `B2_DATA`. Он подключается к уже работающему локальному KoboldCpp и не скачивает/запускает модельный сервер. Не запускайте его поверх пользовательских данных.

Для обычной установки корневой `0_INSTALL_ALL.bat` по умолчанию выбирает `D:\AI_B2` и блокирует `D:\AI` с подпапками до создания папки; перед заменой файлов всё равно проверьте содержимое целевого каталога и сохраните резервную копию. BAT-файлы должны сохранять CRLF. Установщик загружает свой комплект KoboldCpp/GGUF, а B2 preview сам по себе ничего не скачивает.

## 4. Приёмка Windows/WebView2 и внешних программ

На отдельной тестовой Windows-системе проверьте установленную сборку по [B2.1 build guide](../docs/guides/B21_BUILD_RU.md): окно и закрытие EXE без неожиданного браузера/терминала, `/desktop/`, сохранение профиля и данных, обновление/миграцию, локальные события, отмену и разрешения. Для локальной модели используйте существующие доверенные KoboldCpp/GGUF и только отдельный тестовый чат. Не повторяйте отправку при неопределённом результате, пока вручную не проверите состояние.

Blender проверяйте только с копией тестовой сцены и явными подтверждениями; отсутствие Blender не должно мешать основному Desktop. Desktop Arena выключена по умолчанию; не отправляйте платные запросы. Для Windows Credential Manager достаточно проверить статус/сохранение и удаление тестового ключа без раскрытия секрета в логах.

Запишите версии Windows, Python, WebView2, KoboldCpp, модели и Blender, команды и результаты. Убирайте из журналов ключи и данные пользовательских чатов. Успех синтетических unit/E2E не заменяет реальную проверку целевого EXE и Windows/WebView2.
