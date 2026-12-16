# -*- coding: utf-8 -*-
"""Выбор модели для сервера KoboldCpp, как выбор чата в агенте.
Список берётся из папки models\\, Enter - последняя выбранная модель.
Последний выбранный контекст сохраняется в agent_context.bat и используется для всех моделей.
Перед запуском выбирается режим агента: обычный чат или генерация текстовых промтов Animagine XL 4.0 Opt."""
import os
import re
import signal
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
VOICE_MODELS_DIR = MODELS / "voice"
VOICE_MODEL_CONFIG_FILE = ROOT / "voice_models.conf"
LAST = ROOT / "last_model.txt"
LAST_REVIEWER = ROOT / "last_reviewer_model.txt"
WORK_MODE_FILE = ROOT / "agent_work_mode.txt"
VISION_FILE = ROOT / "vision_mode.txt"
PRIMARY_STATE_FILE = ROOT / "primary_server.conf"
REVIEWER_CONFIG_FILE = ROOT / "agent_reviewer.conf"
SERVER_LOG_DIR = ROOT / "server_logs"
PRIMARY_PID_FILE = ROOT / "primary_server.pid"
REVIEWER_PID_FILE = ROOT / "reviewer_server.pid"
PICKER_REQUEST_FILE = ROOT / "picker_setup.request"
PICKER_STATUS_FILE = ROOT / "picker_setup.status"
AGENT_PID_FILE = ROOT / "agent.pid"
AGENT_ACTIVITY_FILE = ROOT / "agent_activity.txt"
AGENT_RESTART_FILE = ROOT / "agent_restart.request"
AGENT_RESTART_ACK_FILE = ROOT / "agent_restart.ack"
PRIMARY_PORT, REVIEWER_PORT = 5001, 5002
# Keep the established six-minute startup limit; the readiness probe below must
# check loopback directly rather than extending this timeout when a proxy interferes.
SERVER_START_TIMEOUT = 360
MODE_CHAT = "chat"
MODE_ANIMAGINE_PROMPT = "animagine_prompt"
DRY = os.environ.get("PICK_DRY") == "1"  # для проверки: только печатает команду
KV_KB_PER_TOKEN = 76  # fallback, если не удалось прочитать метаданные GGUF
CTX_MIN, CTX_MAX, CTX_STEP = 512, 32768, 256
# KoboldCpp запускается с --quantkv 1: KV-кэш хранится примерно в 8 бит на элемент.
KV_Q8_BYTES_PER_ELEMENT = 34 / 32
SMARTCACHE_SLOTS = 2  # держим не больше двух RAM-снимков на каждый запущенный KoboldCpp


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


def load_last_context() -> int | None:
    """Читает последний выбранный контекст из agent_context.bat для любой модели."""
    path = ROOT / "agent_context.bat"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r'(?im)^\s*@?\s*set\s+"?AI_CONTEXT\s*=\s*(\d+)"?\s*$', text)
    if not match:
        return None
    try:
        return parse_context(match.group(1))
    except ValueError:
        return None


def parse_gpu_layers(text: str, auto_layers: int) -> int:
    """Выбор слоёв GPU: пустой ввод/A/auto = расчётный максимум из свободной VRAM."""
    value = text.strip().lower()
    if value in ("", "a", "auto", "авто", "max", "максимум"):
        return auto_layers
    try:
        layers = int(value)
    except ValueError as e:
        raise ValueError("введи A/auto или число слоёв от 0 до 99") from e
    if not 0 <= layers <= 99:
        raise ValueError("слои от 0 до 99")
    return layers


def load_work_mode() -> str:
    """Последний режим агента; если файла ещё нет - обычный чат."""
    try:
        value = WORK_MODE_FILE.read_text(encoding="ascii").strip().lower()
    except OSError:
        return MODE_CHAT
    return MODE_ANIMAGINE_PROMPT if value in ("animagine_prompt", "prompt", "2") else MODE_CHAT


def parse_work_mode(text: str, default: str = MODE_CHAT) -> str:
    """Выбор обычного чата или текстовых промтов под Animagine XL 4.0 Opt."""
    value = text.strip().lower()
    if not value:
        return default
    if value in ("1", "chat", "normal", "обычный", "чат"):
        return MODE_CHAT
    if value in ("2", "prompt", "animagine", "animagine_prompt", "промт", "промты"):
        return MODE_ANIMAGINE_PROMPT
    raise ValueError("введи 1 для обычного чата или 2 для генерации промтов Animagine")


def choose_work_mode() -> str:
    last = load_work_mode()
    default_num = "2" if last == MODE_ANIMAGINE_PROMPT else "1"
    print("\nРежим работы агента:")
    print("  1. Обычный чат")
    print("  2. Только текстовые промты для Animagine XL 4.0 Opt")
    print("     (картинки не генерируются; промт пишет выбранная GGUF-модель)")
    answer = input(f"Режим [{default_num}]: ")
    return parse_work_mode(answer, last)


def is_mmproj_file(name: str) -> bool:
    """Recognizes both mmproj-Qwen...gguf and Qwen...mmproj-f16.gguf naming styles."""
    return bool(re.search(r"(^|[._-])mmproj(?=$|[._-])", str(name), re.IGNORECASE))


def invalid_gguf_models():
    """GGUF files that exist but cannot be loaded because they are empty."""
    return sorted(p for p in MODELS.glob("*.gguf")
                  if not is_mmproj_file(p.name) and p.is_file() and p.stat().st_size == 0)


def list_models():
    files = sorted(p for p in MODELS.glob("*.gguf")
                   if not is_mmproj_file(p.name) and p.is_file() and p.stat().st_size > 0)
    return files


def model_description(model: Path) -> str:
    """Short Russian help for the model picker, based on the visible model family/name."""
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


# Restore the saved toggle when pick_model.py is started directly or imported by the launcher.
VISION_ENABLED = load_vision_enabled()


def save_vision_enabled(enabled: bool) -> None:
    try:
        VISION_FILE.write_text("1" if enabled else "0", encoding="ascii")
    except OSError:
        pass


def choose_vision_mode(model: Path) -> None:
    """Спрашивает при запуске, подключать ли mmproj; выбор сохраняется как default."""
    global VISION_ENABLED
    mmproj = find_mmproj(model, respect_setting=False)
    if mmproj is None:
        return
    prompt = (f"\nПодключить зрение через {mmproj.name}? Ввод картинок будет доступен; "
              "mmproj останется в системной RAM на CPU (--mmprojcpu), что может замедлить обработку изображений. ")
    if VISION_ENABLED:
        enabled = _confirm_default_yes(prompt + "(Y/n): ")
    else:
        enabled = _confirm_yes(prompt + "(y/N): ")
    VISION_ENABLED = enabled
    save_vision_enabled(enabled)
    if enabled:
        print("Зрение включено: mmproj будет загружен в системную RAM на CPU (--mmprojcpu); память проектора не расходует VRAM.")
    else:
        print("Зрение отключено: mmproj не загружается; изображения недоступны, его RAM не резервируется.")


