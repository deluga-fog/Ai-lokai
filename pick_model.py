# -*- coding: utf-8 -*-
"""Shared GGUF metadata, projector matching and memory planning used by Desktop.

Interactive model selection and standalone server-launch workflows are retired.
"""
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

# Windows embeddable Python can omit the script directory from sys.path.
# Load only modules beside this entry point, regardless of the current folder.
_PROJECT_DIR = str(Path(__file__).resolve().parent)
if _PROJECT_DIR not in sys.path:
    sys.path.insert(0, _PROJECT_DIR)

from runtime_paths import RuntimePaths

ROOT = Path(__file__).resolve().parent
RUNTIME_PATHS = RuntimePaths.plan(ROOT)
MODELS = RUNTIME_PATHS.models
LAST = RUNTIME_PATHS.legacy_file("last_model.txt")
VISION_FILE = RUNTIME_PATHS.legacy_file("vision_mode.txt")
KV_KB_PER_TOKEN = 76  # fallback, если не удалось прочитать метаданные GGUF
CTX_MIN, CTX_MAX, CTX_STEP = 512, 32768, 256
# KoboldCpp запускается с --quantkv 1: KV-кэш хранится примерно в 8 бит на элемент.
KV_Q8_BYTES_PER_ELEMENT = 34 / 32


def ctx_gb(tokens: int, kb_per_token: float = KV_KB_PER_TOKEN) -> float:
    return tokens * kb_per_token / 1024 / 1024


