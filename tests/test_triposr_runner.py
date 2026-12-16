import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "triposr_runner.py"


class TripoSRRunnerTests(unittest.TestCase):
    def test_help_is_utf8_decodable(self):
        result = subprocess.run(
            [sys.executable, str(RUNNER), "--help"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn("Локальный TripoSR runner", result.stdout.decode("utf-8"))

    def test_managed_job_uses_local_paths_and_finishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner = root / "triposr_runner.py"
            shutil.copy2(RUNNER, runner)
            repo = root / "repo"
            (repo / "tsr").mkdir(parents=True)
            (repo / "tsr" / "system.py").write_text("# fake package marker\n", encoding="utf-8")
            (repo / "run.py").write_text(textwrap.dedent("""
                import argparse, os
                from pathlib import Path
                p = argparse.ArgumentParser()
                p.add_argument("image")
                p.add_argument("--pretrained-model-name-or-path")
                p.add_argument("--device")
                p.add_argument("--chunk-size")
                p.add_argument("--mc-resolution")
                p.add_argument("--output-dir")
                p.add_argument("--model-save-format", choices=("glb", "obj"))
                p.add_argument("--no-remove-bg", action="store_true")
                a = p.parse_args()
                assert os.environ.get("HF_HUB_OFFLINE") == "1"
                assert os.environ.get("TRANSFORMERS_OFFLINE") == "1"
                assert a.no_remove_bg
                model_dir = Path(a.pretrained_model_name_or_path)
                assert (model_dir / "config.yaml").is_file()
                assert (model_dir / "model.ckpt").is_file()
                out = Path(a.output_dir) / "0" / ("mesh." + a.model_save_format)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(b"fake-mesh")
                print("fake TripoSR run complete")
            """), encoding="utf-8")
            model_dir = root / "model"
            model_dir.mkdir()
            (model_dir / "config.yaml").write_text("model: test\n", encoding="utf-8")
            (model_dir / "model.ckpt").write_bytes(b"checkpoint")
            image = root / "input.png"
            image.write_bytes(b"fake image")

            start = subprocess.run(
                [sys.executable, str(runner), "start", "--image", str(image),
                 "--model-dir", str(model_dir), "--repo-dir", str(repo), "--python", sys.executable],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
            )
            self.assertEqual(start.returncode, 0, start.stdout + start.stderr)
            job_id = next(line.split("=", 1)[1] for line in start.stdout.splitlines() if line.startswith("TripoSR job_id="))

            status = subprocess.run(
                [sys.executable, str(runner), "status", job_id, "--wait", "20", "--tail", "10"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
            self.assertIn("status=succeeded", status.stdout)
            self.assertIn("fake TripoSR run complete", status.stdout)
            mesh_line = next(line for line in status.stdout.splitlines() if line.startswith("mesh="))
            mesh_path = Path(mesh_line.split("=", 1)[1])
            self.assertEqual(mesh_path.read_bytes(), b"fake-mesh")

            job_json = mesh_path.parents[3] / "jobs" / job_id / "job.json"
            state = json.loads(job_json.read_text(encoding="utf-8"))
            self.assertEqual(state["status"], "succeeded")
            self.assertEqual(state["format"], "glb")

    def test_nonempty_output_folder_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runner = root / "triposr_runner.py"
            shutil.copy2(RUNNER, runner)
            repo = root / "repo"
            (repo / "tsr").mkdir(parents=True)
            (repo / "tsr" / "system.py").write_text("# marker\n", encoding="utf-8")
            (repo / "run.py").write_text("pass\n", encoding="utf-8")
            model_dir = root / "model"
            model_dir.mkdir()
            (model_dir / "config.yaml").write_text("x\n", encoding="utf-8")
            (model_dir / "model.ckpt").write_bytes(b"x")
            image = root / "input.png"
            image.write_bytes(b"image")
            output = root / "existing"
            output.mkdir()
            sentinel = output / "keep.txt"
            sentinel.write_text("do not overwrite\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(runner), "start", "--image", str(image),
                 "--model-dir", str(model_dir), "--repo-dir", str(repo), "--python", sys.executable,
                 "--output-dir", str(output)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("должна быть пустой", result.stderr)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "do not overwrite\n")


if __name__ == "__main__":
    unittest.main()