def find_mmproj(model: Path, respect_setting: bool = True):
    if respect_setting and not VISION_ENABLED:
        return None
    key = _mmproj_key(model.name)
    if not key:
        return None
    try:
        candidates = sorted(
            p for p in MODELS.iterdir()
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


def memory_placement(model: Path, context: int, layers: int) -> dict:
    """Считает веса и KV отдельно для GPU/CPU.

    KoboldCpp/llama.cpp считает offload-слои так: 1 = output, затем блоки с конца;
    поэтому всего block_count+1 позиций. layers>=99 (или >= block_count+1) = всё на GPU.
    token_embd при этом остаётся в RAM. Парный mmproj учитывается отдельно и при включённом vision
    закреплён за CPU/RAM флагом --mmprojcpu.
    """
    size = model.stat().st_size / 1024 ** 3
    mmproj = find_mmproj(model)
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


def ram_total_gb() -> float | None:
    return _memory_stats_gb()[0]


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


def plan(model: Path, context: int) -> dict:
    """Оценивает свободные RAM/VRAM, слои GPU, KV-кэш и mmproj.

    Точные block_count и размеры blk.N читаются из GGUF. Если GGUF не распарсился,
    остаётся консервативная оценка по имени и размеру файла.
    """
    size = model.stat().st_size / 1024 ** 3
    mmproj = find_mmproj(model)
    mmproj_size = mmproj.stat().st_size / 1024 ** 3 if mmproj and mmproj.exists() else 0.0
    n = model_layers(model)
    reserve = vram_reserve_gb(model)
    vram = vram_free_gb()
    ram_value = ram_available_gb()
    ram_known = ram_value is not None
    ram = ram_value if ram_value is not None else 0.0
    full_placement = memory_placement(model, context, 99)
    kv_total = full_placement["kv_total"]
    weights_note = full_placement["weights_note"]
    exact_layers = full_placement["exact_layers"]
    if vram is None:
        layers = 0
        placement = memory_placement(model, context, 0)
        vram_display = 0.0
    else:
        vram_display = vram
        full_need = full_placement["gpu_model_part"] + kv_total + reserve
        if full_need <= vram:
            layers = 99
            placement = full_placement
        else:
            layers = 0
            placement = memory_placement(model, context, 0)
            # Позиция 1 = output, затем output + 1..n-1 последних блоков.
            # Полный вариант (output + все n блоков) уже проверен выше.
            for candidate in range(1, n + 1):
                trial = memory_placement(model, context, candidate)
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


def print_plan(p: dict) -> None:
    mmproj_note = f" + mmproj {p['mmproj_size']:.1f} ГБ в RAM/CPU" if p["mmproj_size"] else ""
    offload_text = "все" if p.get("full") else f"{p['layers']} из {p['offload_slots']}"
    print(f"  Модель {p['size']:.1f} ГБ{mmproj_note}: GPU {p['gpu_part']:.1f} ГБ "
          f"(offload {offload_text}; блоков {p['gpu_blocks']}/{p['n']}), RAM {p['cpu_part']:.1f} ГБ")
    vram_text = f"VRAM свободно {p['vram']:.1f} ГБ" if p["vram_known"] else "свободная VRAM не измерена"
    ram_text = f"RAM {p['ram']:.1f} ГБ" if p["ram_known"] else "RAM не измерена"
    print(f"  Фактически доступно: {vram_text}, {ram_text}. Нужно RAM ~{p['ram_need']:.1f} ГБ: {p['verdict']}")
    print(f"  KV-кэш: ~{p['kv_total']:.2f} ГБ ({p['kv_kb']:.1f} КиБ/токен; "
          f"VRAM {p['kv_vram']:.2f}, RAM {p['kv_ram']:.2f})")
    print(f"  Слои: {p['weights_note']}. Offload №1 = output, дальше блоки с конца.")
    if p["active"] < 1.0:
        print(f"  MoE: на токен читается {p['active'] * 100:.0f}% весов")
    if p["cpu_part"] > 0.05:
        print(f"  Прогноз скорости на DDR3 (очень грубая верхняя оценка): до {p['tok_s']:.1f} ток/с")


_KOBOLD_HELP_TEXT = None


def _kobold_cli_help() -> str:
    """Read the installed binary's CLI options to handle KoboldCpp's STT flag rename."""
    global _KOBOLD_HELP_TEXT
    if _KOBOLD_HELP_TEXT is not None:
        return _KOBOLD_HELP_TEXT
    executable = "koboldcpp-oldpc.exe" if (ROOT / "koboldcpp-oldpc.exe").exists() else "koboldcpp.exe"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        result = subprocess.run([str(ROOT / executable), "--help"], cwd=str(ROOT),
                                capture_output=True, text=True, timeout=12,
                                creationflags=flags, errors="replace")
        _KOBOLD_HELP_TEXT = (result.stdout or "") + "\n" + (result.stderr or "")
    except Exception:
        _KOBOLD_HELP_TEXT = ""
    return _KOBOLD_HELP_TEXT


def _configured_voice_path(settings: dict, key: str) -> tuple[Path | None, bool]:
    """Return (existing path, explicitly configured); relative paths are project-relative."""
    if key not in settings:
        return None, False
    raw = str(settings.get(key) or "").strip().strip('"')
    if not raw or raw.lower() in {"off", "none", "disabled"}:
        return None, True
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    try:
        path = path.resolve()
        return (path if path.is_file() else None), True
    except OSError:
        return None, True


def _voice_model_files() -> list[Path]:
    try:
        return sorted((path for path in VOICE_MODELS_DIR.rglob("*")
                       if path.is_file() and path.suffix.lower() in {".bin", ".gguf"}),
                      key=lambda path: path.as_posix().lower())
    except OSError:
        return []


def _auto_transcriber(files: list[Path]) -> Path | None:
    candidates = []
    for path in files:
        name = path.name.lower()
        if path.suffix.lower() not in {".bin", ".gguf"}:
            continue
        if not any(token in name for token in ("whisper", "ggml-", "sensevoice", "qwen3asr", "-asr", "_asr")):
            continue
        # Avoid choosing English-only Whisper checkpoints for the Russian voice path.
        if "whisper" in name and ".en" in name:
            continue
        candidates.append(path)
    if not candidates:
        return None
    def rank(path: Path):
        name = path.name.lower()
        if "whisper-small" in name or "ggml-small" in name:
            return (0, name)
        if "whisper" in name or "ggml-" in name:
            return (1, name)
        if "qwen3asr" in name or "sensevoice" in name:
            return (2, name)
        return (3, name)
    return sorted(candidates, key=rank)[0]


def _auto_tts_model(files: list[Path]) -> Path | None:
    candidates = [path for path in files if path.suffix.lower() == ".gguf"
                  and any(token in path.name.lower() for token in ("tts", "kokoro", "piper"))
                  and not any(token in path.name.lower() for token in ("tokenizer", "wavtokenizer", "mmproj"))]
    # KoboldCpp refuses to load Qwen3TTS/OuteTTS without their WavTokenizer.
    # Prefer an available standalone engine (for example Kokoro) over a broken launch.
    candidates = [path for path in candidates
                  if not any(token in path.name.lower() for token in ("qwen3-tts", "outetts"))
                  or _auto_tts_tokenizer(files, path) is not None]
    if not candidates:
        return None
    def rank(path: Path):
        name = path.name.lower()
        if "qwen3-tts-0.6b-q8_0" in name:
            return (0, name)
        if "qwen3-tts-0.6b" in name:
            return (1, name)
        if "qwen3-tts" in name:
            return (2, name)
        if "tts" in name:
            return (3, name)
        return (4, name)
    return sorted(candidates, key=rank)[0]


def _auto_tts_tokenizer(files: list[Path], tts_model: Path | None) -> Path | None:
    if not tts_model:
        return None
    name = tts_model.name.lower()
    if not any(token in name for token in ("qwen3-tts", "outetts")):
        return None
    candidates = [path for path in files if path.suffix.lower() == ".gguf"
                  and any(token in path.name.lower() for token in ("tokenizer", "wavtokenizer"))]
    if not candidates:
        return None
    quant = "q8_0" if "q8_0" in name else "f16" if "f16" in name else ""
    if quant:
        matching = [path for path in candidates if quant in path.name.lower()]
        if matching:
            candidates = matching
    return sorted(candidates, key=lambda path: path.name.lower())[0]


def voice_model_args(port: int = PRIMARY_PORT) -> tuple[list[str], list[str]]:
    """Find optional local STT/TTS models without mixing them into the GGUF chat picker.

    Put speech models under models/voice/ (or set explicit paths in voice_models.conf).
    The TTS engine is left on CPU by default to conserve a 6 GB GPU for chat.
    """
    if port != PRIMARY_PORT:
        return [], []
    settings = _read_kv(VOICE_MODEL_CONFIG_FILE)
    if settings.get("enabled", "1").strip().lower() in {"0", "false", "no", "off"}:
        return [], ["голосовые модели отключены в voice_models.conf"]
    files = _voice_model_files()
    transcriber, transcriber_set = _configured_voice_path(settings, "transcriber")
    if not transcriber_set:
        transcriber = _auto_transcriber(files)
    tts_model, tts_set = _configured_voice_path(settings, "tts")
    if not tts_set:
        tts_model = _auto_tts_model(files)
    tokenizer, tokenizer_set = _configured_voice_path(settings, "tts_tokenizer")
    if not tokenizer_set:
        tokenizer = _auto_tts_tokenizer(files, tts_model)

    args, notes = [], []
    tts_requires_tokenizer = bool(tts_model and any(
        token in tts_model.name.lower() for token in ("qwen3-tts", "outetts")))
    if tts_model and tts_requires_tokenizer and not tokenizer:
        notes.append(f"озвучка {tts_model.name} пропущена: требуется отдельный WavTokenizer")
        tts_model = None
    if transcriber:
        configured_flag = settings.get("transcriber_flag", "auto").strip().lower().lstrip("-")
        if configured_flag in {"transcribemodel", "whispermodel"}:
            flag = "--" + configured_flag
        else:
            help_text = _kobold_cli_help()
            if "--transcribemodel" in help_text:
                flag = "--transcribemodel"
            elif "--whispermodel" in help_text:
                flag = "--whispermodel"
            else:
                flag = None
                notes.append("не удалось определить STT-флаг KoboldCpp; задай transcriber_flag в voice_models.conf")
        if flag:
            args += [flag, str(transcriber)]
        notes.append(f"распознавание: {transcriber.name}" if flag else f"файл распознавания найден: {transcriber.name}")
    if tts_model:
        help_text = _kobold_cli_help()
        if "--ttsmodel" not in help_text:
            notes.append(f"озвучка {tts_model.name} пропущена: KoboldCpp не подтвердил поддержку --ttsmodel")
            tts_model = None
            tokenizer = None
        elif tokenizer and "--ttswavtokenizer" not in help_text:
            if tts_requires_tokenizer:
                notes.append(f"озвучка {tts_model.name} пропущена: KoboldCpp не подтвердил поддержку --ttswavtokenizer")
                tts_model = None
                tokenizer = None
            else:
                notes.append("не применяю необязательный tokenizer: KoboldCpp не подтвердил поддержку --ttswavtokenizer")
                tokenizer = None
    if tts_model:
        args += ["--ttsmodel", str(tts_model)]
        notes.append(f"озвучка: {tts_model.name} (CPU, без --ttsgpu)")
        if tokenizer:
            args += ["--ttswavtokenizer", str(tokenizer)]
            notes.append(f"TTS-токенизатор: {tokenizer.name}")
    elif not tts_set:
        missing = [path.name for path in files if path.suffix.lower() == ".gguf"
                   and any(token in path.name.lower() for token in ("qwen3-tts", "outetts"))
                   and _auto_tts_tokenizer(files, path) is None]
        if missing:
            notes.append(f"озвучка пропущена: для {missing[0]} нужен WavTokenizer в models/voice/")
    return args, notes


def build_args(model: Path, context: int, layers: int = 99, port: int = PRIMARY_PORT):
    if (ROOT / "koboldcpp-oldpc.exe").exists():
        args = ["koboldcpp-oldpc.exe", "--usevulkan", "--failsafe"]
    else:
        args = ["koboldcpp.exe", "--usecuda"]
    args += ["--model", str(model)]
    mm = find_mmproj(model)
    if mm:
        args += ["--mmproj", str(mm), "--mmprojcpu"]
    args += ["--gpulayers", str(layers), "--contextsize", str(context),
             "--quantkv", "1", "--batchsize", "512", "--threads", "4", "--flashattention",
             "--smartcache", str(SMARTCACHE_SLOTS)]
    # Qwen3.8 uses its own Jinja chat template for native thinking/reasoning control.
    # KoboldCpp otherwise may fall back to a generic ChatML adapter for /v1/chat/completions.
    if re.search(r"qwen3\.8", model.name, re.IGNORECASE):
        args.append("--jinja")
    voice_args, _voice_notes = voice_model_args(port=port)
    args += voice_args
    args += ["--host", "127.0.0.1", "--port", str(port)]
    return args


def _http_ready(port: int, timeout: float = 1.5) -> bool:
    """Проверяет HTTP KoboldCpp напрямую: системный proxy не должен перехватить loopback."""
    # urlopen() uses the machine's configured HTTP proxy by default. Some Windows proxy
    # configurations do not bypass 127.0.0.1, so the server can work in a browser while
    # this readiness probe gets a proxy error. Force a direct loopback connection here.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for path in ("/v1/models", "/api/v1/model", "/"):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"User-Agent": "local-agent-picker"})
            with opener.open(req, timeout=timeout) as response:
                if 200 <= response.status < 400:
                    return True
        except urllib.error.HTTPError as exc:
            if 200 <= exc.code < 400:
                return True
        except Exception:
            continue
    return False


def _wait_http(port: int, seconds: int = SERVER_START_TIMEOUT,
               process: subprocess.Popen | None = None) -> bool:
    """Waits for the HTTP API, returning early if the process we launched exits."""
    deadline = time.monotonic() + seconds
    next_note = time.monotonic() + 15
    while time.monotonic() < deadline:
        if _http_ready(port):
            return True
        if process is not None and process.poll() is not None:
            return False
        now = time.monotonic()
        if now >= next_note:
            elapsed = max(0, int(seconds - (deadline - now)))
            print(f"Ожидаю готовность сервера на порту {port}… ({elapsed // 60} мин)", flush=True)
            next_note = now + 15
        time.sleep(min(1, max(0, deadline - now)))
    return False


def _read_kv(path: Path) -> dict:
    result = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep:
                result[key.strip().lower()] = value.strip()
    except OSError:
        pass
    return result


def _atomic_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _save_reviewer_config(enabled: bool, model: str = "", context: int = 4096,
                          layers: int = 0) -> None:
    if not enabled:
        _atomic_text(REVIEWER_CONFIG_FILE, "enabled=0\n")
        return
    _atomic_text(REVIEWER_CONFIG_FILE,
                 f"enabled=1\nport={REVIEWER_PORT}\nmodel={model}\ncontext={context}\ngpulayers={layers}\n")


def _save_primary_state(model: Path, context: int, layers: int) -> None:
    _atomic_text(PRIMARY_STATE_FILE,
                 f"port={PRIMARY_PORT}\ngpulayers={layers}\ncontext={context}\nmodel={model}\n")


def _read_primary_state(models: list[Path]) -> tuple[Path | None, int, int | None]:
    state = _read_kv(PRIMARY_STATE_FILE)
    model_text = state.get("model", "")
    model = Path(model_text) if model_text else None
    if not model or not model.exists():
        last = LAST.read_text(encoding="utf-8", errors="replace").strip() if LAST.exists() else ""
        model = next((m for m in models if m.name == last), None)
    try:
        context = parse_context(state.get("context", "")) if state.get("context") else (load_last_context() or 8192)
    except ValueError:
        context = load_last_context() or 8192
    try:
        layers = int(state["gpulayers"]) if "gpulayers" in state else None
    except ValueError:
        layers = None
    return model, context, layers


def _process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            kernel32.GetExitCodeProcess.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok and code.value == 259)  # STILL_ACTIVE
        except Exception:
            try:
                out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                     capture_output=True, text=True, timeout=5)
                return str(pid) in out.stdout
            except Exception:
                return False
    try:
        os.kill(pid, 0)
        stat = Path(f"/proc/{pid}/stat")
        if stat.exists():
            try:
                if stat.read_text(encoding="ascii").split()[2] == "Z":
                    return False
            except (OSError, IndexError):
                pass
        return True
    except OSError:
        return False


