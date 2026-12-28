# Local voice in Desktop

Desktop provides local STT/TTS features through the API of a compatible KoboldCpp build. They are optional and require support in the server build plus compatible voice models. Old instructions for choosing models through the CLI/picker apply to retired launch paths and are no longer current.

## Prepare

1. Use a trusted local KoboldCpp instance. Its API must be available over loopback; the test B2 preview uses `http://127.0.0.1:5001/v1` as the base address.
2. Use your KoboldCpp build's documentation to install/prepare the STT and/or TTS models it supports. Russian speech recognition requires a compatible multilingual model. Desktop does not download or install voice models and does not change the external server's settings.
3. Start or restart KoboldCpp in a way that supports its voice models. In Desktop, open **Voice** and select **Check again**. Status checks only local capabilities/version and the voice list; it does not send a user recording.
4. For STT, start recording, grant microphone access to the browser/WebView2, review the recognized text, and optionally insert it into the draft. For TTS, enter text or insert the latest response, then start synthesis. Text is not sent to chat automatically.

## Limitations and safeguards

- Recording happens in the browser/WebView2; conversion is local to 16 kHz WAV. Maximum recording length is 2 minutes and 8 MiB WAV. STT/TTS text is limited to 8,000 characters, and audio responses are limited to 32 MiB.
- Audio and synthesis text are sent only to the local KoboldCpp loopback endpoint. Redirects are blocked, and the system HTTP proxy is not used for voice requests. No cloud speech service is called.
- Voice actions are blocked while another agent operation is active. Recording/recognition does not change chat history; inserting the result is a separate user action.
- Results depend on the KoboldCpp version, loaded voice models, and language support. If an endpoint does not report capabilities, status may be indeterminate; verify actual support manually.
- Microphone permissions, input/output devices, and WebView2 must be verified on the target Windows computer. Tests are synthetic and do not verify a real microphone or specific models.

Desktop uses `/api/voice/status`, `/api/voice/transcribe`, and `/api/voice/speech`. Do not put voice models in the legacy `voice_models.conf` or run retired `3_ONE_CLICK_ALL.bat`/picker instructions.
