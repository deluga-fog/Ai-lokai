import importlib.util
import shutil
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pick_model_under_test", ROOT / "pick_model.py")
picker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(picker)


def _gguf_string(value: str) -> bytes:
    data = value.encode("utf-8")
    return struct.pack("<Q", len(data)) + data


def _meta_string(key: str, value: str) -> bytes:
    return _gguf_string(key) + struct.pack("<I", 8) + _gguf_string(value)


def _meta_u32(key: str, value: int) -> bytes:
    return _gguf_string(key) + struct.pack("<II", 4, value)


def _tensor(name: str, dims: tuple[int, ...], tensor_type: int, offset: int) -> bytes:
    return (_gguf_string(name) + struct.pack("<I", len(dims))
            + struct.pack("<" + "Q" * len(dims), *dims)
            + struct.pack("<IQ", tensor_type, offset))


def write_test_gguf(path: Path, *, include_data: bool = True,
                    invalid_quant_shape: bool = False, unknown_quant_type: bool = False) -> None:
    metadata = [
        _meta_string("general.architecture", "llama"),
        _meta_u32("llama.block_count", 2),
        _meta_u32("llama.attention.head_count", 2),
        _meta_u32("llama.attention.head_count_kv", 1),
        _meta_u32("llama.embedding_length", 8),
        _meta_u32("general.alignment", 32),
    ]
    first_type = 39 if unknown_quant_type else (2 if invalid_quant_shape else 1)
    first_dims = (16, 64) if invalid_quant_shape else (32, 4)
    tensors = [
        _tensor("blk.0.weight", first_dims, first_type, 0),
        _tensor("blk.1.weight", (32, 4), 1, 256),
        _tensor("output.weight", (32, 4), 1, 512),
    ]
    body = (b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(metadata))
            + b"".join(metadata) + b"".join(tensors))
    data_start = ((len(body) + 31) // 32) * 32
    payload_size = 768 if include_data else 0
    path.write_bytes(body + b"\0" * (data_start - len(body)) + b"\0" * payload_size)


def write_test_vision_pair(models_dir: Path, projector_size_bytes: int = 8) -> tuple[Path, Path]:
    models_dir.mkdir(parents=True, exist_ok=True)
    model = models_dir / "Qwen3VL-4B-Instruct-Q4_K_M.gguf"
    mmproj = models_dir / "mmproj-Qwen3VL-4B-Instruct-F16.gguf"
    write_test_gguf(model)
    with mmproj.open("wb") as handle:
        handle.truncate(projector_size_bytes)
    return model, mmproj


class SharedModelCatalogTests(unittest.TestCase):
    def test_context_bounds_rounding_and_catalog_metadata(self):
        self.assertEqual((picker.CTX_MIN, picker.CTX_MAX, picker.CTX_STEP), (512, 32768, 256))
        self.assertEqual(picker.parse_context("8192"), 8192)
        self.assertEqual(picker.parse_context("4097"), 4096)
        gigabyte_context = picker.parse_context("1.5G")
        self.assertGreaterEqual(gigabyte_context, picker.CTX_MIN)
        self.assertEqual(gigabyte_context % picker.CTX_STEP, 0)
        self.assertEqual(picker.parse_context("32769"), 32768)
        with self.assertRaises(ValueError):
            picker.parse_context("33024")
        self.assertTrue(picker.is_big(Path("Qwen3VL-8B-Instruct-Q4.gguf")))
        self.assertTrue(picker.is_mmproj_file("mmproj-Qwen3VL-4B-Instruct-F16.gguf"))
        self.assertTrue(picker.is_mmproj_file("Qwen3VL-4B-Instruct.mmproj-f16.gguf"))
        self.assertIn("vision", picker.model_description(Path("Qwen3VL-4B-Instruct-Q4_K_M.gguf")))

    def test_projector_matches_normalized_model_basename(self):
        with tempfile.TemporaryDirectory() as tmp:
            models = Path(tmp)
            model, projector = write_test_vision_pair(models)
            with mock.patch.object(picker, "MODELS", models), mock.patch.object(picker, "VISION_ENABLED", True):
                self.assertEqual(picker.find_mmproj(model), projector)
                self.assertEqual(picker._mmproj_key(model.name), picker._mmproj_key(projector.name))
            self.assertIsNone(picker.find_mmproj(model, models_directory=models.parent / "missing"))


class GGUFMemoryTests(unittest.TestCase):
    def test_reads_layer_sizes_and_kv_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "synthetic.gguf"
            write_test_gguf(model)
            info = picker._read_gguf_info(model)
            self.assertTrue(info["complete_file"])
            self.assertTrue(info["exact_layers"])
            self.assertEqual(info["block_count"], 2)
            self.assertEqual(info["layer_bytes"], [256, 256])
            self.assertEqual(info["output_bytes"], 256)
            self.assertAlmostEqual(picker.model_kv_kb_per_token(model), 17 / 1024, places=8)
            placement = picker.memory_placement(model, 512, 2)
            self.assertEqual(placement["gpu_blocks"], 1)
            self.assertAlmostEqual(placement["gpu_model_part"] * 1024 ** 3, 512, delta=1)

    def test_truncated_tensor_payload_disables_exact_weight_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "truncated.gguf"
            write_test_gguf(model, include_data=False)
            info = picker._read_gguf_info(model)
            self.assertFalse(info["complete_file"])
            self.assertFalse(info["exact_layers"])
            self.assertEqual(picker.model_layers(model), 2)
            self.assertFalse(picker._weight_profile(model, 2)["exact"])

    def test_invalid_and_unknown_quantized_tensors_use_safe_fallbacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            invalid = root / "invalid.gguf"
            write_test_gguf(invalid, invalid_quant_shape=True)
            invalid_info = picker._read_gguf_info(invalid)
            self.assertFalse(invalid_info["exact_layers"])
            self.assertGreater(invalid_info["invalid_tensors"], 0)

            unknown = root / "new_quant.gguf"
            write_test_gguf(unknown, unknown_quant_type=True)
            unknown_info = picker._read_gguf_info(unknown)
            self.assertGreater(unknown_info["unknown_types"], 0)
            placement = picker.memory_placement(unknown, 512, 99)
            self.assertFalse(placement["exact_layers"])
            self.assertGreaterEqual(placement["cpu_model_part"], placement["size"] / 4)

    def test_vision_setting_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = picker.VISION_FILE
            try:
                picker.VISION_FILE = Path(tmp) / "vision_mode.txt"
                picker.save_vision_enabled(False)
                self.assertFalse(picker.load_vision_enabled())
                picker.save_vision_enabled(True)
                self.assertTrue(picker.load_vision_enabled())
            finally:
                picker.VISION_FILE = old_path

    def test_saved_vision_setting_is_loaded_on_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            copied_picker = folder / "pick_model.py"
            shutil.copy2(ROOT / "pick_model.py", copied_picker)
            (folder / "vision_mode.txt").write_text("0", encoding="ascii")
            spec = importlib.util.spec_from_file_location("pick_model_saved_vision_test", copied_picker)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertFalse(module.VISION_ENABLED)

    def test_mmproj_is_counted_in_ram_not_vram(self):
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"
            model, _mmproj = write_test_vision_pair(models_dir, 64 * 1024 * 1024)
            with (
                mock.patch.object(picker, "MODELS", models_dir),
                mock.patch.object(picker, "vram_free_gb", return_value=1.05),
                mock.patch.object(picker, "ram_available_gb", return_value=8.0),
                mock.patch.object(picker, "VISION_ENABLED", True),
            ):
                placement = picker.memory_placement(model, 512, 0)
                planned = picker.plan(model, 512)
                self.assertTrue(placement["mmproj_cpu"])
                self.assertGreater(placement["mmproj_size"], 0)
                self.assertEqual(planned["layers"], 99)
                self.assertTrue(planned["mmproj_cpu"])
                self.assertAlmostEqual(planned["gpu_part"], planned["gpu_model_part"])
                self.assertAlmostEqual(
                    planned["cpu_part"], planned["cpu_model_part"] + planned["mmproj_size"])
                self.assertAlmostEqual(
                    planned["ram_need"], planned["cpu_part"] + planned["kv_ram"] + picker.RAM_RESERVE_GB)

            with (
                mock.patch.object(picker, "MODELS", models_dir),
                mock.patch.object(picker, "vram_free_gb", return_value=1.05),
                mock.patch.object(picker, "ram_available_gb", return_value=8.0),
                mock.patch.object(picker, "VISION_ENABLED", False),
            ):
                disabled = picker.plan(model, 512)
                self.assertFalse(disabled["mmproj_cpu"])
                self.assertEqual(disabled["mmproj_size"], 0)


if __name__ == "__main__":
    unittest.main()