def _read_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0


def _agent_is_running() -> bool:
    return _process_alive(_read_pid(AGENT_PID_FILE))


def _legacy_agent_running() -> bool:
    """Detects an agent started by an older build that has no cooperative restart marker."""
    if os.name != "nt":
        return False
    command = ('Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and '
               '$_.CommandLine -match "(?i)agent[.]py" } | ForEach-Object { $_.ProcessId }')
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command],
                                capture_output=True, text=True, timeout=8)
        return any(line.strip().isdigit() for line in result.stdout.splitlines())
    except Exception:
        try:
            result = subprocess.run(["wmic", "process", "get", "CommandLine,ProcessId", "/FORMAT:CSV"],
                                    capture_output=True, text=True, timeout=8)
            return any("agent.py" in line.lower() for line in result.stdout.splitlines())
        except Exception:
            return False


def _agent_process_present() -> bool:
    return _agent_is_running() or _legacy_agent_running()


def _request_agent_restart(timeout: int = 180) -> bool:
    """Просит актуальный агент сохранить чат, прервать поток и завершиться."""
    pid = _read_pid(AGENT_PID_FILE)
    if not _process_alive(pid):
        AGENT_PID_FILE.unlink(missing_ok=True)
        if _legacy_agent_running():
            print("Найден агент старой версии без механизма безопасного сохранения/остановки. "
                  "Дождись конца ответа, введи /exit и повтори настройку; сервер не трогаю.")
            return False
        return True
    if not AGENT_ACTIVITY_FILE.exists():
        print("Обнаружен старый агент без протокола сохранения/перезапуска. "
              "Сначала закрой его командой /exit; сервер не трогаю.")
        return False
    activity = AGENT_ACTIVITY_FILE.read_text(encoding="utf-8", errors="replace").strip().lower()
    if activity not in {"idle", "busy"}:
        print(f"Агент сейчас в состоянии «{activity}»; безопасный перезапуск не подтверждён.")
        return False
    token = uuid.uuid4().hex
    AGENT_RESTART_ACK_FILE.unlink(missing_ok=True)
    _atomic_text(AGENT_RESTART_FILE, token + "\n")
    print("Попросил агента сохранить чат и завершиться; жду подтверждение…", flush=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            ack = AGENT_RESTART_ACK_FILE.read_text(encoding="ascii", errors="ignore").strip()
        except OSError:
            ack = ""
        if ack == "error:" + token:
            print("Агент не смог сохранить чат; оставляю сервер без изменений.")
            return False
        if ack == token:
            # Подтверждение пишется только после атомарного сохранения сессии.
            exit_deadline = time.time() + 15
            while time.time() < exit_deadline and _process_alive(pid):
                time.sleep(0.2)
            if _process_alive(pid):
                print("Агент сохранил чат, но не завершился. Основной сервер оставлен работать.")
                return False
            AGENT_RESTART_FILE.unlink(missing_ok=True)
            return True
        if not _process_alive(pid):
            AGENT_RESTART_FILE.unlink(missing_ok=True)
            print("Агент завершился без подтверждения сохранения. Сервер оставлен без изменений.")
            return False
        time.sleep(0.25)
    print("Агент не подтвердил сохранение за 3 минуты. Сервер оставлен без изменений.")
    return False


def _listener_pid(port: int) -> int:
    if os.name == "nt":
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True,
                                 text=True, timeout=10).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[0].upper() == "TCP" \
                        and parts[1].endswith(f":{port}") and parts[3].upper() == "LISTENING":
                    try:
                        return int(parts[4])
                    except ValueError:
                        continue
        except Exception:
            pass
    else:
        try:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}"], capture_output=True,
                                 text=True, timeout=5).stdout.strip().splitlines()
            if out:
                return int(out[0])
        except Exception:
            pass
    return 0


