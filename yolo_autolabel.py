from __future__ import annotations

import base64
import json
import math
import mimetypes
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_API = "http://127.0.0.1:5001/v1"
DEFAULT_MODEL = "local-model"
SUPPORTED_IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
MAX_REQUEST_BYTES = 30 * 1024 * 1024  # KoboldCpp in the supplied config allows 32 MiB.
REQUEST_TIMEOUT = 600


def clean_path(value: str) -> Path:
    return Path(value.strip().strip('"').strip("'")).expanduser()


def ask_existing_file(label: str, suffixes: set[str] | None = None) -> Path:
    while True:
        path = clean_path(input(f"{label}: "))
        if not path.is_file():
            print("File not found. Try again.")
            continue
        if suffixes and path.suffix.lower() not in suffixes:
            print("Unsupported file type. Use: " + ", ".join(sorted(suffixes)))
            continue
        return path.resolve()


def ask_existing_dir(label: str) -> Path:
    while True:
        path = clean_path(input(f"{label}: "))
        if path.is_dir():
            return path.resolve()
        print("Folder not found. Try again.")


def default_labels_dir(images_dir: Path) -> Path:
    parts = list(images_dir.parts)
    indexes = [i for i, part in enumerate(parts) if part.lower() == "images"]
    if indexes:
        parts[indexes[-1]] = "labels"
        return Path(*parts)
    return images_dir.parent / "labels"


def parse_class_map(raw: str) -> dict[int, str]:
    result: dict[int, str] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError("Use the format 0=person, 1=car")
        key, name = item.split("=", 1)
        class_id = int(key.strip())
        name = name.strip()
        if class_id < 0 or not name:
            raise ValueError("Class IDs must be non-negative and each class needs a name")
        if class_id in result:
            raise ValueError(f"Duplicate class ID: {class_id}")
        result[class_id] = name
    if not result:
        raise ValueError("At least one class is required")
    return dict(sorted(result.items()))


