# Local model catalog

Desktop shows reference descriptions for recognized GGUF files by filename on the **Local models** page. The catalog scans a selected existing folder; the app does not download models. Image support means only analyzing input images with a compatible vision model and `mmproj`; AI-lokai does not generate photographs or provide YOLO auto-labeling.

## 💬 Language GGUF models — Desktop “Local models”

| File | Menu description |
|---|---|
| `Huihui-Qwen3-8B-abliterated-v2.Q4_K_M.gguf` — about 4.9 GB | Lightweight Qwen3 8B for chat and Russian. The abliterated tuning usually reduces refusals. It is not guaranteed to fit entirely in VRAM: Desktop estimates memory and placement options, but actual loading must be checked on the target system. |
| `dolphin-2.9.3-mistral-nemo-12b.Q4_K_M.gguf` — about 7.3 GB | Dolphin based on Mistral Nemo 12B, an uncensored tune for chat and role-play. Advertised context is up to 128K; practical context is limited by available memory. |
| `Qwen3.8-27B-Abliterated.Q5_K_M.gguf` — about 17 GB after full download | Larger abliterated model for complex text tasks; advertised context is up to 262K. A fixed 15–20 GPU-layer count is not prescribed: a safe count depends on actually available VRAM, RAM, and selected context. The original screenshot showed a 0 KB file, so an empty file is excluded. Once the download completes and its size is nonzero, the model should appear automatically. |
| `Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M.gguf` — about 14 GB | General-purpose instruct model for code, reasoning, and everyday questions. The supplied description reports refusals for NSFW prompts. Heavier than the 8B/12B models. |
| `Qwen3-30B-A3B-Instruct-2507-Q4_K_M.gguf` — about 18 GB | MoE model: 30B total parameters, about 3B active per token; aimed at instruct/SFW tasks and may refuse NSFW prompts. A3B does not mean that only 3B of weights are loaded. |
| `Qwen3VL-4B-Instruct-Q4_K_M.gguf` — about 2.4 GB | Compact vision-language model for chat and image analysis; the supplied description marks it as censored. |

### Companion files

`mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf` is a vision projector, not a standalone chat model. Desktop lists projectors separately and matches them by normalized filename. Explicit launch settings can attach a matching `mmproj`; the memory plan includes its size. A filename match does not guarantee compatibility with a particular KoboldCpp build.

`mmproj-Qwen3.8-27B-ABLITERATED-F16.gguf` is a vision projector for the Qwen3.8-27B-Abliterated family. Put it beside the main GGUF in the selected model folder. Desktop matches base filenames and, when a projector is found, shows the `mmproj` option for explicit launch. The planner includes its size. A KoboldCpp build that supports vision for Qwen3.8 is required. A matching filename alone does not guarantee compatibility across builds. If KoboldCpp reports an `mmproj` error, check the projector from the same model card; the [prithivMLmods model card](https://huggingface.co/prithivMLmods/Qwen3.8-27B-abliterated-GGUF) lists `Qwen3.8-27B-abliterated.mmproj-f16.gguf`.

Names, sizes, preferred styles, and behavior estimates come from an earlier model list and may not match the files currently on disk. Advertised maximum context sizes are not recommendations to run at those limits; Desktop's memory plan is an estimate, not a guarantee that a model will start.
