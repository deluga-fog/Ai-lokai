# AI-lokai Desktop · Stage A prototype

This is an interactive **demo** interface for review. It is not connected to the agent core, computer files, models, Blender, or APIs; it does not run commands or send paid requests. All sample chats, files, models, changes, and tasks are fictional. Real resource and cost values are not presented as zero.

## Preview

From the repository root, with Python available for development:

```text
python -m http.server 8080 --directory windows_app/frontend --bind 127.0.0.1
```

Open `http://127.0.0.1:8080/`. This is only a preview server, not part of the future application. Use it locally and do not expose it to an external network. No network services or model are required. `prototype/` is the source for an earlier iteration; the current Stage A interface is in `frontend/`.

## What you can review

- Navigation, the demo conversation, grouped activity, and a sample permission request.
- Search in the demo chat, edit a demo message (which removes later sample messages), copy, the composer, attachment list, drag-and-drop, and image paste. Files are not uploaded or read.
- Collapse panels; resize them with the mouse or keyboard arrows while the divider is focused. The right panel contains sample files, changes, tasks, and previews.
- Interface language (Russian/English), zoom, text size, code wrapping, Enter behavior, and reduced motion. Russian is the default language. Layout settings, drafts, and selected demo-module states are saved in the browser's **localStorage**. Do not enter API keys, passwords, or sensitive data in the demo chat. Demo messages and other wizard selections are not saved after reload. Use Settings for a full reset of settings and demo modules.
- The nine screens of the introductory wizard. Import, hardware scans, and all model settings are **non-functional**.

Standard and advanced modes differ only in the context-panel label; they are not real access policies. Full-screen behavior depends on browser permissions. The resource panel is adaptively hidden at smaller window sizes.

## Tests

```text
python -m unittest discover -s windows_app/tests -p "test_*.py"
node --check windows_app/frontend/app.js
```

Functional tests require a local Chromium/Chrome installation and `playwright-core`; these test dependencies are not required by the interface. Start the server using the instructions above, then run the following in PowerShell (set the browser path to your installation):

```powershell
npm install --prefix windows_app/.cache --no-save --no-package-lock playwright-core@1.56.1
$env:NODE_PATH = (Resolve-Path windows_app/.cache/node_modules).Path
$env:CHROMIUM_PATH = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$env:DESKTOP_TEST_URL = 'http://127.0.0.1:8080'
node windows_app/tests/browser_desktop.cjs
node windows_app/tests/browser_acceptance.cjs
node windows_app/tests/capture_previews.cjs --check
```

The tests run headless Chromium. You can set the path to `msedge.exe` for standard Edge, but that is not the same as testing PyWebView/WebView2 inside the application. The current Linux environment used a temporary `@sparticuz/chromium` package and its libraries. Screenshots are in `previews/`. `--check` compares exact PNG pixels against those reference images and requires the same browser, OS, and fonts; environment differences also cause a mismatch. The current Linux setup used Chromium 141 through `@sparticuz/chromium` 141.0.0.

## What is not implemented

Real response streaming, regeneration, editing real history, real attachments/files, a real file tree, a real diff, task management, model and hardware settings, Blender, APIs, costs, and limits are not connected. Demo timers do not run models, processes, or commands. Stream interruption and retry are illustrations only; automatic retries are not performed.

Markdown rendering uses local Marked 18.4.2 and DOMPurify 3.5.1; syntax highlighting uses highlight.js 11.13.0 (Python, JavaScript, JSON, Bash, XML, CSS, and SQL). Standard Markdown/GFM, lists, tables, and code blocks are supported. HTML is displayed as text, images are not loaded, and links are shown as text without navigation. Math and interactive Markdown are unsupported. These are intentional safety limitations, not full compatibility with every Markdown extension. Source and licenses are in `vendor-src/` and `vendor-licenses/`; `frontend/vendor/markdown.js` runs offline without a CDN. To update, install exact dependency versions and esbuild 0.25.12 into a temporary folder and rebuild:

```text
NODE_PATH=windows_app/.cache/node_modules windows_app/.cache/node_modules/.bin/esbuild windows_app/vendor-src/markdown.js --bundle --format=esm --minify --legal-comments=none --outfile=windows_app/frontend/vendor/markdown.js
```

After an update, repeat security and test checks.

The Windows application, PyWebView, WebView2, EXE, installer, and notification system are not implemented or verified in this prototype. Do not use paid APIs until financial safeguards have been reviewed separately.

[Architecture and plan](ARCHITECTURE_RU.md) · [Module design](MODULES_RU.md) · [Stage A audit](AUDIT_STAGE_A_RU.md) · [B1 progress](B1_PROGRESS_RU.md). These developer-only references remain in Russian.

## Module prototype

The wizard and **Modules** section show profile/component selection and a partial menu preview. This does not check whether anything is installed: selections are saved in browser localStorage, download size is unknown, and nothing is downloaded or removed. The rationale for future boundaries, safety, and dependency management is in [MODULES_RU.md](MODULES_RU.md), which remains a developer reference in Russian. Image generation has been removed from the agent and is not offered in the demo catalog; YOLO auto-labeling is not part of the project.

The demo manager can separately toggle three states, activation for two sample projects, and a conditional permission. These choices do not affect real files, tools, or permissions. Dependency-isolation and future PyInstaller requirements are described in the developer reference.

## Main Desktop with the B1 test core

The approved `frontend/` shell can also run a real agent cycle through the local `BackendAdapter`. In this mode, only chat is connected; the other screens remain explicitly marked as demos. This is browser mode, not a WebView2/EXE build. For safe testing, use a **separate project copy** without user data. No real model or paid API is needed.

In the first PowerShell window, from the copy's root folder, run:

```powershell
python windows_app/tests/fake_provider.py --port 5012
```

In a second window, from the same folder, run:

```powershell
$env:AI_DESKTOP_B1='1'
$env:AI_WORK_MODE='chat'
$env:LLM_BASE_URL='http://127.0.0.1:5012/v1'
$env:AI_DATA_DIR=Join-Path $env:TEMP 'AI-lokai-B1-test'
$env:AI_WEB_NO_BROWSER='1'
python web_app.py
```

Open the printed `http://127.0.0.1:.../desktop/` address. To launch the browser automatically, remove `AI_WEB_NO_BROWSER`. The test provider returns a synthetic response for any message; `main_simple` streams a response in pieces, `cancel` tests cancellation, and `permission` shows a permission request (choose **Deny**). It does not access the internet and is not a model. Press Ctrl+C in both windows to stop the servers. `AI_DESKTOP_B1` is disabled by default; the old standard Web UI and standalone demo mode remain available.

For automated end-to-end testing, see `tests/run_live_e2e.py` and the [Windows check guide](B1_WINDOWS_CHECK_RU.md), which remains in Russian. Exactly-once behavior after an unexpected restart is not guaranteed; if an outcome is unknown, verify it before retrying. Other unfinished B1 requirements are listed in [B1_PROGRESS_RU.md](B1_PROGRESS_RU.md), also in Russian.