def image_data_uri(path: Path) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    if mime not in {"image/jpeg", "image/png", "image/webp"}:
        raise ValueError(f"Unsupported image MIME type for {path.name}: {mime or 'unknown'}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def make_prompt(class_map: dict[int, str], example_labels: str) -> str:
    classes = ", ".join(f"{class_id}={name}" for class_id, name in class_map.items())
    sample = example_labels.strip() or "(empty label file: no objects in the example)"
    return (
        "Ты размечаешь изображения для YOLO detection (bounding boxes).\n"
        f"Классы и их ID из data.yaml: {classes}.\n"
        "В запросе два изображения: первое — уже размеченный пример; второе — новое фото.\n"
        "YOLO-метки первого изображения приведены ниже; используй их, чтобы понять соответствие классов и стиль разметки, "
        "но не копируй его координаты. Разметь на втором изображении все видимые объекты только из списка классов.\n"
        f"Метки примера:\n{sample}\n"
        "Верни только строки второго изображения в формате: class_id x_center y_center width height. "
        "Координаты нормированы от 0 до 1 относительно ширины и высоты изображения; одна строка на объект, "
        "десятичный разделитель — точка. Не добавляй пояснений, заголовков или Markdown. "
        "Не угадывай объекты и не используй классы вне списка. Если объектов нет, верни ровно: NONE."
    )


def extract_response_text(data: dict) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("API response has no choices field")
    message = choices[0].get("message", {})
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    raise ValueError("API response content is not text")


def call_qwen(api_base: str, model: str, prompt: str, example_uri: str, target_uri: str) -> str:
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": example_uri}},
                    {"type": "image_url", "image_url": {"url": target_uri}},
                ],
            }
        ],
        "temperature": 0.0,
        "max_tokens": 512,
        "stream": False,
        "cache_prompt": False,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(body) > MAX_REQUEST_BYTES:
        raise ValueError(
            f"Request is {len(body) / (1024 * 1024):.1f} MiB, above the 30 MiB safety limit. "
            "Resize the example/target images or save them as JPEG and retry."
        )
    request = Request(
        api_base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1000]
        raise RuntimeError(f"KoboldCpp HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Cannot reach KoboldCpp at {api_base}: {exc}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"KoboldCpp request timed out after {REQUEST_TIMEOUT} seconds") from exc
    return extract_response_text(data)


def parse_yolo_response(raw: str, class_ids: set[int]) -> list[str]:
    rows: list[str] = []
    cleaned = raw.replace("```txt", "").replace("```text", "").replace("```", "")
    for line in cleaned.splitlines():
        line = re.sub(r"^\s*[-*]\s+", "", line.strip())
        if not line:
            continue
        parts = re.split(r"[\s,]+", line)
        if len(parts) != 5:
            continue
        try:
            class_value = float(parts[0])
            coords = [float(value) for value in parts[1:]]
        except ValueError:
            continue
        if not class_value.is_integer():
            continue
        class_id = int(class_value)
        x_center, y_center, width, height = coords
        if class_id not in class_ids or not all(math.isfinite(v) for v in coords):
            continue
        if not (0 <= x_center <= 1 and 0 <= y_center <= 1 and 0 < width <= 1 and 0 < height <= 1):
            continue
        if (x_center - width / 2 < -0.001 or y_center - height / 2 < -0.001
                or x_center + width / 2 > 1.001 or y_center + height / 2 > 1.001):
            continue
        rows.append(
            f"{class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}"
        )

    if rows:
        return rows
    normalized = raw.strip().lower().strip(" .`\n\r\t")
    no_object_answers = {
        "none", "no objects", "no objects found", "нет объектов", "объектов нет", "пусто"
    }
    if normalized in no_object_answers:
        return []
    raise ValueError("Qwen returned no valid YOLO rows; response saved for review")


def append_error(log_path: Path, image: Path, error: str, response: str = "") -> None:
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n[{image}]\n{error}\n")
        if response:
            handle.write("Raw response:\n" + response[:5000] + "\n")


def main() -> int:
    print("=" * 64)
    print("Qwen YOLO auto-labeler — one fresh API request per image")
    print("KoboldCpp must be running with the Qwen model and its mmproj loaded.")
    print("=" * 64)

    api_base = input(f"KoboldCpp API [{DEFAULT_API}]: ").strip() or DEFAULT_API
    api_base = api_base.rstrip("/")
    if not api_base.lower().endswith("/v1"):
        api_base += "/v1"
    model = input(f"API model name [{DEFAULT_MODEL}]: ").strip() or DEFAULT_MODEL

    images_dir = ask_existing_dir("Folder with images (searched recursively)")
    example_image = ask_existing_file("Already-labeled example image", SUPPORTED_IMAGES)
    example_label = ask_existing_file("YOLO .txt file for that example", {".txt"})
    example_labels = example_label.read_text(encoding="utf-8-sig").strip()

    while True:
        raw_classes = input("Class map from data.yaml (e.g. 0=person, 1=car): ").strip()
        try:
            class_map = parse_class_map(raw_classes)
            break
        except (ValueError, TypeError) as exc:
            print(f"Invalid class map: {exc}")

    default_out = default_labels_dir(images_dir)
    raw_out = input(f"Output labels folder [{default_out}]: ").strip()
    labels_dir = clean_path(raw_out) if raw_out else default_out
    if labels_dir.resolve() == images_dir.resolve():
        print("Choose a separate labels folder; it must not be the image folder itself.")
        return 1
    labels_dir.mkdir(parents=True, exist_ok=True)

    overwrite = input("Overwrite existing label files? [y/N]: ").strip().lower() in {"y", "yes"}
    image_files = sorted(
        path for path in images_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_IMAGES
        and path.resolve() != example_image
    )
    if not image_files:
        print("No supported images found (the example image is excluded).")
        return 1

    prompt = make_prompt(class_map, example_labels)
    try:
        example_uri = image_data_uri(example_image)
    except (OSError, ValueError) as exc:
        print(f"Cannot read example image: {exc}")
        return 1

    print(f"\nImages found: {len(image_files)}")
    print(f"Labels folder: {labels_dir}")
    print("Each image gets a new request containing only the example and that image.")
    print("No previous chat history is sent; processing is sequential.\n")

    done = skipped = failed = 0
    error_log = labels_dir / "_autolabel_errors.log"
    for index, image_path in enumerate(image_files, start=1):
        relative = image_path.relative_to(images_dir)
        label_path = (labels_dir / relative).with_suffix(".txt")
        if label_path.exists() and not overwrite:
            skipped += 1
            print(f"[{index}/{len(image_files)}] SKIP existing: {relative}")
            continue

        label_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{index}/{len(image_files)}] Labeling: {relative}", flush=True)
        raw_response = ""
        try:
            target_uri = image_data_uri(image_path)
            raw_response = call_qwen(api_base, model, prompt, example_uri, target_uri)
            rows = parse_yolo_response(raw_response, set(class_map))
            label_path.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
            done += 1
            print(f"    Saved {len(rows)} box(es): {label_path}")
        except (OSError, ValueError, RuntimeError, KeyError, IndexError, TypeError) as exc:
            failed += 1
            append_error(error_log, image_path, str(exc), raw_response)
            print(f"    ERROR: {exc}; see {error_log}")

    print("\nFinished.")
    print(f"Label files written: {done}; skipped: {skipped}; failed: {failed}.")
    print(f"YOLO labels: {labels_dir}")
    if failed:
        print(f"Review errors in: {error_log}")
        return 2
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nStopped by user.")
        raise SystemExit(130)