def parse_context(text: str, kb_per_token: float = KV_KB_PER_TOKEN) -> int:
    """Принимает токены (8192) или гигабайты под контекст (1.5G, 2гб). Возвращает токены."""
    t = text.strip().lower().replace(",", ".")
    if not t:
        return 8192
    if t.endswith(("gb", "гб", "g")):
        gb = float(t.rstrip("gbгб").strip())
        tokens = int(gb * 1024 * 1024 / kb_per_token)
    else:
        tokens = int(t)
    tokens = ((tokens + CTX_STEP // 2) // CTX_STEP) * CTX_STEP  # до ближайших 256
    if not CTX_MIN <= tokens <= CTX_MAX:
        raise ValueError(f"контекст должен быть от {CTX_MIN} до {CTX_MAX} токенов")
    return tokens


def is_mmproj_file(name: str) -> bool:
    """Recognizes both mmproj-Qwen...gguf and Qwen...mmproj-f16.gguf naming styles."""
    return bool(re.search(r"(^|[._-])mmproj(?=$|[._-])", str(name), re.IGNORECASE))


def model_description(model: Path) -> str:
    """Short Russian model description used by the Desktop local catalog."""
    name = model.name.lower()
    if "dolphin" in name and "mistral-nemo" in name:
        return ("Dolphin / Mistral Nemo 12B Q4_K_M: uncensored-tune для чата и roleplay; заявлен контекст до 128K. "
                "Больше и обычно содержательнее 8B, но требует больше памяти; проверяй факты.")
    if "huihui" in name and "qwen3" in name and "8b" in name:
        return ("Qwen3 8B abliterated Q4_K_M: лёгкий чат, русский язык и промты; настройка снижает число отказов, "
                "но не гарантирует их отсутствие. GPU-размещение выбирается по реально свободной VRAM.")
    if "mistral-small" in name and "24b" in name:
        return ("Стандартная Mistral Small 3.2 24B Instruct: код, рассуждения и обычные вопросы. "
                "Может отказывать на NSFW; заметно тяжелее 8B/12B.")
    if "27b" in name and "abliterated" in name:
        vision = (" Парный mmproj-Qwen3.8-27B-ABLITERATED-F16.gguf подключается при включённом зрении, "
                  "если лежит в models рядом с этой моделью; тогда доступны изображения.") if "qwen3.8" in name else ""
        return ("Qwen 27.8B abliterated Q5_K_M: крупная модель для сложного чата и промтов; заявлен контекст 262K. "
                "Авторасчёт читает block_count, размеры слоёв и KV-кэш из GGUF; полный контекст обычно непрактичен."
                + vision)
    if "qwen3-30b-a3b" in name:
        return ("Qwen3 30B-A3B Instruct: MoE, около 3B активны на токен из 30B суммарно; для кода/рассуждений и SFW. "
                "Стандартная instruct-настройка может отказывать на NSFW; все веса всё равно занимают много памяти.")
    if "qwen3vl" in name and "4b" in name:
        return ("Qwen3-VL 4B Instruct: компактная vision-модель для чата и анализа/описания изображений; может отказывать на NSFW. "
                "Парный mmproj подключается при включённом зрении, если файл найден и не пустой.")
    if "abliterated" in name:
        return "Instruct/chat-модель с abliterated-настройкой; может реже отказывать, но не гарантирует точность."
    return "Языковая GGUF-модель для локального чата; качество и скорость зависят от размера и квантизации."


def base_key(name: str) -> str:
    """Qwen3VL-4B-Instruct-Q4_K_M.gguf -> Qwen3VL-4B-Instruct; also accepts .Q5_K_M."""
    stem = Path(name).name
    if stem.lower().endswith(".gguf"):
        stem = stem[:-5]
    stem = re.sub(r"^mmproj[-_ ]*", "", stem, flags=re.IGNORECASE)
    stem = re.sub(r"[._-]mmproj(?=[._-]|$)", "", stem, flags=re.IGNORECASE)
    return re.split(r"[-._](?:I?Q\d|F16|BF16|F32)", stem, maxsplit=1, flags=re.IGNORECASE)[0]


def _mmproj_key(name: str) -> str:
    """Normalize quant separators/case so model and projector basenames match exactly."""
    return re.sub(r"[^a-z0-9]+", "", base_key(name).lower())

VISION_ENABLED = True  # настройка текущего запуска; применяется ко всем моделям с mmproj


def load_vision_enabled() -> bool:
    try:
        return VISION_FILE.read_text(encoding="ascii", errors="ignore").strip() != "0"
    except OSError:
        return True

# Restore the saved vision preference for shared library callers.
VISION_ENABLED = load_vision_enabled()


def save_vision_enabled(enabled: bool) -> None:
    try:
        VISION_FILE.write_text("1" if enabled else "0", encoding="ascii")
    except OSError:
        pass


def find_mmproj(model: Path, respect_setting: bool = True, *, models_directory: Path | None = None):
    if respect_setting and not VISION_ENABLED:
        return None
    key = _mmproj_key(model.name)
    if not key:
        return None
    directory = Path(models_directory) if models_directory is not None else MODELS
    try:
        candidates = sorted(
            p for p in directory.iterdir()
            if is_mmproj_file(p.name) and p.suffix.lower() == ".gguf"
            and p.is_file() and p.stat().st_size > 0
        )
    except OSError:
        return None
    for p in candidates:
        if _mmproj_key(p.name) == key:
            return p
    return None


def is_big(model: Path) -> bool:
    """7B и крупнее: на 6 ГБ VRAM почти впритык, контекст лучше держать маленьким."""
    return bool(re.search(r"(?<![0-9])([7-9]|[1-9][0-9])B", model.name))

# ---- большие модели: часть слоёв в видеопамяти, остальное в RAM ----
VRAM_RESERVE_GB = 1.0   # базовый запас: compute-буферы, logits, CUDA/Vulkan
RAM_RESERVE_GB = 3.0    # Windows и приложения
DDR3_GBPS = 12.0        # эффективная пропускная способность RAM (оценка для DDR3 двухканал)
RAM_EFFICIENCY = 0.25   # калибровка по замеру: Qwen3-8B частично в RAM дала ~2 ток/с, а пределы - 8.4


def vram_reserve_gb(model: Path) -> float:
    """Запас под compute/logits-буферы; KV посчитан отдельно, mmproj живёт в RAM."""
    reserve = VRAM_RESERVE_GB
    try:
        if model.stat().st_size / 1024 ** 3 >= 12:
            reserve += 0.5
    except OSError:
        pass
    return reserve

# ---- чтение GGUF: число слоёв, размеры тензоров и параметры KV-кэша ----
# Для Windows-скрипт не требует пакета gguf: заголовок читается стандартным struct.
_GGUF_SCALAR = {
    0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2),
    4: ("<I", 4), 5: ("<i", 4), 6: ("<f", 4), 7: ("<?", 1),
    10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8),
}
# ggml type -> (элементов в блоке, байт в блоке)
_GGML_TYPES = {
    0: (1, 4), 1: (1, 2), 2: (32, 18), 3: (32, 20), 6: (32, 22),
    7: (32, 24), 8: (32, 34), 9: (32, 36), 10: (256, 84),
    11: (256, 110), 12: (256, 144), 13: (256, 176), 14: (256, 210),
    15: (256, 292), 16: (256, 66), 17: (256, 74), 18: (256, 98),
    19: (256, 50), 20: (32, 18), 21: (256, 110), 22: (256, 82),
    23: (256, 136), 24: (1, 1), 25: (1, 2), 26: (1, 4),
    27: (1, 8), 28: (1, 8), 29: (256, 56), 30: (1, 2),
    34: (256, 54), 35: (256, 66),
}
_GGUF_INFO_CACHE = {}