def _pid_file(port: int) -> Path:
    return PRIMARY_PID_FILE if port == PRIMARY_PORT else REVIEWER_PID_FILE


def _windows_image_name(pid: int) -> str:
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=8).stdout.strip().splitlines()
        if out and out[0].startswith('"'):
            return out[0].split('",', 1)[0].strip('"').lower()
    except Exception:
        pass
    return ""


def _stop_server(port: int, timeout: int = 45) -> bool:
    """Останавливает только процесс, связанный с локальным KoboldCpp endpoint."""
    if not _http_ready(port):
        return True
    pid_file = _pid_file(port)
    recorded_pid = _read_pid(pid_file)
    listener = _listener_pid(port)
    # Prefer the process actually bound to the port; this also avoids a stale PID-file killing
    # an unrelated process after Windows has reused a PID.
    pid = listener or (recorded_pid if _process_alive(recorded_pid) else 0)
    if not pid or not _process_alive(pid):
        print(f"Не удалось безопасно определить процесс на порту {port}; не посылаю kill.")
        return False
    if os.name == "nt":
        image = _windows_image_name(pid)
        if image not in {"koboldcpp.exe", "koboldcpp-oldpc.exe"}:
            print(f"Процесс на порту {port} — «{image or 'неизвестно'}», не KoboldCpp; не посылаю kill.")
            return False
    print(f"Останавливаю сервер на порту {port} (PID {pid})…", flush=True)
    if DRY:
        return True
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, text=True, timeout=15)
        else:
            os.kill(pid, signal.SIGTERM)
    except Exception as exc:
        print(f"Не удалось остановить сервер: {exc}")
        return False
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _http_ready(port):
            pid_file.unlink(missing_ok=True)
            return True
        time.sleep(0.5)
    print(f"Сервер на порту {port} всё ещё отвечает; ничего поверх него не запускаю.")
    return False


