# Desktop: local web preview and API

This guide covers the current Desktop B1, not the retired standalone web UI. To run a separate preview, use `B2_START.bat` in a clean folder outside `D:\AI` and its subfolders; the interface is served at **`/desktop/`** on loopback port 18765. See [B2_README_EN.md](B2_README_EN.md) for preparing a test copy. The Windows EXE is covered by [B21_BUILD_EN.md](B21_BUILD_EN.md).

## Model connection and data

- The local provider is a compatible KoboldCpp instance on loopback, defaulting to `127.0.0.1:5001/v1`. You can check the local connection in Settings. On the **Local models** page, you can select an existing GGUF folder, scan it, view a memory plan, and explicitly start an installed KoboldCpp executable. Desktop does not download models or binaries.
- If a server already responds or the port is occupied, Desktop does not start a second instance. Stopping is available only for a direct child process started by the current app and still controlled by its `Popen` handle. External processes are not terminated.
- History is stored per chat; each chat has its own workspace. The B2 preview uses a separate `B2_DATA` and does not automatically import old user data.
- Chat supports Markdown, model reasoning/events, tools, cancellation, readiness checks, and local logs. Response details and available fields depend on the server and model; missing usage/cost values are not calculated.

## Files, images, and confirmations

- Desktop B1 accepts uploads through the protected B1 API. The server normalizes paths and filenames; saved files are associated with the active chat. Limits are 20 files per upload, 25 MiB per file, and 100 MiB per batch. PNG/JPEG/WebP/GIF files may be sent as vision attachments—up to 10 images, 12 MiB each, and 40 MiB total—if the selected model/provider supports them.
- Uploading a file does not make it safe. Before running a tool or command, read the request and confirmation text. Permissions, deny rules, and cancellation are enforced by the shared Python core.
- The application is not an OS sandbox. Allowed commands and Blender Python can access files with the user's permissions; do not expose the server publicly.

## Voice, Blender, and Arena

- The Voice page checks local KoboldCpp STT/TTS endpoints. Audio is not sent to a cloud speech service; compatible features and models depend on the installed KoboldCpp build. See [VOICE_SETUP_EN.md](VOICE_SETUP_EN.md).
- Blender is available through its Desktop section when the component is installed and an existing `blender.exe` is selected. Starting/stopping actions requires confirmation; Blender is not isolated from the filesystem. See [BLENDER_SETUP_EN.md](BLENDER_SETUP_EN.md).
- Arena is configured separately, disabled by default, and uses an external HTTPS API. Explicit consent is required before data transfer and possible charges. The Windows key is stored in Credential Manager; the local budget is not a guaranteed provider spending cap. See [ARENA_API_EN.md](ARENA_API_EN.md).

## Routes

The main user interface is `/desktop/`. It uses `/api/b1`, `/api/b1-upload`, and the required voice endpoints `/api/voice/status`, `/api/voice/transcribe`, and `/api/voice/speech`. Retired legacy-chat routes—including the root page, experimental `/desktop-b1/`, `/api/state`, and `/api/upload`—are not part of the current API. The server accepts requests only from the local browser and checks CSRF/Origin for actions.

Synthetic tests do not replace verification on the target Windows machine with real KoboldCpp, a model, a microphone, and Blender.
