AI-lokai Desktop — quick reference for the source package

The current user interface is Desktop B1: the B2 browser preview and the Windows desktop shell. The application connects to a compatible local KoboldCpp API or a separately enabled Arena provider. Image generation and YOLO auto-labeling are not included in the current feature set.

Start the browser preview:
1. Prepare a separate folder outside D:\AI and its subfolders (for example, D:\AI_B2).
2. Extract the B2 source archive so that B2_START.bat and the other source files are together.
3. Run B2_START.bat and open http://127.0.0.1:18765/desktop/.

Desktop does not download models or Blender. Arena requires separate consent and may incur charges.

Main documentation:
- ../../README.md — product overview and repository layout;
- B2_README_EN.md — browser preview and safe test copy;
- B21_BUILD_EN.md — Windows Desktop build;
- MODEL_CATALOG_EN.md — local GGUF models and vision projectors;
- VOICE_SETUP_EN.md — local STT/TTS endpoints;
- BLENDER_SETUP_EN.md — Blender integration;
- ARENA_API_EN.md — Arena cloud provider.

The official application entry points are the root-level 0_INSTALL_ALL.bat and B2_START.bat. Auxiliary and diagnostic scripts are listed in ../../scripts/README.md; source archives are documented in ../../artifacts/README.md.