class _GGUFReader:
    def __init__(self, file_obj):
        self.f = file_obj

    def read(self, size: int) -> bytes:
        data = self.f.read(size)
        if len(data) != size:
            raise ValueError("неожиданный конец GGUF")
        return data

    def unpack(self, fmt: str):
        return struct.unpack(fmt, self.read(struct.calcsize(fmt)))[0]

    def u32(self) -> int:
        return self.unpack("<I")

    def u64(self) -> int:
        return self.unpack("<Q")

    def string(self) -> str:
        size = self.u64()
        if size > 256 * 1024 * 1024:
            raise ValueError("слишком длинная строка GGUF")
        return self.read(size).decode("utf-8", errors="replace")

    def skip_string(self) -> None:
        self.f.seek(self.u64(), os.SEEK_CUR)

    def value(self, value_type: int, depth: int = 0):
        if value_type == 8:
            return self.string()
        if value_type == 9:
            if depth > 2:
                raise ValueError("слишком глубокий массив GGUF")
            item_type = self.u32()
            count = self.u64()
            if item_type in _GGUF_SCALAR:
                fmt, size = _GGUF_SCALAR[item_type]
                if count <= 4096:
                    return [self.unpack(fmt) for _ in range(count)]
                self.f.seek(count * size, os.SEEK_CUR)
                return None
            if item_type == 8:
                if count <= 128:
                    return [self.string() for _ in range(count)]
                for _ in range(count):
                    self.skip_string()
                return None
            for _ in range(count):
                self.value(item_type, depth + 1)
            return None
        if value_type in _GGUF_SCALAR:
            return self.unpack(_GGUF_SCALAR[value_type][0])
        raise ValueError(f"неизвестный тип метаданных GGUF: {value_type}")


def _meta_value(meta: dict, arch: str, suffix: str):
    if arch:
        key = f"{arch}.{suffix}"
        if key in meta:
            return meta[key]
    for key, value in meta.items():
        if key.endswith("." + suffix):
            return value
    return None


def _layer_value(value, index: int, default=None):
    if isinstance(value, (list, tuple)):
        return value[index] if index < len(value) else default
    return value if value is not None else default


