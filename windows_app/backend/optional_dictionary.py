"""Opt-in, data-only offline English/Russian dictionary.

The payload is fetched only after an explicit manager action, pinned to an
upstream commit, SHA-256 checked, parsed as plain text, and stored under the
application data directory. Lookup never uses the network, an LLM, or chat
history. The upstream dictionary is technical and intentionally modest in size.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import urllib.error
import urllib.request
import uuid


MODULE_ID = "english_russian_dictionary"
UPSTREAM_REPOSITORY = "vzakaznikov/english-russian-dictionary-for-programmers"
UPSTREAM_COMMIT = "cfc90b26428a735ce616abf189a505cf077e14db"
UPSTREAM_README_SHA256 = "38a3df04916828ebbad97696b08429b8faf0459e2cab8ce6132fe52329077165"
UPSTREAM_LICENSE_SHA256 = "ed5a312681e5b8fb813a29c756b507a87034bc047fbdbb995783b532a676a994"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_REPOSITORY}/tree/{UPSTREAM_COMMIT}"
API_ROOT = f"https://api.github.com/repos/{UPSTREAM_REPOSITORY}/contents"
MAX_UPSTREAM_FILE_BYTES = 64 * 1024
MAX_QUERY_CHARS = 240
MAX_DICTIONARY_BYTES = 256 * 1024
_INSTALLED_FILE_LIMITS = {
    "manifest.json": 16 * 1024, "state.json": 1024,
    "dictionary.json": MAX_DICTIONARY_BYTES, "LICENSE.txt": 8 * 1024,
    "NOTICE.md": 8 * 1024, "UPSTREAM_README.md": MAX_UPSTREAM_FILE_BYTES,
}

# First-party additions are limited, explicitly labelled, and covered by the
# repository's MIT license. They supplement (not replace) the attributed source.
PROJECT_ADDITIONS = {
    "chat": ["чат"], "message": ["сообщение"], "file": ["файл"],
    "folder": ["папка"], "directory": ["каталог", "папка"],
    "workspace": ["рабочая папка", "рабочее пространство"],
    "context": ["контекст"], "local": ["локальный", "местный"],
    "offline": ["без подключения к сети", "автономный режим"],
    "online": ["в сети", "подключённый"], "read": ["читать", "чтение"],
    "write": ["писать", "запись"], "save": ["сохранить", "сохранение"],
    "open": ["открыть", "открывать"], "close": ["закрыть", "закрывать"],
    "search": ["поиск", "искать"], "lookup": ["поиск по словарю", "найти"],
    "dictionary": ["словарь"], "translation": ["перевод"],
    "selection": ["выделение", "выделенный текст"],
    "right click": ["щелчок правой кнопкой мыши", "нажать правую кнопку мыши"],
    "copy path": ["копировать путь", "скопировать путь"],
    "permission": ["разрешение", "право доступа"],
    "approval": ["подтверждение", "одобрение"],
    "error": ["ошибка"], "unknown": ["неизвестный", "неизвестно"],
    "disabled": ["отключённый", "выключенный"],
    "install": ["установить", "установка"],
    "remove": ["убрать", "удалить", "удаление"],
    "restore": ["восстановить", "восстановление"],
    "input": ["ввод", "входные данные"], "output": ["вывод", "результат"],
    "user": ["пользователь"], "server": ["сервер"], "client": ["клиент"],
    "model": ["модель"], "network": ["сеть"], "status": ["состояние", "статус"],
    "right panel": ["правая панель"], "context menu": ["контекстное меню"],
    "offline dictionary": ["офлайн-словарь", "словарь без сети"],
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _plain_dir(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode) and not _is_reparse(path)
    except OSError:
        return False


def _plain_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode) and not _is_reparse(path)
    except OSError:
        return False


def _read_regular_file(path: Path, limit: int) -> bytes:
    """Read a bounded ordinary file and detect a path replacement while opening."""
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode)
            or getattr(before, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            or before.st_size < 0 or before.st_size > limit):
        raise OSError("Файл модуля не прошёл проверку типа или размера.")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        after = path.lstat()
        if (not stat.S_ISREG(opened.st_mode)
                or getattr(opened, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                or not stat.S_ISREG(after.st_mode)
                or getattr(after, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
                or opened.st_size > limit
                or opened.st_size != before.st_size
                or (before.st_ino and opened.st_ino and (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino))
                or (after.st_ino and before.st_ino and (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino))):
            raise OSError("Файл модуля изменился во время проверки.")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise OSError("Файл модуля превышает допустимый размер.")
    return data


def _normalize(value: str) -> str:
    value = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", value)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    value = value.replace("_", " ").replace("-", " ")
    value = re.sub(r"[^A-Za-z0-9]+", " ", value).casefold()
    return " ".join(value.split())


def _parse_markdown_dictionary(readme: str) -> dict[str, list[str]]:
    """Parse only the upstream README's small, fixed Markdown dictionary list."""
    entries: dict[str, list[str]] = {}
    in_dictionary = False
    current: list[str] = []

    def add(terms: list[str], translation: str = ""):
        for term in terms:
            term = " ".join(term.split()).strip()
            key = _normalize(term)
            if not key or len(key) > 100:
                continue
            values = entries.setdefault(term, [])
            if translation and translation not in values:
                values.append(translation)

    for line in readme.splitlines():
        if line.strip() == "## Dictionary":
            in_dictionary = True
            continue
        if not in_dictionary:
            continue
        if line.startswith("* "):
            terms = re.findall(r"\*\*([^*]+)\*\*", line)
            current = [" ".join(term.split()) for term in terms if term.strip()]
            add(current)
            continue
        if line.startswith("  - "):
            text = line[4:].strip()
            nested = re.fullmatch(r"\*\*(.+?)\*\*", text)
            if nested:
                current = [" ".join(nested.group(1).split())]
                add(current)
            elif current:
                add(current, text)
            continue
        if line.startswith("    - ") and current:
            add(current, line[6:].strip())
    if len(entries) < 30:
        raise ValueError("В словарном разделе не найден ожидаемый набор записей.")
    for term, translations in PROJECT_ADDITIONS.items():
        values = entries.setdefault(term, [])
        for translation in translations:
            if translation not in values:
                values.append(translation)
    return entries


