# B2: test Desktop in a separate folder

This is a browser preview of the current Desktop B1, not a Windows EXE. Run it only from a separate copy outside `D:\AI` and its subfolders. Tests use synthetic models and loopback services; real Windows, KoboldCpp, GGUF files, and hardware must be checked separately.

## Prepare and start

1. Create a separate folder, for example `D:\AI_B2`, outside `D:\AI`. Do not copy old chats, settings, or permissions into it. Extract the B2 source archive so that `B2_START.bat` is in the folder.
2. Python 3.10 or later is required, either beside the copy as `python\python.exe` or at `D:\AI\python\python.exe`. If you run the `0_INSTALL_ALL.bat` installer, its safe default is `D:\AI_B2`; it also installs portable Python and the selected KoboldCpp/GGUF files.
3. Run `B2_START.bat`. Desktop opens at **http://127.0.0.1:18765/desktop/**. If the browser tab does not appear, open the address manually. If the port is occupied, startup fails rather than choosing another port.

B2 keeps local data in `B2_DATA` beside the copy: chats, workspaces, permissions, settings, and the local ledger. Do not replace this folder with a symlink/junction. User history and data from an old installation are neither imported nor deleted automatically.

## Local model

- By default, Desktop uses the local KoboldCpp API at `127.0.0.1:5001`. If you already have a server, verify that it is a trusted local KoboldCpp instance, not a proxy or paid service.
- On the **Local models** page, choose an existing GGUF folder, scan it, and optionally estimate memory placement. Desktop does not download or install models.
- A model can start only after an explicit action: select an installed GGUF and an existing `koboldcpp.exe`, review the options, and confirm. A second server will not start if the port is occupied or the local API already responds. Desktop can stop only a direct child process started and owned by the current application instance; an external KoboldCpp process is not stopped.
- Memory/format estimates do not guarantee that a GGUF is intact, compatible with KoboldCpp, or will load successfully. Start with a short safe request and check the server log.

## Desktop Arena

Arena is a separate cloud provider and is disabled by default. It can be configured under **Cloud models**; explicit consent to data transfer and possible paid requests is required before enabling it. On Windows, the key is stored in Windows Credential Manager for the current user, not in JSON settings or the ledger. The secret is not returned to the interface, but the store does not isolate it from other code running as the same user. Local budget reservations are not guaranteed spending limits; configure a hard limit in the Arena account portal. Secure connection is unavailable on systems without Windows Credential Manager.

## What to verify

- Open a new chat, send a short question, and check streaming, Markdown, and history after a reload.
- Check readiness before sending, cancellation of an active request, the events/resources panel, and local logs.
- Use only safe test files for attachments. Before a command, file change, or Blender action, carefully review the request and confirmation. A workspace organizes files; it is not an OS sandbox.
- Voice STT/TTS works only through compatible local KoboldCpp endpoints; voice models must be prepared separately. Blender also requires an existing Blender installation and separate confirmations.
- The old root chat, experimental `/desktop-b1/`, `/api/state`, `/api/upload`, and legacy `web/` UI are retired. Desktop loads from `/desktop/`; B1 API, uploads, events, cancellation, permissions, readiness, resources, logs, and local voice endpoints remain available.

Stop any active operation, then press Ctrl+C in the launcher window. Closing Desktop must not terminate an external KoboldCpp process; an application-owned child process is managed by its lifecycle.

## Contents of the test copy

The archive contains the B2 launcher, shared agent/runtime, GGUF catalog and planner, `web_app.py`, `windows_app/backend/`, `windows_app/frontend/`, and licenses. It does not include user data, models, KoboldCpp executables, Python, or Blender. To create a test archive from the source tree, run this from the repository root:

```bat
python windows_app/tests/build_b2_test_archive.py
```

The test ZIP is stored at [`../../artifacts/archives/B2_DESKTOP_TEST.zip`](../../artifacts/archives/B2_DESKTOP_TEST.zip). Running the builder again updates this artifact.