def _read_gguf_info(path: Path) -> dict:
    """Читает метаданные и таблицу тензоров GGUF; при ошибке используется fallback."""
    with path.open("rb") as f:
        r = _GGUFReader(f)
        if r.read(4) != b"GGUF":
            raise ValueError("это не GGUF")
        version = r.u32()
        if version not in (2, 3):
            raise ValueError(f"неподдерживаемая версия GGUF: {version}")
        tensor_count = r.u64()
        metadata_count = r.u64()
        if tensor_count > 1_000_000 or metadata_count > 100_000:
            raise ValueError("повреждённый заголовок GGUF")
        meta = {}
        for _ in range(metadata_count):
            key = r.string()
            value = r.value(r.u32())
            if value is not None:
                meta[key] = value
        arch = str(meta.get("general.architecture", ""))
        block_count = _meta_value(meta, arch, "block_count")
        if not isinstance(block_count, int) or not 0 < block_count < 10000:
            raise ValueError("в GGUF не найден block_count")
        alignment_value = meta.get("general.alignment", 32)
        alignment_valid = (type(alignment_value) is int
                           and 0 < alignment_value <= 4096
                           and alignment_value & (alignment_value - 1) == 0)
        alignment = int(alignment_value) if alignment_valid else 32
        block_sizes = {}
        tensor_ranges = []
        tensor_total = 0
        max_tensor_end = 0
        output_bytes = 0
        embedding_bytes = 0
        other_bytes = 0
        unknown_types = 0
        invalid_tensors = 0
        for _ in range(tensor_count):
            name = r.string()
            n_dims = r.u32()
            if n_dims > 8:
                raise ValueError("повреждённое описание тензора")
            dims = [r.u64() for _ in range(n_dims)]
            tensor_type = r.u32()
            offset = r.u64()  # относительно начала выровненной области данных GGUF
            type_info = _GGML_TYPES.get(tensor_type)
            if type_info is None:
                unknown_types += 1
                continue
            block, type_size = type_info
            elements = 1
            for dim in dims:
                elements *= dim
            # Для блочной квантизации размер первого измерения (ne[0]) также
            # должен быть кратен размеру блока; одной кратности общего числа элементов мало.
            if (block <= 0 or not elements or elements % block
                    or (block > 1 and dims and dims[0] % block)
                    or offset % alignment):
                invalid_tensors += 1
                continue
            size = elements // block * type_size
            tensor_total += size
            max_tensor_end = max(max_tensor_end, offset + size)
            tensor_ranges.append((offset, offset + size))
            match = re.match(r"blk\.(\d+)\.", name)
            if match:
                index = int(match.group(1))
                if index >= block_count:
                    invalid_tensors += 1
                else:
                    block_sizes[index] = block_sizes.get(index, 0) + size
            elif name.startswith("output"):
                output_bytes += size
            elif name.startswith("token_embd"):
                embedding_bytes += size
            else:
                other_bytes += size
        previous_end = 0
        for start, end in sorted(tensor_ranges):
            if start < previous_end:
                invalid_tensors += 1
            previous_end = max(previous_end, end)
        data_start = ((f.tell() + alignment - 1) // alignment) * alignment
        layer_bytes = [block_sizes.get(i, 0) for i in range(block_count)]
        file_size = path.stat().st_size
        complete_file = file_size >= data_start + max_tensor_end
        exact_layers = (complete_file and alignment_valid and unknown_types == 0
                        and invalid_tensors == 0 and all(size > 0 for size in layer_bytes))
        # Эмбеддинги, output, MTP и прочие тензоры вне blk.0..N-1.
        overhead_bytes = max(0, tensor_total - sum(layer_bytes))
        return {
            "arch": arch,
            "block_count": int(block_count),
            "layer_bytes": layer_bytes,
            "overhead_bytes": overhead_bytes,
            "output_bytes": output_bytes,
            "embedding_bytes": embedding_bytes,
            "other_bytes": other_bytes,
            "tensor_bytes": tensor_total,
            "data_start": data_start,
            "max_tensor_end": max_tensor_end,
            "complete_file": complete_file,
            "exact_layers": exact_layers,
            "unknown_types": unknown_types,
            "invalid_tensors": invalid_tensors,
            "head_count_kv": _meta_value(meta, arch, "attention.head_count_kv"),
            "head_count": _meta_value(meta, arch, "attention.head_count"),
            "embedding_length": _meta_value(meta, arch, "embedding_length"),
            "key_length": _meta_value(meta, arch, "attention.key_length"),
            "value_length": _meta_value(meta, arch, "attention.value_length"),
            "full_attention_interval": (_meta_value(meta, arch, "full_attention_interval")
                                         or _meta_value(meta, arch, "attention.full_attention_interval")),
        }


def gguf_info(model: Path) -> dict:
    """Кэшированные метаданные GGUF; {} означает, что используется оценка по имени/размеру."""
    try:
        stat = model.stat()
        key = (str(model), stat.st_size, stat.st_mtime_ns)
    except OSError:
        return {}
    if key in _GGUF_INFO_CACHE:
        return _GGUF_INFO_CACHE[key]
    try:
        info = _read_gguf_info(model)
    except Exception:
        info = {}
    if len(_GGUF_INFO_CACHE) > 32:
        _GGUF_INFO_CACHE.clear()
    _GGUF_INFO_CACHE[key] = info
    return info


def model_layers(model: Path) -> int:
    """Точный block_count из GGUF; эвристика по имени остаётся только fallback."""
    info = gguf_info(model)
    if info.get("block_count"):
        return int(info["block_count"])
    for num, n in ((30, 48), (27, 64), (32, 64), (24, 40), (14, 40),
                   (12, 40), (8, 36), (4, 36), (1.7, 28), (0.6, 28)):
        if re.search(r"(?<![0-9.])" + re.escape(str(num)) + r"B", model.name, re.I):
            return n
    return 40


def _kv_layer_bytes(info: dict, layers: int) -> list[float] | None:
    """Байт KV-кэша на токен для каждого слоя; None, если метаданных недостаточно."""
    if not info:
        return None
    n = int(info.get("block_count") or 0)
    if n <= 0:
        return None
    heads_value = info.get("head_count_kv")
    head_count = info.get("head_count")
    embedding = info.get("embedding_length")
    key_value = info.get("key_length")
    value_value = info.get("value_length")
    interval = info.get("full_attention_interval")
    try:
        interval = int(interval) if interval else 0
    except (TypeError, ValueError):
        interval = 0
    result = []
    for i in range(min(layers, n)):
        heads = _layer_value(heads_value, i)
        key_len = _layer_value(key_value, i)
        value_len = _layer_value(value_value, i)
        if key_len is None and value_len is not None:
            key_len = value_len
        if value_len is None and key_len is not None:
            value_len = key_len
        if key_len is None and isinstance(head_count, int) and isinstance(embedding, int) and head_count:
            key_len = value_len = embedding // head_count
        # У гибридных архитектур full-attention может быть только каждый N-й слой.
        if interval > 1 and not isinstance(heads_value, (list, tuple)):
            if (i + 1) % interval:
                result.append(0.0)
                continue
        if not isinstance(heads, (int, float)) or not isinstance(key_len, (int, float)) \
                or not isinstance(value_len, (int, float)):
            return None
        result.append(float(heads) * float(key_len + value_len) * KV_Q8_BYTES_PER_ELEMENT)
    if len(result) < min(layers, n):
        result.extend([0.0] * (min(layers, n) - len(result)))
    return result


def model_kv_kb_per_token(model: Path) -> float:
    info = gguf_info(model)
    if info:
        values = _kv_layer_bytes(info, int(info.get("block_count") or 0))
        if values is not None:
            return max(0.001, sum(values) / 1024)
    return float(KV_KB_PER_TOKEN)


def model_ctx_gb(model: Path, tokens: int) -> float:
    return ctx_gb(tokens, model_kv_kb_per_token(model))


def _weight_profile(model: Path, n: int) -> dict:
    size = model.stat().st_size / 1024 ** 3
    info = gguf_info(model)
    if info.get("exact_layers"):
        return {
            "exact": True,
            "layers": [value / 1024 ** 3 for value in info["layer_bytes"]],
            "output": info.get("output_bytes", 0) / 1024 ** 3,
            "embedding": info.get("embedding_bytes", 0) / 1024 ** 3,
            "other": info.get("other_bytes", 0) / 1024 ** 3,
            "note": "block_count, размеры блоков и output прочитаны из GGUF",
        }
    per_layer = size / n if n else size
    return {"exact": False, "layers": [per_layer] * n,
            "output": per_layer, "embedding": 0.0, "other": 0.0,
            "note": "fallback: число слоёв/размер оценён по имени и размеру файла"}


def memory_placement(model: Path, context: int, layers: int, *, models_directory: Path | None = None) -> dict:
    """Считает веса и KV отдельно для GPU/CPU.

    KoboldCpp/llama.cpp считает offload-слои так: 1 = output, затем блоки с конца;
    поэтому всего block_count+1 позиций. layers>=99 (или >= block_count+1) = всё на GPU.
    token_embd при этом остаётся в RAM. Парный mmproj учитывается отдельно и при включённом vision
    закреплён за CPU/RAM флагом --mmprojcpu.
    """
    size = model.stat().st_size / 1024 ** 3
    mmproj = find_mmproj(model, models_directory=models_directory)
    mmproj_size = mmproj.stat().st_size / 1024 ** 3 if mmproj and mmproj.exists() else 0.0
    n = model_layers(model)
    profile = _weight_profile(model, n)
    info = gguf_info(model)
    kv_layers = _kv_layer_bytes(info, n) if info else None
    kv_kb = model_kv_kb_per_token(model)
    kv_total = ctx_gb(context, kv_kb)
    requested = int(layers)
    full = requested >= 99 or (n > 0 and requested >= n + 1)
    offload_arg = n + 1 if full else max(0, min(n + 1, requested))
    gpu_blocks = n if full else max(0, min(n, offload_arg - 1))
    cpu_floor = 0.0
    if profile["exact"]:
        if full:
            gpu_weights = sum(profile["layers"]) + profile["output"]
        else:
            gpu_weights = profile["output"] if offload_arg > 0 else 0.0
            if gpu_blocks:
                gpu_weights += sum(profile["layers"][-gpu_blocks:])
        if kv_layers is not None:
            kv_vram = context * sum(kv_layers[-gpu_blocks:]) / 1024 ** 3 if gpu_blocks else 0.0
        else:
            kv_vram = kv_total * (gpu_blocks / n if n else 0.0)
    else:
        # Fallback: equal-size estimate; keep an extra CPU allowance for embeddings,
        # which normally stay in RAM and are not represented by the repeating blocks.
        gpu_weights = size if full else profile["layers"][0] * offload_arg
        group_estimate = size / (n + 2) if n > 0 else size
        cpu_floor = group_estimate if full else (2 * group_estimate if offload_arg > 0 else 0.0)
        kv_vram = kv_total * ((1.0 if full else gpu_blocks / n) if n else 0.0)
    gpu_weights = min(size, max(0.0, gpu_weights))
    cpu_weights = max(0.0, size - gpu_weights, cpu_floor)
    kv_vram = min(kv_total, max(0.0, kv_vram))
    return {"size": size, "n": n, "gpu_layers": offload_arg,
            "gpu_blocks": gpu_blocks, "full": full,
            "gpu_model_part": gpu_weights, "cpu_model_part": cpu_weights,
            "mmproj_size": mmproj_size, "mmproj_cpu": bool(mmproj), "kv_total": kv_total,
            "kv_vram": kv_vram, "kv_ram": max(0.0, kv_total - kv_vram),
            "kv_kb": kv_kb, "exact_layers": profile["exact"],
            "weights_note": profile["note"]}


def model_active_fraction(model: Path) -> float:
    """Для MoE (имя вида 30B-A3B) читается только активная часть на токен; для плотных - 1."""
    total = re.search(r"(?<![0-9.])(\d+(?:\.\d+)?)B", model.name, re.I)
    active = re.search(r"-A(\d+(?:\.\d+)?)B", model.name, re.I)
    if total and active and float(total.group(1)) > 0:
        return min(1.0, float(active.group(1)) / float(total.group(1)))
    return 1.0


def _memory_stats_gb() -> tuple[float | None, float | None]:
    """Возвращает (всего RAM, доступно RAM); None значит, что ОС не смогла измерить память."""
    if os.name == "nt":
        try:
            import ctypes

            class MemStat(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            m = MemStat()
            m.dwLength = ctypes.sizeof(MemStat)
            status_fn = ctypes.windll.kernel32.GlobalMemoryStatusEx
            status_fn.argtypes = [ctypes.POINTER(MemStat)]
            status_fn.restype = ctypes.c_int
            if status_fn(ctypes.byref(m)):
                return m.ullTotalPhys / 1024 ** 3, m.ullAvailPhys / 1024 ** 3
        except Exception:
            pass
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            values = {}
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("MemTotal", "MemAvailable"):
                    values[key] = int(rest.strip().split()[0]) / 1024 / 1024
            if "MemTotal" in values and "MemAvailable" in values:
                return values["MemTotal"], values["MemAvailable"]
    except Exception:
        pass
    try:
        page = os.sysconf("SC_PAGE_SIZE")
        total = os.sysconf("SC_PHYS_PAGES") * page / 1024 ** 3
        available = os.sysconf("SC_AVPHYS_PAGES") * page / 1024 ** 3
        return total, available
    except Exception:
        # Fail closed: не подменяем недоступное измерение заявленными/типичными объёмами RAM.
        return None, None


def ram_available_gb() -> float | None:
    return _memory_stats_gb()[1]


def vram_free_gb() -> float | None:
    """Фактически свободная VRAM из nvidia-smi; None означает, что измерить не удалось."""
    candidates = ["nvidia-smi"]
    if os.name == "nt":
        program_files = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles", r"C:\Program Files")
        candidates.append(str(Path(program_files) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"))
    for cmd in candidates:
        try:
            out = subprocess.run([cmd, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10)
            if out.returncode == 0 and out.stdout.strip():
                return float(out.stdout.strip().splitlines()[0]) / 1024
        except Exception:
            continue
    return None


def plan(model: Path, context: int, *, models_directory: Path | None = None) -> dict:
    """Оценивает свободные RAM/VRAM, слои GPU, KV-кэш и mmproj.

    Точные block_count и размеры blk.N читаются из GGUF. Если GGUF не распарсился,
    остаётся консервативная оценка по имени и размеру файла.
    """
    size = model.stat().st_size / 1024 ** 3
    mmproj = find_mmproj(model, models_directory=models_directory)
    mmproj_size = mmproj.stat().st_size / 1024 ** 3 if mmproj and mmproj.exists() else 0.0
    n = model_layers(model)
    reserve = vram_reserve_gb(model)
    vram = vram_free_gb()
    ram_value = ram_available_gb()
    ram_known = ram_value is not None
    ram = ram_value if ram_value is not None else 0.0
    full_placement = memory_placement(model, context, 99, models_directory=models_directory)
    kv_total = full_placement["kv_total"]
    weights_note = full_placement["weights_note"]
    exact_layers = full_placement["exact_layers"]
    if vram is None:
        layers = 0
        placement = memory_placement(model, context, 0, models_directory=models_directory)
        vram_display = 0.0
    else:
        vram_display = vram
        full_need = full_placement["gpu_model_part"] + kv_total + reserve
        if full_need <= vram:
            layers = 99
            placement = full_placement
        else:
            layers = 0
            placement = memory_placement(model, context, 0, models_directory=models_directory)
            # Позиция 1 = output, затем output + 1..n-1 последних блоков.
            # Полный вариант (output + все n блоков) уже проверен выше.
            for candidate in range(1, n + 1):
                trial = memory_placement(model, context, candidate, models_directory=models_directory)
                need = trial["gpu_model_part"] + trial["kv_vram"] + reserve
                if need <= vram:
                    layers, placement = candidate, trial
                else:
                    break
    gpu_model_part = placement["gpu_model_part"]
    cpu_model_part = placement["cpu_model_part"]
    kv_vram = placement["kv_vram"]
    kv_ram = placement["kv_ram"]
    # При --mmprojcpu веса проектора остаются в RAM; в VRAM считаются только веса модели и KV.
    gpu_part = gpu_model_part
    cpu_part = cpu_model_part + mmproj_size
    ram_need = cpu_part + kv_ram + RAM_RESERVE_GB
    cpu_fraction = max(0.0, min(1.0, cpu_model_part / size)) if size else 1.0
    if vram is None:
        if not ram_known:
            verdict = "VRAM и RAM не измерены; безопасный запуск не разрешён"
        elif ram_need > ram:
            verdict = "VRAM не измерена; CPU-вариант не влезает в доступную RAM"
        else:
            verdict = "VRAM не измерена; авторасчёт допускает только CPU"
    elif not ram_known:
        verdict = "не удалось измерить RAM; безопасный запуск не подтверждён"
    elif ram_need <= ram:
        verdict = "влезает в доступную RAM"
    elif ram_need <= ram + 0.5:
        verdict = "впритык: Windows может начать подкачку"
    else:
        verdict = "НЕ влезает в доступную RAM: возможна интенсивная подкачка/сбой"
    active = model_active_fraction(model)
    # mmproj is used to encode image inputs, not once per generated text token.
    bytes_per_token = cpu_model_part * active
    tok_s = DDR3_GBPS * RAM_EFFICIENCY / bytes_per_token if bytes_per_token > 0 else 99.0
    return {"size": size, "mmproj_size": mmproj_size,
            "mmproj_cpu": placement["mmproj_cpu"], "layers": layers, "n": n,
            "offload_slots": n + 1, "gpu_blocks": placement["gpu_blocks"],
            "full": placement["full"],
            "cpu_part": cpu_part, "gpu_part": gpu_part,
            "gpu_model_part": gpu_model_part, "cpu_model_part": cpu_model_part,
            "vram": vram_display, "vram_known": vram is not None,
            "ram": ram, "ram_known": ram_known, "ram_need": ram_need,
            "verdict": verdict, "tok_s": tok_s, "active": active,
            "kv_total": kv_total, "kv_vram": kv_vram, "kv_ram": kv_ram,
            "kv_kb": full_placement["kv_kb"], "exact_layers": exact_layers,
            "weights_note": weights_note, "vram_reserve": reserve}



if __name__ == "__main__":
    print("Standalone model selection is retired; use the Desktop model settings.", file=sys.stderr)
    raise SystemExit(2)
