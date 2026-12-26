# Auxiliary scripts

These utilities are not built-in agent modules and are not loaded automatically by Desktop.

- `diagnostics/DIAGNOSE_CONTINUATION.bat` — manually checks local-model response continuation; runs a synthetic test from `tests/diagnose_continuation.py`.
- `diagnostics/cache_test.py` — sends manual requests to a compatible local API for an approximate prefix-cache check. Response time alone does not prove that caching is working.
- `models/DOWNLOAD_MISTRAL_SMALL_24B.bat` — manually downloads the specified GGUF model into the repository's `models/` folder; the model file is not part of the distribution.

The official application entry points remain in the repository root: `0_INSTALL_ALL.bat` and `B2_START.bat`. Image-generation and YOLO auto-labeling scripts have been removed from the current tree.