def _print_server_log_tail(port: int, max_lines: int = 50) -> None:
    """Show recent KoboldCpp output when startup fails, to make the cause visible."""
    log_path = SERVER_LOG_DIR / f"koboldcpp_{port}.log"
    try:
        with log_path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 64 * 1024))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return
    lines = text.splitlines()[-max_lines:]
    if lines:
        print(f"\nПоследние строки лога KoboldCpp ({log_path.name}):")
        for line in lines:
            print("  " + line)


def _start_server(model: Path, context: int, layers: int, port: int,
                  new_console: bool = False, wait_seconds: int = SERVER_START_TIMEOUT):
    args = build_args(model, context, layers, port=port)
    if DRY:
        print(" ".join(args))
        return True, None
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if (new_console and os.name == "nt") else 0
    try:
        SERVER_LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_path = SERVER_LOG_DIR / f"koboldcpp_{port}.log"
        if log_path.exists() and log_path.stat().st_size > 25 * 1024 * 1024:
            rotated = log_path.with_suffix(".previous.log")
            rotated.unlink(missing_ok=True)
            log_path.replace(rotated)
        with log_path.open("ab", buffering=0) as server_log:
            server_log.write(f"\n--- server start {time.strftime('%Y-%m-%d %H:%M:%S')} | port {port} ---\n".encode("ascii"))
            proc = subprocess.Popen(args, cwd=str(ROOT), creationflags=flags,
                                    stdout=server_log, stderr=subprocess.STDOUT)
    except FileNotFoundError:
        print("[ОШИБКА] Не найден koboldcpp-oldpc.exe или koboldcpp.exe в папке лаунчера.")
        return False, None
    except OSError as exc:
        print(f"[ОШИБКА] Не удалось запустить сервер: {exc}")
        return False, None
    _atomic_text(_pid_file(port), str(proc.pid) + "\n")
    print(f"Жду HTTP-готовности KoboldCpp на порту {port} (тайм-аут {wait_seconds // 60} мин)…",
          flush=True)
    if not _wait_http(port, wait_seconds, process=proc):
        code = proc.poll()
        if code is not None:
            print(f"Сервер завершился с кодом {code}; проверь лог KoboldCpp ниже.")
        else:
            print(f"Сервер на порту {port} не ответил за {wait_seconds // 60} минут; останавливаю этот запуск, чтобы не оставить зависший процесс.")
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True, text=True, timeout=15)
                else:
                    proc.terminate()
                    proc.wait(timeout=5)
            except Exception:
                pass
        _pid_file(port).unlink(missing_ok=True)
        _print_server_log_tail(port)
        return False, proc
    return True, proc


def _setup_status(token: str, action: str, state: str = "done") -> None:
    if not token:
        return
    payload = json.dumps({"token": token, "state": state, "action": action}, ensure_ascii=False)
    _atomic_text(PICKER_STATUS_FILE, payload + "\n")


def _setup_token() -> str:
    try:
        return PICKER_REQUEST_FILE.read_text(encoding="ascii", errors="ignore").strip()
    except OSError:
        return ""


def _confirm_yes(text: str) -> bool:
    try:
        return input(text).strip().lower() in {"y", "yes", "д", "да"}
    except (EOFError, KeyboardInterrupt):
        return False


def _confirm_default_yes(text: str) -> bool:
    try:
        return input(text).strip().lower() not in {"n", "no", "н", "нет"}
    except (EOFError, KeyboardInterrupt):
        return False


def _choose_model(models: list[Path], prompt: str, last_name: str = "") -> Path | None:
    if not models:
        return None
    default_idx = next((i + 1 for i, m in enumerate(models) if m.name == last_name), 1)
    for i, model in enumerate(models, 1):
        size = model.stat().st_size / 1024 ** 3
        kind = "картинки + текст" if find_mmproj(model, respect_setting=False) else "только текст"
        mark = "  <- сохранённая" if model.name == last_name else ""
        print(f"  {i}. {model.name} ({size:.2f} ГБ, {kind}){mark}")
        print(f"     {model_description(model)}")
    while True:
        raw = input(f"{prompt} [{default_idx}]: ").strip()
        if not raw:
            return models[default_idx - 1]
        try:
            index = int(raw)
            if 1 <= index <= len(models):
                return models[index - 1]
        except ValueError:
            pass
        print("Введи номер из списка.")


def _reviewer_startup_plan(model: Path, context: int) -> tuple[int, dict] | tuple[None, dict]:
    p = plan(model, context)
    print("\nПлан памяти для проверяющей модели:")
    print_plan(p)
    if not p["vram_known"]:
        print("Не запускаю проверяющую: фактическую VRAM не удалось измерить через nvidia-smi.")
        return None, p
    if not p["ram_known"]:
        print("Не запускаю проверяющую: фактически доступную RAM не удалось измерить средствами ОС.")
        return None, p
    if p["layers"] <= 0:
        print("Проверяющей модели не хватает свободной видеопамяти даже для одного слоя.")
        return None, p
    print(f"Слои проверяющей на GPU: Enter/auto = безопасный расчёт ({p['layers']}).")
    while True:
        raw = input(f"Слои GPU [авто {p['layers']}]: ").strip()
        try:
            layers = parse_gpu_layers(raw, p["layers"])
        except ValueError as exc:
            print(exc)
            continue
        if layers == 0:
            print("Для проверяющей нужен хотя бы один слой в VRAM; выбери авто или 1..расчётного максимума.")
            continue
        if layers > p["layers"]:
            print(f"Это выше расчётного безопасного предела ({p['layers']}); выбери меньше, чтобы не получить OOM.")
            continue
        break
    placement = memory_placement(model, context, layers)
    cpu_part = placement["cpu_model_part"] + p["mmproj_size"]
    need = cpu_part + placement["kv_ram"] + RAM_RESERVE_GB
    available = ram_available_gb()
    if available is None:
        print("Не удалось повторно измерить доступную RAM перед запуском проверяющей; запуск отменён.")
        return None, p
    if need > available:
        print(f"Проверяющей с контекстом и резервом нужно ~{need:.1f} ГБ RAM, доступно {available:.1f} ГБ. Отмена запуска.")
        return None, p
    return layers, p


