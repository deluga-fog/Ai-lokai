# AI-lokai

AI-lokai is a local Windows desktop assistant for GGUF models through KoboldCpp. It offers Chat and Agent modes, built-in tools with permission checks, Blender support, and an experimental interface for local voice endpoints. Voice operation has not yet been verified on target devices. Arena is a separate, opt-in provider.

## How it works

The Desktop interface talks to a Python backend on the local computer. The backend sends requests to a compatible KoboldCpp model or, when the user explicitly enables it, to Arena. Settings includes a Russian/English language selector (Russian is the default). In Chat mode, tools are disabled. In Agent mode, only enabled and permitted modules are available. Application controls are not an operating-system sandbox.

## Modules

- **Code and files:** commands, writing files in a chat workspace, and running tests.
- **Web and search:** search, page retrieval, and limited file downloads.
- **Vision:** analyze input images with a compatible local model; **image generation is not included**.
- **Blender:** inspect scenes, use the Python API, and render; Blender is installed separately.
- **Voice (experimental):** interface for local KoboldCpp STT/TTS endpoints when supported by the installed build. Microphone, recognition, speech, and audio-device operation still need verification on target systems.
- **Models and providers:** scan existing GGUF files and start an installed KoboldCpp instance; Arena is a separate cloud provider.

YOLO object auto-labeling is not part of this project. Blender rendering and input-image analysis are separate features, not image generators.

## Documentation and repository layout

- [English documentation index](docs/README.md) — user guides for B2, B2.1, models, Arena, voice, and Blender.
- [Russian README](README_RU.md) and [Russian documentation index](docs/README_RU.md).
- [Desktop frontend notes](windows_app/README.md), [maintenance scripts](scripts/README.md), and [source archives](artifacts/README.md).

License: [MIT](LICENSE).