def _github_contents(filename: str) -> bytes:
    if filename not in {"README.md", "LICENSE"}:
        raise ValueError("Недопустимый файл источника словаря.")
    url = f"{API_ROOT}/{filename}?ref={UPSTREAM_COMMIT}"
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Ai-lokai-optional-dictionary/1",
    })
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.geturl() != url or response.status != 200:
                raise OSError("Источник словаря недоступен.")
            payload = response.read(MAX_UPSTREAM_FILE_BYTES * 2 + 8192)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OSError("Не удалось получить выбранный словарь из GitHub. Проверьте сеть и попробуйте позже.") from exc
    if len(payload) > MAX_UPSTREAM_FILE_BYTES * 2 + 8192:
        raise ValueError("Ответ источника словаря превышает безопасный размер.")
    try:
        record = json.loads(payload.decode("utf-8"))
        if record.get("encoding") != "base64" or record.get("path") != filename:
            raise ValueError
        encoded = re.sub(r"\s+", "", str(record.get("content", "")))
        raw = base64.b64decode(encoded, validate=True)
    except (UnicodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("GitHub вернул некорректный файл словаря.") from exc
    if len(raw) > MAX_UPSTREAM_FILE_BYTES:
        raise ValueError("Файл источника словаря превышает безопасный размер.")
    expected = UPSTREAM_README_SHA256 if filename == "README.md" else UPSTREAM_LICENSE_SHA256
    if _sha256(raw) != expected:
        raise ValueError("SHA-256 источника не совпал с закреплённым релизом; модуль не установлен.")
    return raw


class OptionalDictionaryManager:
    """Install/remove/enable an optional plain-data module without touching chats."""

    def __init__(self, data_dir: Path | str):
        self.data_dir = Path(data_dir).expanduser().resolve(strict=False)
        self.modules_dir = self.data_dir / "modules"
        self.module_dir = self.modules_dir / MODULE_ID

    def _ensure_roots(self) -> None:
        self.modules_dir.mkdir(parents=True, exist_ok=True)
        if not _plain_dir(self.modules_dir):
            raise OSError("Каталог модулей недоступен или является ссылкой.")

    def _read_installed(self) -> tuple[dict | None, dict | None, str, dict | None]:
        if not self.module_dir.exists() and not self.module_dir.is_symlink():
            return None, None, "not_installed", None
        if not _plain_dir(self.module_dir):
            return None, None, "unsafe_path", None
        required = {"manifest.json", "state.json", "dictionary.json", "LICENSE.txt", "NOTICE.md", "UPSTREAM_README.md"}
        try:
            names = {item.name for item in self.module_dir.iterdir()}
            if names != required or any(_is_reparse(item) for item in self.module_dir.iterdir()):
                return None, None, "invalid_files", None
            paths = {name: self.module_dir / name for name in required}
            if any(not _plain_file(path) for path in paths.values()):
                return None, None, "invalid_files", None
            contents = {name: _read_regular_file(paths[name], _INSTALLED_FILE_LIMITS[name]) for name in required}
            manifest = json.loads(contents["manifest.json"].decode("utf-8"))
            state = json.loads(contents["state.json"].decode("utf-8"))
            raw = contents["dictionary.json"]
            dictionary = json.loads(raw.decode("utf-8"))
            if (not isinstance(manifest, dict) or manifest.get("module_id") != MODULE_ID
                    or manifest.get("schema") != 1 or manifest.get("license") != "MIT"
                    or manifest.get("upstream_repository") != UPSTREAM_REPOSITORY
                    or manifest.get("upstream_commit") != UPSTREAM_COMMIT
                    or manifest.get("dictionary_sha256") != _sha256(raw)
                    or manifest.get("upstream_readme_sha256") != UPSTREAM_README_SHA256
                    or manifest.get("upstream_license_sha256") != UPSTREAM_LICENSE_SHA256
                    or not isinstance(dictionary, dict)
                    or manifest.get("entry_count") != len(dictionary)
                    or _sha256(contents["UPSTREAM_README.md"]) != UPSTREAM_README_SHA256
                    or _sha256(contents["LICENSE.txt"]) != UPSTREAM_LICENSE_SHA256
                    or not isinstance(state, dict) or state.get("enabled") not in {True, False}):
                return None, None, "invalid_manifest", None
            if (not isinstance(dictionary, dict) or len(dictionary) < 30
                    or any(not isinstance(term, str) or not term or len(term) > 100
                           or not isinstance(values, list) or len(values) > 50
                           or any(not isinstance(value, str) or not value or len(value) > 500 for value in values)
                           for term, values in dictionary.items())):
                return None, None, "invalid_dictionary", None
            return manifest, state, "ok", dictionary
        except (OSError, UnicodeError, ValueError, TypeError):
            return None, None, "invalid_manifest", None

    def status(self) -> dict:
        manifest, state, reason, _dictionary = self._read_installed()
        installed = reason == "ok"
        enabled = bool(installed and state and state.get("enabled") is True)
        return {
            "id": MODULE_ID,
            "name": "Англо-русский технический словарь",
            "installed": installed,
            "enabled": enabled,
            "available": enabled,
            "entry_count": int(manifest.get("entry_count", 0)) if installed else None,
            "license": "MIT" if installed else "MIT (показывается до установки)",
            "attribution": "vzakaznikov · English-Russian Dictionary For Programmers and Software Engineers",
            "source_url": UPSTREAM_URL,
            "upstream_commit": UPSTREAM_COMMIT,
            "integrity": "SHA-256 закреплённого README.md и LICENSE" if installed else "закреплённые SHA-256 проверяются при установке",
            "reason": reason,
            "lookup_network": False,
            "lookup_uses_llm": False,
            "lookup_writes_chat": False,
            "scope": "application_data_only",
        }

    def install(self, *, restore: bool = False, confirmed: bool = False) -> dict:
        if confirmed is not True:
            raise ValueError("Установка словаря требует явного подтверждения.")
        self._ensure_roots()
        current = self.status()
        if current["installed"] and not restore:
            raise RuntimeError("Словарь уже установлен; для восстановления используйте отдельное действие.")
        if self.module_dir.exists() or self.module_dir.is_symlink():
            if not _plain_dir(self.module_dir):
                raise OSError("Каталог словаря является ссылкой или недоступен; он не изменён.")
            allowed_old = {"manifest.json", "state.json", "dictionary.json", "LICENSE.txt", "NOTICE.md", "UPSTREAM_README.md"}
            old_items = list(self.module_dir.iterdir())
            if any(item.name not in allowed_old or not _plain_file(item) for item in old_items):
                raise OSError("В каталоге словаря есть неизвестные данные; восстановление остановлено без удаления.")
        readme = _github_contents("README.md")
        license_text = _github_contents("LICENSE")
        entries = _parse_markdown_dictionary(readme.decode("utf-8"))
        serialized = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(serialized) > MAX_DICTIONARY_BYTES:
            raise ValueError("Словарный пакет превышает допустимый размер; он не установлен.")
        manifest = {
            "schema": 1, "module_id": MODULE_ID, "version": UPSTREAM_COMMIT[:12],
            "license": "MIT", "upstream_repository": UPSTREAM_REPOSITORY,
            "upstream_commit": UPSTREAM_COMMIT, "upstream_readme_sha256": UPSTREAM_README_SHA256,
            "upstream_license_sha256": UPSTREAM_LICENSE_SHA256,
            "dictionary_sha256": _sha256(serialized), "entry_count": len(entries),
            "first_party_additions_license": "MIT · Ai-lokai repository LICENSE",
        }
        notice = (
            "Optional offline dictionary data.\n\n"
            f"Upstream: {UPSTREAM_REPOSITORY}\nCommit: {UPSTREAM_COMMIT}\n"
            f"Source README SHA-256: {UPSTREAM_README_SHA256}\n"
            f"Upstream license: MIT; upstream attribution: vzakaznikov (2021).\n"
            "The upstream dictionary is technical and modest in size; translations are lookup hints, not authoritative legal or technical advice.\n\n"
            "Additional common UI terms were curated by Ai-lokai contributors and are covered by the Ai-lokai repository MIT license.\n"
            "Lookup is local after installation. The installer contacts api.github.com only after explicit user confirmation.\n"
        ).encode("utf-8")
        temporary = self.modules_dir / ("." + MODULE_ID + "-" + uuid.uuid4().hex + ".tmp")
        backup = self.modules_dir / ("." + MODULE_ID + "-" + uuid.uuid4().hex + ".old")
        temporary.mkdir(mode=0o700)
        try:
            files = {
                "dictionary.json": serialized,
                "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
                "state.json": b'{"enabled":false}\n',
                "LICENSE.txt": license_text,
                "NOTICE.md": notice,
                "UPSTREAM_README.md": readme,
            }
            for name, content in files.items():
                target = temporary / name
                with target.open("xb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
            if (self.module_dir.exists() or self.module_dir.is_symlink()):
                os.replace(self.module_dir, backup)
            try:
                os.replace(temporary, self.module_dir)
            except BaseException:
                if backup.exists() and not self.module_dir.exists():
                    os.replace(backup, self.module_dir)
                raise
            if backup.exists():
                shutil.rmtree(backup)
        finally:
            if temporary.exists():
                shutil.rmtree(temporary, ignore_errors=True)
        return self.status()

    def set_enabled(self, enabled: bool) -> dict:
        if not isinstance(enabled, bool):
            raise ValueError("Ожидалось состояние включено/выключено.")
        self._ensure_roots()
        manifest, state, reason, _dictionary = self._read_installed()
        if reason != "ok" or manifest is None or state is None:
            raise RuntimeError("Словарь не установлен или требует восстановления.")
        state["enabled"] = enabled
        target = self.module_dir / "state.json"
        temporary = self.module_dir / (".state-" + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(state, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return self.status()

    def uninstall(self, *, confirmed: bool = False) -> dict:
        if confirmed is not True:
            raise ValueError("Удаление словаря требует явного подтверждения.")
        self._ensure_roots()
        if not self.module_dir.exists() and not self.module_dir.is_symlink():
            return self.status()
        if not _plain_dir(self.module_dir):
            raise OSError("Каталог словаря является ссылкой или недоступен; он не удалён.")
        allowed = {"manifest.json", "state.json", "dictionary.json", "LICENSE.txt", "NOTICE.md", "UPSTREAM_README.md"}
        if any(item.name not in allowed or not _plain_file(item) for item in self.module_dir.iterdir()):
            raise OSError("Состав каталога словаря изменён; удаление остановлено.")
        shutil.rmtree(self.module_dir)
        return self.status()

    def lookup(self, query: str) -> dict:
        if not isinstance(query, str) or len(query) > MAX_QUERY_CHARS:
            raise ValueError("Выделите слово или короткую фразу (до 240 символов).")
        if not re.search(r"[A-Za-z]", query):
            raise ValueError("Выделите английское слово или фразу.")
        manifest, state, reason, entries = self._read_installed()
        if reason != "ok" or manifest is None or state is None or entries is None:
            raise RuntimeError("Опциональный словарь не установлен.")
        if state.get("enabled") is not True:
            raise RuntimeError("Словарь установлен, но выключен в менеджере модулей.")
        lookup: dict[str, list[dict]] = {}
        for term, translations in entries.items():
            key = _normalize(str(term))
            if key:
                lookup.setdefault(key, []).append({"term": term, "translations": translations})
        normalized = _normalize(query)
        camel = _normalize(re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", query.replace("_", " "))))
        candidates = list(dict.fromkeys(key for key in (normalized, camel) if key))
        exact = []
        for candidate in candidates:
            if candidate in lookup:
                exact = lookup[candidate]
                break
        parts = []
        if not exact and normalized:
            words = normalized.split()
            index = 0
            while index < len(words):
                matched = None
                for end in range(len(words), index, -1):
                    candidate = " ".join(words[index:end])
                    if candidate in lookup:
                        matched = (candidate, lookup[candidate])
                        break
                if matched:
                    parts.extend(matched[1])
                    index += len(matched[0].split())
                else:
                    index += 1
        matches = exact or parts
        copy_text = "\n".join(
            f"{item['term']} — {'; '.join(item['translations'])}"
            for item in matches
        )
        return {
            "query": query,
            "normalized_query": normalized,
            "exact": bool(exact),
            "matches": matches[:12],
            "copy_text": copy_text[:4000],
            "attribution": "vzakaznikov · MIT; Ai-lokai additions · MIT",
            "message": "Точное совпадение" if exact else "Точного совпадения нет; показаны найденные фрагменты" if matches else "Совпадение не найдено в установленной технической базе",
            "offline": True,
            "network_used": False,
            "llm_used": False,
            "chat_written": False,
        }