def _restart_primary_in_ram(model: Path, context: int, old_layers: int | None,
                            agent_stopped: bool) -> bool:
    if old_layers == 0:
        return True
    if not agent_stopped and _agent_process_present():
        if not _request_agent_restart():
            return False
    print("\nПереношу основную модель в RAM: сначала безопасно останавливаю сервер 5001.")
    if not _stop_server(PRIMARY_PORT):
        return False
    placement = memory_placement(model, context, 0)
    needed = (placement["cpu_model_part"] + placement["mmproj_size"]
              + placement["kv_ram"] + RAM_RESERVE_GB)
    available = ram_available_gb()
    if available is None or needed > available:
        available_text = f"{available:.1f} ГБ" if available is not None else "не удалось измерить"
        print(f"Недостаточно подтверждённой доступной RAM для основной модели: нужно около {needed:.1f} ГБ с резервом, "
              f"доступно {available_text}. Возвращаю прежний запуск.")
        restore_layers = old_layers if old_layers is not None else plan(model, context)["layers"]
        ok, _ = _start_server(model, context, restore_layers, PRIMARY_PORT, new_console=True)
        if ok:
            _save_primary_state(model, context, restore_layers)
        return False
    print(f"Проверка RAM перед запуском: доступно {available:.1f} ГБ, "
          f"основная модель + контекст + резерв ≈ {needed:.1f} ГБ.")
    ok, _ = _start_server(model, context, 0, PRIMARY_PORT, new_console=True)
    if not ok:
        print("Не удалось поднять основную модель на CPU. Пробую вернуть прежнее число GPU-слоёв…")
        restore_layers = old_layers if old_layers is not None else 0
        if restore_layers == 0:
            restore_layers = plan(model, context)["layers"]
        restored, _ = _start_server(model, context, restore_layers, PRIMARY_PORT, new_console=True)
        if restored:
            _save_primary_state(model, context, restore_layers)
        return False
    _save_primary_state(model, context, 0)
    print("Основная модель готова в RAM (CPU), порт 5001.")
    return True


def _existing_server_state(port: int, label: str,
                           timeout: int = SERVER_START_TIMEOUT) -> str:
    """Returns ready/absent/stuck; never launches over a process that may still be loading."""
    if _http_ready(port):
        return "ready"
    pid = _read_pid(_pid_file(port))
    if not _process_alive(pid):
        pid = _listener_pid(port)
    if not _process_alive(pid):
        return "absent"
    print(f"{label} сервер уже запускается; жду готовность до {timeout // 60} минут…", flush=True)
    return "ready" if _wait_http(port, timeout) else "stuck"


def _restore_primary_gpu_after_reviewer_failure(model: Path, context: int,
                                                old_layers: int | None,
                                                needs_ram_restart: bool) -> bool:
    """Best-effort rollback if the checker cannot start after the primary was moved to CPU."""
    if not needs_ram_restart:
        return True
    restore = old_layers if old_layers not in (None, 0) else plan(model, context)["layers"]
    if restore <= 0:
        print("Не могу определить безопасное число GPU-слоёв для возврата основной модели.")
        return False
    print(f"Проверяющая не запустилась; возвращаю основную модель к {restore} GPU-слоям.")
    if not _stop_server(PRIMARY_PORT):
        print("Не удалось безопасно остановить основную модель для возврата прежнего режима.")
        return False
    ok, _ = _start_server(model, context, restore, PRIMARY_PORT, new_console=True)
    if ok:
        _save_primary_state(model, context, restore)
        return True
    print("Не удалось вернуть прежний запуск основной модели; проверь окно KoboldCpp.")
    return False


def _stop_existing_server(port: int, label: str) -> bool:
    state = _existing_server_state(port, label)
    if state == "stuck":
        print(f"{label} сервер не стал готовым; не останавливаю неизвестный процесс.")
        return False
    return state != "ready" or _stop_server(port)


