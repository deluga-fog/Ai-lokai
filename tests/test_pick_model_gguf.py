import importlib.util
import os
import shutil
import struct
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pick_model_under_test", ROOT / "pick_model.py")
picker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(picker)
ONE_CLICK_SPEC = importlib.util.spec_from_file_location("one_click_under_test", ROOT / "one_click.py")
one_click = importlib.util.module_from_spec(ONE_CLICK_SPEC)
ONE_CLICK_SPEC.loader.exec_module(one_click)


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
    first = _tensor("blk.0.weight", first_dims, first_type, 0)
    second = _tensor("blk.1.weight", (32, 4), 1, 256)
    output = _tensor("output.weight", (32, 4), 1, 512)
    tensors = [first, second, output]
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
            # Metadata still supports exact layer count/KV estimate, while weights fall back.
            self.assertEqual(picker.model_layers(model), 2)
            self.assertFalse(picker._weight_profile(model, 2)["exact"])

    def test_quantized_ne0_must_be_block_aligned(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "invalid.gguf"
            write_test_gguf(model, invalid_quant_shape=True)
            info = picker._read_gguf_info(model)
            self.assertFalse(info["exact_layers"])
            self.assertGreater(info["invalid_tensors"], 0)

    def test_unknown_quant_uses_fallback_and_reserves_cpu_embedding(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "new_quant.gguf"
            write_test_gguf(model, unknown_quant_type=True)
            info = picker._read_gguf_info(model)
            self.assertGreater(info["unknown_types"], 0)
            placement = picker.memory_placement(model, 512, 99)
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
                # With 1.05 GiB free, the tiny test model fits only if mmproj is omitted from VRAM.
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

    def test_build_args_adds_mmprojcpu_only_when_vision_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            models_dir = root / "models"
            model, mmproj = write_test_vision_pair(models_dir)
            voice_dir = models_dir / "voice"
            voice_dir.mkdir()
            voice_config = root / "voice_models.conf"
            voice_config.write_text("enabled=0\n", encoding="utf-8")
            with (
                mock.patch.object(picker, "ROOT", root),
                mock.patch.object(picker, "MODELS", models_dir),
                mock.patch.object(picker, "VOICE_MODELS_DIR", voice_dir),
                mock.patch.object(picker, "VOICE_MODEL_CONFIG_FILE", voice_config),
                mock.patch.object(picker, "VISION_ENABLED", True),
            ):
                args = picker.build_args(model, 4096, 8, port=picker.PRIMARY_PORT)
                self.assertIn("--mmproj", args)
                self.assertEqual(args[args.index("--mmproj") + 1], str(mmproj))
                self.assertEqual(args.count("--mmprojcpu"), 1)
                with self.assertRaises(ValueError):
                    picker.build_args(model, 4096, 8, port=5002)

                with mock.patch.object(picker, "VISION_ENABLED", False):
                    args = picker.build_args(model, 4096, 8, port=picker.PRIMARY_PORT)
                    self.assertNotIn("--mmproj", args)
                    self.assertNotIn("--mmprojcpu", args)

    def test_build_args_requests_two_smartcache_slots_only_on_primary_model_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            models_dir = root / "models"
            models_dir.mkdir()
            voice_dir = models_dir / "voice"
            voice_dir.mkdir()
            voice_config = root / "voice_models.conf"
            voice_config.write_text("enabled=0\n", encoding="utf-8")
            with (
                mock.patch.object(picker, "ROOT", root),
                mock.patch.object(picker, "MODELS", models_dir),
                mock.patch.object(picker, "VOICE_MODELS_DIR", voice_dir),
                mock.patch.object(picker, "VOICE_MODEL_CONFIG_FILE", voice_config),
                mock.patch.object(picker, "VISION_ENABLED", True),
            ):
                args = picker.build_args(root / "model.gguf", 4096, 8, port=picker.PRIMARY_PORT)
                index = args.index("--smartcache")
                self.assertEqual(args[index + 1], "2")
                self.assertEqual(args.count("--smartcache"), 1)
                self.assertIn(["--port", "5001"], [args[i:i + 2] for i in range(len(args) - 1)])
                self.assertNotIn("--mmprojcpu", args)
                with self.assertRaises(ValueError):
                    picker.build_args(root / "model.gguf", 4096, 8, port=5002)


class ServerReadinessTests(unittest.TestCase):
    def test_startup_timeout_remains_six_minutes(self):
        self.assertEqual(picker.SERVER_START_TIMEOUT, 6 * 60)

    def test_readiness_probe_bypasses_system_proxy_for_loopback(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()

            def log_message(self, _format, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            proxy_env = {
                "HTTP_PROXY": "http://127.0.0.1:1",
                "http_proxy": "http://127.0.0.1:1",
                "NO_PROXY": "",
                "no_proxy": "",
            }
            with mock.patch.dict(os.environ, proxy_env):
                self.assertTrue(picker._http_ready(port, timeout=0.5))
                self.assertTrue(one_click.http_ready(port, timeout=0.5))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_wait_stops_polling_when_launched_process_exits(self):
        class ExitedProcess:
            def poll(self):
                return 2

        with (
            mock.patch.object(picker, "_http_ready", return_value=False),
            mock.patch.object(picker.time, "sleep") as sleep,
        ):
            self.assertFalse(picker._wait_http(5001, seconds=60, process=ExitedProcess()))
            sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