def _configure_reviewer(models: list[Path]) -> str:
    current_cfg = _read_kv(REVIEWER_CONFIG_FILE)
    currently_enabled = current_cfg.get("enabled", "0") == "1"
    server_state = _existing_server_state(REVIEWER_PORT, "Проверяющий")
    if server_state == "stuck":
        print("Проверяющий сервер не стал готовым. Не останавливаю неизвестный/зависший процесс; повтори настройку после проверки окна KoboldCpp.")
        return "failed"
    reviewer_running = server_state == "ready"
    if not _confirm_yes("\nДобавить/изменить вторую модель-проверяющую? Она проверяет каждый итоговый ответ. (y/N): "):
        if not currently_enabled and not reviewer_running:
            print("Проверка второй моделью оставлена выключенной.")
            return "disabled"
        agent_stopped = False
        if _agent_process_present():
            if not _request_agent_restart():
                return "failed"
            agent_stopped = True
        if reviewer_running and not _stop_server(REVIEWER_PORT):
            return "restart" if agent_stopped else "failed"
        _save_reviewer_config(False)
        print("Проверяющая отключена. Основная модель продолжает работать.")
        return "restart" if agent_stopped else "disabled"

    last_name = LAST_REVIEWER.read_text(encoding="utf-8", errors="replace").strip() if LAST_REVIEWER.exists() else ""
    print("\nДоступные модели-проверяющие:")
    reviewer = _choose_model(models, "Номер проверяющей модели", last_name)
    if reviewer is None:
        return "cancel"
    try:
        default_context = int(current_cfg.get("context", "4096")) if currently_enabled else 4096
        default_context = parse_context(str(default_context))
    except ValueError:
        default_context = 4096
    raw_context = input(f"Контекст проверяющей [{default_context}]: ").strip()
    try:
        context = parse_context(raw_context) if raw_context else default_context
    except ValueError as exc:
        print(f"Ошибка контекста: {exc}")
        return "cancel"

    primary_model, primary_context, primary_layers = _read_primary_state(models)
    if primary_model is None or not primary_model.exists():
        print("Не могу определить файл основной модели; оставляю серверы как есть.")
        return "failed"
    try:
        current_reviewer_context = int(current_cfg.get("context", "0") or 0)
    except ValueError:
        current_reviewer_context = 0
    same_config = (currently_enabled and current_cfg.get("model") == reviewer.name
                   and current_reviewer_context == context and reviewer_running)
    if same_config and (primary_layers == 0):
        print("Эта проверяющая уже запущена на порту 5002; оставляю текущие серверы.")
        return "live"
    if vram_free_gb() is None:
        print("Не могу измерить фактически свободную VRAM через nvidia-smi; не останавливаю текущие модели.")
        return "failed"

    agent_stopped = False
    if _agent_process_present():
        if not _request_agent_restart():
            return "failed"
        agent_stopped = True

    # Старую проверяющую выгружаем до расчёта свежей VRAM.
    if reviewer_running and not _stop_server(REVIEWER_PORT):
        return "restart" if agent_stopped else "failed"

    needs_ram_restart = primary_layers != 0
    if needs_ram_restart:
        if not _restart_primary_in_ram(primary_model, primary_context, primary_layers, agent_stopped):
            _save_reviewer_config(False)
            return "restart" if agent_stopped else "failed"

    try:
        layers, memory_plan = _reviewer_startup_plan(reviewer, context)
    except (EOFError, KeyboardInterrupt):
        print("Выбор GPU-слоёв проверяющей отменён; сохраняю рабочий режим основной модели.")
        layers, memory_plan = None, {}
    if layers is None:
        _restore_primary_gpu_after_reviewer_failure(
            primary_model, primary_context, primary_layers, needs_ram_restart)
        _save_reviewer_config(False)
        return "restart" if agent_stopped else "failed"

    ok, _ = _start_server(reviewer, context, layers, REVIEWER_PORT, new_console=True)
    if not ok:
        _restore_primary_gpu_after_reviewer_failure(
            primary_model, primary_context, primary_layers, needs_ram_restart)
        _save_reviewer_config(False)
        print("Проверяющая не стартовала; агент продолжит работу без двойной проверки.")
        return "restart" if agent_stopped else "failed"
    _save_reviewer_config(True, reviewer.name, context, layers)
    LAST_REVIEWER.write_text(reviewer.name, encoding="utf-8")
    print(f"Проверяющая модель готова: {reviewer.name} · порт 5002 · GPU-слоёв: {layers}.")
    if agent_stopped:
        print("Чат сохранён, старый агент остановлен. 3_ONE_CLICK_ALL.bat запустит его заново; при прямом запуске открой 2_START_AGENT.bat.")
        return "restart"
    return "live"


def main():
    models = list_models()
    empty_models = invalid_gguf_models()
    if empty_models:
        print("\n[ПРЕДУПРЕЖДЕНИЕ] Пустые GGUF исключены из выбора (0 байт; вероятно, загрузка не завершена):")
        for path in empty_models:
            print(f"  {path.name}")
    mmproj_files = sorted(p for p in MODELS.glob("*.gguf")
                          if is_mmproj_file(p.name) and p.is_file() and p.stat().st_size > 0)
    if mmproj_files:
        print("\nВспомогательные vision-проекторы (не выбираются отдельно):")
        for path in mmproj_files:
            print(f"  {path.name} — подключается к совместимой GGUF-модели при включённом зрении.")
    empty_mmproj = sorted(p for p in MODELS.glob("*.gguf")
                          if is_mmproj_file(p.name) and p.is_file() and p.stat().st_size == 0)
    for path in empty_mmproj:
        print(f"[ПРЕДУПРЕЖДЕНИЕ] mmproj {path.name} имеет 0 байт; vision-ввод для соответствующей модели недоступен.")
    if not models:
        print("В папке models\\ нет непустых GGUF-моделей для выбора. Проверь загрузку файлов.")
        return 1

    # Повторный запуск 3_ONE_CLICK_ALL: основной сервер уже работает/загружается, меняем только роль checker.
    primary_present = _http_ready(PRIMARY_PORT) or _process_alive(_read_pid(PRIMARY_PID_FILE))
    if primary_present:
        if not _http_ready(PRIMARY_PORT):
            print("Основная модель ещё загружается; жду готовность на порту 5001…", flush=True)
            if not _wait_http(PRIMARY_PORT, SERVER_START_TIMEOUT):
                token = _setup_token()
                _setup_status(token, "failed")
                print("Основная модель не ответила; сервер не трогаю.")
                return 1
        token = _setup_token()
        if token:
            _setup_status(token, "started", state="started")
        print("\nОбнаружена работающая основная модель на порту 5001.")
        action = "failed"
        try:
            action = _configure_reviewer(models)
        except (ValueError, EOFError, KeyboardInterrupt) as exc:
            print(f"Настройка проверяющей отменена: {exc}")
            action = "cancel"
        finally:
            _setup_status(token, action)
        return 0 if action not in {"failed"} else 1

    last = LAST.read_text(encoding="utf-8").strip() if LAST.exists() else ""
    print("\nДоступные модели:")
    default_idx = 1
    for i, model in enumerate(models, 1):
        size = model.stat().st_size / 1024 ** 3
        kind = "картинки + текст" if find_mmproj(model, respect_setting=False) else "только текст"
        mark = "  <- последняя" if model.name == last else ""
        if model.name == last:
            default_idx = i
        print(f"  {i}. {model.name}  ({size:.2f} ГБ, {kind}){mark}")
        print(f"     {model_description(model)}")
    try:
        answer = input(f"\nНомер модели [{default_idx}]: ").strip()
        index = int(answer) if answer else default_idx
        if not 1 <= index <= len(models):
            raise ValueError("номер вне списка")
        model = models[index - 1]
        choose_vision_mode(model)
        last_context = load_last_context()
        if last_context is None:
            default_context = 2048 if is_big(model) else 8192
        else:
            default_context = last_context
        print("\nКонтекст - сколько памяти отводить на историю чата (KV-кэш):")
        kv_kb = model_kv_kb_per_token(model)
        for tok in (8192, 16384, 32768):
            print(f"  {tok:>6} токенов ~ {ctx_gb(tok, kv_kb):.1f} ГБ")
        print("  Можно ввести токены (8192) или ГБ с буквой G (1.5G).")
        if last_context is not None:
            print(f"  По умолчанию используется последний выбор для любой модели: {last_context} токенов.")
        context_input = input(f"Контекст [{default_context}]: ")
        context = parse_context(context_input, kv_kb) if context_input.strip() else default_context
        p = plan(model, context)
        print("\nРасчёт памяти:")
        print_plan(p)
        auto_layers = p["layers"]
        print(f"Слои на видеокарте: Enter/A/auto = расчётный максимум по фактической свободной VRAM ({auto_layers}).")
        print("  Можно ввести 0..99 вручную; если VRAM не измерена, разрешён только 0.")
        layers = parse_gpu_layers(input(f"Слои на GPU [авто {auto_layers}]: "), auto_layers)
        if not p["vram_known"] and layers > 0:
            raise ValueError("не удалось измерить VRAM через nvidia-smi; включение GPU-слоёв небезопасно")
        if p["vram_known"] and layers > auto_layers:
            if not _confirm_yes(f"Это выше расчётного безопасного предела ({auto_layers}) и может вызвать OOM. "
                                "Продолжить на свой риск? (y/N): "):
                raise ValueError("выбрано больше GPU-слоёв, чем доступно по фактической VRAM")
        selected_placement = memory_placement(model, context, layers)
        primary_ram_need = (selected_placement["cpu_model_part"]
                            + selected_placement["mmproj_size"]
                            + selected_placement["kv_ram"] + RAM_RESERVE_GB)
        if not p["ram_known"]:
            raise ValueError("не удалось измерить фактически доступную RAM; запуск модели небезопасен")
        if primary_ram_need > p["ram"]:
            raise ValueError(f"основной модели с контекстом нужно около {primary_ram_need:.1f} ГБ RAM с резервом, "
                             f"фактически доступно {p['ram']:.1f} ГБ")
        work_mode = choose_work_mode()
        saved_reviewer_cfg = _read_kv(REVIEWER_CONFIG_FILE)
        saved_reviewer_enabled = saved_reviewer_cfg.get("enabled", "0") == "1"
        saved_reviewer = next((m for m in models if m.name == saved_reviewer_cfg.get("model", "")), None)
        use_saved_reviewer = False
        selected_primary_layers = layers
        if saved_reviewer_enabled and saved_reviewer is not None:
            if _confirm_default_yes(f"\nРанее выбрана проверяющая «{saved_reviewer.name}». Запустить её и сейчас? (Y/n): "):
                cpu_placement = memory_placement(model, context, 0)
                primary_ram_need = (cpu_placement["cpu_model_part"]
                                    + cpu_placement["mmproj_size"]
                                    + cpu_placement["kv_ram"] + RAM_RESERVE_GB)
                available_ram = ram_available_gb()
                if available_ram is not None and primary_ram_need <= available_ram:
                    use_saved_reviewer = True
                    layers = 0
                    print(f"Две модели включены: основная будет в RAM/CPU; доступно RAM {available_ram:.1f} ГБ, "
                          f"для основной нужно ≈{primary_ram_need:.1f} ГБ.")
                else:
                    available_text = f"{available_ram:.1f} ГБ" if available_ram is not None else "не удалось измерить"
                    print(f"Не включаю проверяющую: основной модели на CPU нужно ≈{primary_ram_need:.1f} ГБ, "
                          f"а доступную RAM {available_text}. Оставляю обычный запуск основной.")
                    if not _stop_existing_server(REVIEWER_PORT, "Прежний проверяющий"):
                        raise ValueError("не удалось безопасно остановить прежнюю проверяющую")
                    _save_reviewer_config(False)
            else:
                if not _stop_existing_server(REVIEWER_PORT, "Прежний проверяющий"):
                    raise ValueError("не удалось безопасно остановить прежнюю проверяющую")
                _save_reviewer_config(False)
        elif saved_reviewer_enabled:
            print("Сохранённая проверяющая модель не найдена в папке models; отключаю её.")
            if not _stop_existing_server(REVIEWER_PORT, "Прежний проверяющий"):
                raise ValueError("не удалось безопасно остановить прежнюю проверяющую")
            _save_reviewer_config(False)
    except (ValueError, EOFError, KeyboardInterrupt) as exc:
        print(f"Отмена: неверный ввод ({exc}).")
        return 1

    LAST.write_text(model.name, encoding="utf-8")
    (ROOT / "agent_context.bat").write_text(f'@set "AI_CONTEXT={context}"\r\n', encoding="ascii")
    WORK_MODE_FILE.write_text(work_mode + "\n", encoding="ascii")
    _save_primary_state(model, context, layers)
    mode_label = "обычный чат" if work_mode == MODE_CHAT else "текстовые промты Animagine XL 4.0 Opt"
    args = build_args(model, context, layers, port=PRIMARY_PORT)
    print(f"\nРежим агента: {mode_label}")
    print(f"Запускаю сервер: {model.name} | контекст {context} токенов (~{model_ctx_gb(model, context):.1f} ГБ) | "
          f"слоёв на GPU: {layers} | зрение: {'вкл, mmproj CPU/RAM' if find_mmproj(model) else 'выкл'}")
    _voice_args, voice_notes = voice_model_args(port=PRIMARY_PORT)
    if voice_notes:
        for voice_note in voice_notes:
            print(f"Локальный голос: {voice_note}")
    else:
        print("Локальный голос: модели не найдены; см. VOICE_SETUP_RU.md.")
    if DRY:
        print(" ".join(args))
        return 0
    print("Окно сервера не закрывай. Агент запускай в отдельном окне (2_start_agent.bat).\n")
    ok, proc = _start_server(model, context, layers, PRIMARY_PORT, new_console=False)
    if not ok or proc is None:
        return 1
    if use_saved_reviewer:
        saved_reviewer_context = saved_reviewer_cfg.get("context", "4096")
        try:
            reviewer_context = parse_context(saved_reviewer_context)
        except ValueError:
            reviewer_context = 4096
        reviewer_server_state = _existing_server_state(REVIEWER_PORT, "Сохранённый проверяющий")
        if reviewer_server_state == "stuck":
            print("Сохранённый проверяющий не стал готовым; не запускаю второй экземпляр поверх него.")
            reviewer_layers = None
        elif reviewer_server_state == "ready" and not _stop_server(REVIEWER_PORT):
            reviewer_layers = None
        else:
            reviewer_layers, _ = _reviewer_startup_plan(saved_reviewer, reviewer_context)
        if reviewer_layers is not None:
            reviewer_ok, _ = _start_server(saved_reviewer, reviewer_context, reviewer_layers,
                                           REVIEWER_PORT, new_console=True)
            if reviewer_ok:
                _save_reviewer_config(True, saved_reviewer.name, reviewer_context, reviewer_layers)
                LAST_REVIEWER.write_text(saved_reviewer.name, encoding="utf-8")
                print(f"Сохранённая проверяющая готова на порту 5002: {saved_reviewer.name}.")
            else:
                reviewer_layers = None
        if reviewer_layers is None:
            print("Проверяющую запустить не удалось; отключаю её для этого запуска.")
            _save_reviewer_config(False)
            if selected_primary_layers > 0:
                print("Возвращаю основную модель к выбранному числу GPU-слоёв.")
                if _stop_server(PRIMARY_PORT):
                    restored, replacement = _start_server(model, context, selected_primary_layers,
                                                          PRIMARY_PORT, new_console=True)
                    if restored and replacement is not None:
                        proc = replacement
                        layers = selected_primary_layers
                        _save_primary_state(model, context, layers)
                    else:
                        return 1
                else:
                    return 1
    try:
        rc = proc.wait()
        PRIMARY_PID_FILE.unlink(missing_ok=True)
        return rc
    except KeyboardInterrupt:
        print("Останавливаю сервер…")
        try:
            proc.terminate()
        except Exception:
            pass
        return 130


if __name__ == "__main__":
    sys.exit(main())
