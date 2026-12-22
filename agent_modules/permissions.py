# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

import glob

PERMISSION_TIMEOUT_SECONDS = 30 * 60  # один запрос подтверждения ждёт ответ максимум 30 минут

PERMISSION_TIMEOUT_CHOICE = "timeout"

WORKSPACE_DOWNLOAD_TIMEOUT = 300

WORKSPACE_DOWNLOAD_MAX_BYTES = 10 * 1024 * 1024 * 1024

WORKSPACE_TEXT_MAX_BYTES = 8 * 1024 * 1024

PERMISSIONS_FILE = RUNTIME_PATHS.permissions_file()

_PERMISSION_POLICY_LOCK = threading.RLock()

DEFAULT_DENY = [
    "Bash(rm -rf /)", "Bash(rm -rf /*)", "Bash(rm -rf ~*)", "Bash(mkfs*)",
    "Bash(dd if=*)", "Bash(shutdown*)", "Bash(reboot*)", "Bash(poweroff*)",
    "Bash(reg delete HKLM*)", "Bash(del /f /s /q c:\\*)", "Bash(rd /s /q c:\\*)",
    "Bash(format c:*)", "Bash(chmod -R 777 /*)", "Bash(:(){*)",
]

CLASS_ORDER = ["read", "check", "write", "net", "exec", "delete", "danger"]

CLASS_RU = {
    "read": "чтение — только смотрит, ничего не меняет",
    "check": "проверка — запускает проверку/компиляцию",
    "write": "запись — создаёт или меняет файлы",
    "net": "сеть — скачивает или отправляет данные",
    "exec": "выполнение кода",
    "delete": "УДАЛЕНИЕ файлов",
    "danger": "ОПАСНО — может сломать систему",
}

CMD_INFO = {
    "ls": ("read", "список файлов и папок"), "dir": ("read", "список файлов и папок"),
    "pwd": ("read", "показывает текущую папку"), "cd": ("read", "переход в другую папку"),
    "cat": ("read", "печатает содержимое файлов"), "type": ("read", "печатает содержимое файлов"),
    "head": ("read", "первые строки файла"), "tail": ("read", "последние строки файла"),
    "less": ("read", "постраничный просмотр файла"), "more": ("read", "постраничный просмотр файла"),
    "wc": ("read", "считает строки/слова/байты"), "find": ("read", "ищет файлы"),
    "grep": ("read", "ищет текст в файлах"), "egrep": ("read", "ищет текст в файлах"),
    "rg": ("read", "ищет текст в файлах"), "findstr": ("read", "ищет текст в файлах"),
    "file": ("read", "определяет тип файла"), "stat": ("read", "сведения о файле"),
    "du": ("read", "размер папок"), "df": ("read", "свободное место на дисках"),
    "tree": ("read", "дерево папок"), "md5sum": ("read", "контрольная сумма"),
    "sha256sum": ("read", "контрольная сумма"),
    "certutil": ("exec", "работа с сертификатами/файлами; может скачивать и записывать"),
    "diff": ("read", "сравнивает файлы"), "sort": ("read", "сортирует строки"),
    "uniq": ("read", "убирает повторы строк"), "cut": ("read", "вырезает колонки"),
    "awk": ("read", "обрабатывает текст"), "sed": ("read", "обрабатывает текст"),
    "echo": ("read", "печатает текст"), "whoami": ("read", "имя пользователя"),
    "hostname": ("read", "имя машины"), "date": ("read", "дата и время"),
    "uname": ("read", "сведения о системе"), "env": ("read", "переменные окружения"),
    "set": ("read", "переменные окружения"), "tasklist": ("read", "список процессов"),
    "ps": ("read", "список процессов"), "netstat": ("read", "сетевые соединения"),
    "systeminfo": ("read", "сведения о системе"), "nvidia-smi": ("read", "состояние видеокарты"),
    "mkdir": ("write", "создаёт папку"), "md": ("write", "создаёт папку"),
    "touch": ("write", "создаёт пустой файл"), "cp": ("write", "копирует"),
    "copy": ("write", "копирует"), "xcopy": ("write", "копирует"), "robocopy": ("write", "копирует"),
    "mv": ("write", "перемещает/переименовывает"), "move": ("write", "перемещает"),
    "ren": ("write", "переименовывает"), "tee": ("write", "пишет и в файл, и на экран"),
    "ln": ("write", "создаёт ссылку"), "rm": ("delete", "УДАЛЯЕТ файлы"),
    "del": ("delete", "УДАЛЯЕТ файлы"), "erase": ("delete", "УДАЛЯЕТ файлы"),
    "rmdir": ("delete", "УДАЛЯЕТ папку"), "rd": ("delete", "УДАЛЯЕТ папку"),
    "unlink": ("delete", "УДАЛЯЕТ файл"), "shred": ("delete", "УНИЧТОЖАЕТ файл"),
    "curl": ("net", "качает/отправляет по сети"), "wget": ("net", "качает из сети"),
    "ssh": ("net", "подключается к другой машине"), "scp": ("net", "копирует по сети"),
    "rsync": ("net", "синхронизирует по сети"), "pip": ("net", "ставит пакеты Python"),
    "pip3": ("net", "ставит пакеты Python"), "winget": ("net", "ставит программы"),
    "choco": ("net", "ставит программы"), "apt": ("net", "ставит пакеты"),
    "pkg": ("net", "ставит пакеты"), "git": ("read", "работа с репозиторием"),
    "unzip": ("write", "распаковывает архив"), "zip": ("write", "создаёт архив"),
    "tar": ("write", "работает с архивом"), "gzip": ("write", "сжимает файл"),
    "gunzip": ("write", "распаковывает .gz"), "7z": ("write", "работает с архивом"),
    "7za": ("write", "работает с архивом"), "xz": ("write", "сжимает файл"),
    "bzip2": ("write", "сжимает файл"), "unrar": ("write", "распаковывает архив"),
    "python": ("exec", "запускает код Python"), "python3": ("exec", "запускает код Python"),
    "py": ("exec", "запускает код Python"), "node": ("exec", "запускает код Node"),
    "bash": ("exec", "запускает shell-скрипт"), "sh": ("exec", "запускает shell-скрипт"),
    "cmd": ("exec", "запускает cmd-команды"), "powershell": ("exec", "запускает PowerShell"),
    "pwsh": ("exec", "запускает PowerShell"), "sudo": ("danger", "повышает права"),
    "su": ("danger", "повышает права"), "runas": ("danger", "повышает права"),
}

SENSITIVE_HINTS = (".ssh", "id_rsa", "id_ed25519", ".env", "credentials", "cookies",
                   "login data", "appdata", ".aws", ".netrc", ".git-credentials",
                   "wallet", "secret", "password", "token")

GIT_READ = {"status", "log", "diff", "show", "branch", "remote", "tag", "describe",
            "blame", "ls-files", "rev-parse", "config"}

GIT_WRITE = {"add", "commit", "stash", "restore", "checkout", "switch", "merge", "rebase"}

GIT_NET = {"push", "pull", "fetch", "clone", "submodule"}

GIT_DELETE = {"reset", "clean", "rm"}

def _load_policy() -> dict:
    with _PERMISSION_POLICY_LOCK:
        data = {}
        try:
            raw = PERMISSIONS_FILE.read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        pol = {"allow": [str(x) for x in (data.get("allow") or [])],
               "ask": [str(x) for x in (data.get("ask") or [])],
               "deny": [str(x) for x in (data.get("deny") or [])]}
        return pol

def _save_policy(pol: dict) -> str:
    with _PERMISSION_POLICY_LOCK:
        data = {
            "_комментарий": ("Правила как в Claude Code: проверяются deny -> ask -> allow, "
                            "первое совпадение выигрывает. Примеры: "
                            "\"class:read\" (все команды чтения), \"Bash(ls *)\", "
                            "\"Bash(git status)\", \"class:delete\" в deny."),
            "allow": pol["allow"],
            "ask": pol["ask"],
            "deny": [r for r in pol["deny"] if r not in DEFAULT_DENY],
        }
        try:
            PERMISSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = PERMISSIONS_FILE.with_name(PERMISSIONS_FILE.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, PERMISSIONS_FILE)
            return ""
        except OSError as e:
            return f"не смог записать {PERMISSIONS_FILE}: {e}"

def update_user_permission_policy(action: str, effect: str = "", rule: str = "") -> dict:
    """Apply only conservative Desktop permission changes.

    The UI may add class-wide ask/deny rules or revoke an allow rule. It cannot
    add grants or remove asks/denies, and the permanent DEFAULT_DENY remains
    outside this editable policy. Malformed files are never overwritten.
    """
    if not isinstance(action, str) or not isinstance(effect, str) or not isinstance(rule, str):
        raise ValueError("invalid policy update")
    if len(rule) > _PERMISSION_RULE_MAX_CHARS or any(ord(ch) < 32 for ch in rule):
        raise ValueError("invalid permission rule")
    with _PERMISSION_POLICY_LOCK:
        try:
            if PERMISSIONS_FILE.stat().st_size > _PERMISSION_POLICY_MAX_BYTES:
                raise ValueError("permission policy exceeds safe size")
            raw_text = PERMISSIONS_FILE.read_text(encoding="utf-8")
        except FileNotFoundError:
            raw = {}
        except OSError as exc:
            raise OSError("permission policy unavailable") from exc
        else:
            if len(raw_text.encode("utf-8")) > _PERMISSION_POLICY_MAX_BYTES:
                raise ValueError("permission policy exceeds safe size")
            try:
                raw = json.loads(raw_text)
            except (TypeError, ValueError) as exc:
                raise ValueError("permission policy is malformed; refusing to overwrite") from exc
            if not isinstance(raw, dict):
                raise ValueError("permission policy is malformed; refusing to overwrite")
        policy = {}
        for key in ("allow", "ask", "deny"):
            value = raw.get(key, [])
            if not isinstance(value, list) or len(value) > 500 or any(
                    not isinstance(item, str) or len(item) > _PERMISSION_RULE_MAX_CHARS
                    or any(ord(ch) < 32 for ch in item) for item in value):
                raise ValueError("permission policy is malformed; refusing to overwrite")
            policy[key] = list(value)

        if action == "add_restriction":
            if effect not in ("ask", "deny"):
                raise ValueError("Desktop can only add ask/deny rules")
            classes = set(CLASS_ORDER)
            if rule not in {"class:" + name for name in classes}:
                raise ValueError("Only known class rules can be added from Desktop")
            if rule not in policy[effect]:
                if len(policy[effect]) >= 500:
                    raise ValueError("permission policy has reached its rule limit")
                policy[effect].append(rule)
        elif action == "revoke_allow":
            if effect or not rule or rule not in policy["allow"]:
                raise ValueError("allow rule not found")
            policy["allow"] = [item for item in policy["allow"] if item != rule]
        else:
            raise ValueError("unsupported permission policy operation")

        error = _save_policy(policy)
        if error:
            raise OSError("permission policy could not be saved")
        return policy

def _cmd_exe_quoting() -> bool:
    """True, когда строку команд исполняет cmd.exe (Windows).

    В cmd.exe кавычки только двойные, а экран — символ ^; в sh (POSIX) кавычки
    оба вида, экран — обратный слеш. Отдельная функция, чтобы это можно было
    проверить в тестах на любой ОС.
    """
    return os.name == "nt"

def _split_subcommands(command: str) -> list:
    """Делит строку на подкоманды по операторам оболочки &, &&, ||, ;, | и переводам строк.

    Кавычки и экранирование разбираются по правилам той оболочки, которая реально
    исполнит строку (cmd.exe или sh). Иначе `echo 'x & del file'` в cmd.exe скрыла бы
    del от проверки разрешений, хотя cmd.exe исполнит все три команды.
    """
    windows = _cmd_exe_quoting()
    quote_chars = '"' if windows else "'\""
    parts, buf, i, in_q = [], [], 0, None
    while i < len(command):
        ch = command[i]
        nxt = command[i + 1] if i + 1 < len(command) else ""
        if in_q:
            buf.append(ch)
            if not windows and ch == "\\" and in_q == '"' and nxt:
                # sh: внутри двойных кавычек обратный слеш экранирует " и \.
                buf.append(nxt)
                i += 2
                continue
            if ch == in_q:
                in_q = None
            i += 1
            continue
        if ch == "^" and windows and nxt:
            # cmd.exe: ^ снимает особое значение со следующего символа (^&, ^", ^| …).
            buf.append(ch)
            buf.append(nxt)
            i += 2
            continue
        if ch == "\\" and not windows and nxt:
            # sh: обратный слеш экранирует следующий символ, в том числе & ; | " '
            buf.append(ch)
            buf.append(nxt)
            i += 2
            continue
        if ch in quote_chars:
            in_q = ch
            buf.append(ch)
            i += 1
            continue
        two = command[i:i + 2]
        if two in ("&&", "||"):
            parts.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch == "&" and not windows and nxt == ">":
            # bash: &> file и &>> file — перенаправление обоих потоков, не разделитель.
            buf.append(ch)
            buf.append(nxt)
            i += 2
            continue
        if ch == "&" and buf and buf[-1] == ">":
            # 2>&1, 1>&2, >&- — дублирование дескриптора, а не разделитель команд.
            buf.append(ch)
            i += 1
            while i < len(command) and (command[i].isdigit() or command[i] == "-"):
                buf.append(command[i])
                i += 1
            continue
        if ch in ";|&\n":
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]

def _prog_and_args(sub: str):
    try:
        toks = shlex.split(sub, posix=("\\" not in sub))
    except ValueError:
        toks = sub.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks = toks[1:]  # FOO=bar cmd ...
    if not toks:
        return "", []
    prog = os.path.basename(toks[0].replace("\\", "/")).lower()
    if prog.endswith(".exe"):
        prog = prog[:-4]
    return prog, toks[1:]

def _leading_env_assignment_prefix(sub: str) -> bool:
    """Return whether a shell-style NAME=value prefix precedes the command.

    _prog_and_args intentionally skips assignments to identify the eventual program,
    but doing so for authorization hid PATH overrides from the classifier.
    """
    try:
        tokens = shlex.split(sub, posix=("\\\\" not in sub))
    except ValueError:
        tokens = sub.split()
    return bool(len(tokens) > 1 and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]))

def _windows_local_command_shadow(sub: str, prog: str,
                                  workspace_dir: Path | str | None = None,
                                  command_cwd: Path | None = None,
                                  cwd_known: bool = True) -> bool:
    """Detect PATHEXT executables in the command's actual cwd that shadow a read command."""
    if not _cmd_exe_quoting() or not prog:
        return False
    if not cwd_known:
        return True  # an unknown cwd cannot be trusted for PATH/PATHEXT resolution
    try:
        tokens = shlex.split(sub, posix=False)
    except ValueError:
        tokens = sub.split()
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        tokens.pop(0)
    if not tokens:
        return False
    raw_program = tokens[0].strip('"').strip("'")
    if any(separator in raw_program for separator in ("/", "\\")) or ":" in raw_program:
        return False  # Explicit paths are classified as code execution below.
    raw_stem, _extension = os.path.splitext(os.path.basename(raw_program))
    if raw_stem.casefold() != prog.casefold():
        return False
    extensions = (".bat", ".cmd", ".com", ".exe", ".ps1", ".vbs", ".vbe",
                  ".js", ".jse", ".wsf", ".wsh", ".msc")
    candidates = {f"{prog}{extension}".casefold() for extension in extensions}
    try:
        root = Path(command_cwd).expanduser().resolve() if command_cwd is not None else _workspace_path(workspace_dir)
        return any(entry.name.casefold() in candidates and entry.is_file()
                   for entry in root.iterdir())
    except OSError:
        # If cwd cannot be inspected, fail closed rather than trusting shell lookup.
        return True

def _uniq_output_operand(args: list[str]) -> str | None:
    """Return GNU uniq's optional second file operand, if present."""
    operands = []
    value_flags = {"-f", "--skip-fields", "-s", "--skip-chars", "-w", "--check-chars"}
    skip_next = False
    end_options = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if not end_options and arg == "--":
            end_options = True
            continue
        if not end_options and arg in value_flags:
            skip_next = True
            continue
        if not end_options and any(arg.startswith(flag + "=") for flag in
                                   ("--skip-fields", "--skip-chars", "--check-chars")):
            continue
        if not end_options and len(arg) > 2 and arg.startswith(("-f", "-s", "-w")):
            continue  # attached numeric option value, e.g. -f2
        if not end_options and arg.startswith("-") and arg != "-":
            continue
        operands.append(arg)
    return operands[1] if len(operands) >= 2 else None


_SORT_SAFE_SHORT_FLAGS = frozenset({
    "b", "c", "C", "d", "f", "g", "h", "i", "M", "m", "n", "R", "r", "s", "u", "V",
})
_SORT_SAFE_LONG_FLAGS = frozenset({
    "--check", "--dictionary-order", "--general-numeric-sort", "--human-numeric-sort",
    "--ignore-case", "--ignore-leading-blanks", "--ignore-nonprinting", "--merge",
    "--month-sort", "--numeric-sort", "--random-sort", "--reverse", "--stable",
    "--unique", "--version-sort",
})

_TREE_SAFE_SHORT_FLAGS = frozenset({
    "a", "C", "d", "D", "f", "F", "g", "h", "i", "n", "p", "q", "s", "u", "x",
})
_TREE_SAFE_VALUE_OPTIONS = frozenset({"L", "P", "I"})
_TREE_SAFE_LONG_FLAGS = frozenset({"--dirsfirst", "--noreport"})

_LESS_SAFE_SHORT_FLAGS = frozenset({
    "a", "c", "d", "e", "E", "f", "F", "g", "G", "i", "I", "m", "M", "n", "N",
    "q", "Q", "r", "R", "s", "S", "u", "U", "w", "W", "X",
})
_LESS_SAFE_LONG_FLAGS = frozenset({
    "--chop-long-lines", "--ignore-case", "--IGNORE-CASE", "--LINE-NUMBERS",
    "--no-init", "--no-keypad", "--quiet", "--quit-at-eof", "--quit-if-one-screen",
    "--RAW-CONTROL-CHARS", "--silent",
})


def _option_risk(prog: str, args: list[str]) -> tuple[str, str] | None:
    """Require review for output options and every flag outside a small read-only allowlist."""
    if prog not in {"sort", "tree", "less"}:
        return None
    end_options = False
    i = 0
    while i < len(args):
        arg = str(args[i]).strip('"').strip("'")
        low = arg.lower()
        if end_options:
            i += 1
            continue
        if arg == "--":
            end_options = True
            i += 1
            continue

        if prog == "sort":
            if low.startswith("--out"):
                return "write", "sort записывает результат в файл"
            if arg.startswith("/") and arg != "/":
                if low.startswith("/o"):
                    return "write", "sort записывает результат в файл"
                return "exec", "неперечисленный параметр sort требует проверки"
            if arg.startswith("--"):
                name, equal, value = arg.partition("=")
                if name in _SORT_SAFE_LONG_FLAGS:
                    if equal and name != "--check":
                        return "exec", "неперечисленный параметр sort требует проверки"
                    if name == "--check" and equal and value.lower() not in {"quiet", "diagnose-first"}:
                        return "exec", "неперечисленный параметр sort требует проверки"
                    i += 1
                    continue
                if name in {"--key", "--field-separator", "--buffer-size", "--parallel"}:
                    if equal:
                        if not value:
                            return "exec", "неперечисленный параметр sort требует проверки"
                    else:
                        if i + 1 >= len(args):
                            return "exec", "неперечисленный параметр sort требует проверки"
                        i += 1
                    i += 1
                    continue
                return "exec", "неперечисленный параметр sort требует проверки"
            if arg.startswith("-") and arg != "-":
                cluster = arg[1:]
                j = 0
                while j < len(cluster):
                    flag = cluster[j]
                    if flag == "o":
                        return "write", "sort записывает результат в файл"
                    if flag in _SORT_SAFE_SHORT_FLAGS:
                        j += 1
                        continue
                    if flag in {"k", "t"}:
                        if j + 1 == len(cluster):
                            if i + 1 >= len(args):
                                return "exec", "неперечисленный параметр sort требует проверки"
                            i += 1
                        break  # the rest of a short option is its value
                    return "exec", "неперечисленный параметр sort требует проверки"
                i += 1
                continue
            i += 1
            continue

        if prog == "tree":
            if low == "-o" or low.startswith("-o") or low == "--output" or low.startswith("--output="):
                return "write", "tree может записывать дерево в файл"
            if arg.startswith("/") and arg != "/":
                if low.startswith("/o"):
                    return "write", "tree может записывать дерево в файл"
                return "exec", "неперечисленный параметр tree требует проверки"
            if arg.startswith("--"):
                name, equal, value = arg.partition("=")
                if name in _TREE_SAFE_LONG_FLAGS and not equal:
                    i += 1
                    continue
                if name in {"--charset", "--filelimit"}:
                    if equal:
                        if not value:
                            return "exec", "неперечисленный параметр tree требует проверки"
                    else:
                        if i + 1 >= len(args):
                            return "exec", "неперечисленный параметр tree требует проверки"
                        i += 1
                    i += 1
                    continue
                return "exec", "неперечисленный параметр tree требует проверки"
            if arg.startswith("-") and arg != "-":
                cluster = arg[1:]
                j = 0
                while j < len(cluster):
                    flag = cluster[j]
                    if flag == "o":
                        return "write", "tree может записывать дерево в файл"
                    if flag in _TREE_SAFE_SHORT_FLAGS:
                        j += 1
                        continue
                    if flag in _TREE_SAFE_VALUE_OPTIONS:
                        if j + 1 == len(cluster):
                            if i + 1 >= len(args):
                                return "exec", "неперечисленный параметр tree требует проверки"
                            i += 1
                        break
                    return "exec", "неперечисленный параметр tree требует проверки"
                i += 1
                continue
            i += 1
            continue

        # less: -o/-O and --log-file write a copy of the displayed input.
        if low == "--log-file" or low.startswith("--log-file="):
            return "write", "less записывает просмотренные данные в файл"
        if arg.startswith("/") and arg != "/":
            if low.startswith("/o"):
                return "write", "less записывает просмотренные данные в файл"
            return "exec", "неперечисленный параметр less требует проверки"
        if arg.startswith("--"):
            if arg in _LESS_SAFE_LONG_FLAGS:
                i += 1
                continue
            return "exec", "неперечисленный параметр less требует проверки"
        if arg.startswith("-") and arg != "-":
            cluster = arg[1:]
            for flag in cluster:
                if flag in {"o", "O"}:
                    return "write", "less записывает просмотренные данные в файл"
                if flag not in _LESS_SAFE_SHORT_FLAGS:
                    return "exec", "неперечисленный параметр less требует проверки"
            i += 1
            continue
        if arg.startswith("+"):
            return "exec", "стартовая команда less требует проверки"
        i += 1
    return None

def _classify_sub(sub: str, workspace_dir: Path | str | None = None,
                  command_cwd: Path | None = None, cwd_known: bool = True):
    prog, args = _prog_and_args(sub)
    if not prog:
        return "", "read", "пустая команда"
    low = [a.lower() for a in args]
    cls, desc = CMD_INFO.get(prog, ("exec", "внешняя программа (класс не известен)"))
    if prog == "git" and low:
        i = 0
        takes_value = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
        while i < len(low):
            token = low[i].strip('"')
            if token in takes_value:
                i += 2
            elif token.startswith(("--git-dir=", "--work-tree=", "--namespace=", "--exec-path=", "--config-env=")):
                i += 1
            elif token.startswith("-c") and len(token) > 2:
                i += 1
            elif token.startswith("-c") or token.startswith("-") and token != "-":
                i += 1
            else:
                break
        sub_cmd = low[i].strip('"') if i < len(low) else ""
        if sub_cmd in GIT_READ:
            cls, desc = "read", f"git {sub_cmd} — смотрит состояние репозитория"
            if sub_cmd == "config":
                config_args = low[i + 1:]
                mutating = {"--add", "--replace-all", "--unset", "--unset-all",
                            "--remove-section", "--rename-section", "--edit"}
                if any(a in mutating for a in config_args):
                    cls, desc = "write", "git config меняет конфигурационный файл"
                else:
                    operands = [a for a in config_args if not a.startswith("-")]
                    if len(operands) >= 2:
                        cls, desc = "write", "git config меняет конфигурационный файл"
        elif sub_cmd in GIT_WRITE:
            cls, desc = "write", f"git {sub_cmd} — меняет репозиторий"
        elif sub_cmd in GIT_NET:
            cls, desc = "net", f"git {sub_cmd} — обмен с удалённым репозиторием"
        elif sub_cmd in GIT_DELETE:
            cls, desc = "delete", f"git {sub_cmd} — может потерять изменения"
        elif sub_cmd not in {"help", "--help", "--version", "version"}:
            cls, desc = "exec", f"git {sub_cmd} — неизвестная/непроверенная команда"
    if prog in ("python", "python3", "py") and len(low) == 1 and low[0] in ("--version", "-v", "-h", "--help"):
        cls, desc = "read", "показывает справку или версию Python"
    if prog in ("python", "python3", "py") and "-m" in low:
        idx = low.index("-m")
        module = low[idx + 1] if idx + 1 < len(low) else ""
        if module == "py_compile":
            cls, desc = "check", "компилирует файл .py (создаёт только .pyc)"
        elif module in ("pytest", "unittest"):
            cls, desc = "exec", f"запускает тесты ({module})"
    if prog == "sed":
        if any(a == "-i" or a.startswith("-i") for a in args):
            cls, desc = "write", "sed -i — меняет файл на месте"
        elif re.search(r"(?:^|[;{}])\s*w\S*", " ".join(args), re.IGNORECASE):
            cls, desc = "write", "sed-команда w может записывать в файл"
    if prog in {"sort", "tree", "less"} and cls == "read":
        risk = _option_risk(prog, args)
        if risk:
            cls, desc = risk
    if prog == "uniq" and (_uniq_output_operand(args) is not None or any(
            a in {"-o", "--output"} or a.startswith(("-o", "--output=")) for a in low)):
        cls, desc = "write", "uniq записывает результат в файл"
    if prog == "rg" and any(a == "--pre" or a.startswith("--pre=") for a in low):
        cls, desc = "exec", "rg --pre запускает внешнюю программу для обработки совпадений"
    if prog == "nvidia-smi" and any(
            a in {"-f", "--filename", "--output-file"}
            or a.startswith(("--filename=", "--output-file=", "-f="))
            for a in low):
        cls, desc = "write", "nvidia-smi записывает вывод в файл"
    if cls == "read":
        follows_outside_links = (
            (prog == "find" and ("-follow" in low or any(
                a.startswith("-") and not a.startswith("--") and "L" in a[1:] for a in args)))
            or (prog == "rg" and ("--follow" in low or any(
                a.startswith("-") and not a.startswith("--") and "L" in a[1:] for a in args)))
            or (prog in {"grep", "egrep"} and ("--dereference-recursive" in low or any(
                a.startswith("-") and not a.startswith("--") and "R" in a[1:] for a in args)))
            or (prog in {"ls", "dir"} and ("--dereference" in low or any(
                a.startswith("-") and not a.startswith("--") and "L" in a[1:] for a in args)))
            or (prog == "du" and ("--dereference" in low or "--dereference-args" in low or any(
                a.startswith("-") and not a.startswith("--") and "L" in a[1:] for a in args)))
        )
        if follows_outside_links:
            cls, desc = "exec", f"{prog} follows symbolic links and may read outside the chat folder"
    if prog == "find" and any(a == "-files0-from" or a.startswith(("-files0-from=", "--files0-from")) for a in low):
        cls, desc = "exec", "find читает список путей из файла и требует отдельной проверки"
    if prog == "find" and "-delete" in low:
        cls, desc = "delete", "find -delete — удаляет найденные файлы"
    elif prog == "find" and any(a.startswith(("-fprint", "-fls")) for a in low):
        cls, desc = "write", "find может записывать список в файл"
    elif prog == "find" and any(a in ("-exec", "-execdir", "-ok", "-okdir") for a in low):
        cls, desc = "exec", "find запускает вложенные команды с непроверяемыми побочными эффектами"
    if prog == "awk" and re.search(r"\bsystem\s*\(|>>?", sub, re.IGNORECASE):
        cls, desc = "exec", "awk может запускать вложенные команды или записывать в файл"
    if prog == "certutil":
        # Большинство режимов certutil (urlcache, decode, importpfx, addstore, delstore…)
        # скачивают файлы или меняют хранилище сертификатов. Без вопроса разрешён
        # только расчёт хэша существующего файла — он ничего не пишет и не ходит в сеть.
        if low and low[0] == "-hashfile":
            cls, desc = "read", "certutil -hashfile считает контрольную сумму файла"
        else:
            cls, desc = "exec", "certutil может скачивать файлы и менять сертификаты/файлы"
    if prog in ("echo", "printf") and re.search(r"(?<![0-9&])>>?\s*\S", sub):
        cls, desc = "write", "запись в файл через >"
    if prog == "curl" and re.search(r"\|\s*(ba)?sh", sub):
        cls, desc = "danger", "curl | sh — запуск скачанного кода"
    if prog in ("sudo", "su", "runas"):
        cls, desc = "danger", "повышение прав администратора"
    # These commonly hide another executable or interpret an embedded program.
    if prog in {"env", "set"}:
        cls, desc = "exec", f"{prog} раскрывает или меняет переменные окружения"
    if prog in ("awk", "sed") and cls == "read":
        cls, desc = "exec", f"{prog} интерпретирует программу и может иметь побочные эффекты"
    if prog == "sort" and cls == "read" and any(a.lower().startswith("--compress-program") for a in args):
        cls, desc = "exec", "sort может запускать внешнюю программу сжатия"
    if prog == "git" and cls == "read" and not (len(low) == 1 and low[0] in ("--version", "version")):
        cls, desc = "exec", "git может запускать хуки и программы из конфигурации"
    try:
        raw_tokens = shlex.split(sub, posix=("\\\\" not in sub))
    except ValueError:
        raw_tokens = sub.split()
    while raw_tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", raw_tokens[0]):
        raw_tokens.pop(0)
    raw_program = raw_tokens[0].strip('"').strip("'") if raw_tokens else ""
    if raw_program and cls in ("read", "check") and ("/" in raw_program or "\\" in raw_program):
        cls, desc = "exec", "программа указана явным путём и может быть скриптом"
    if _leading_env_assignment_prefix(sub):
        cls, desc = "exec", "префикс переменной окружения может изменить PATH и подменить программу"
    elif cls in ("read", "check") and _windows_local_command_shadow(
            sub, prog, workspace_dir, command_cwd=command_cwd, cwd_known=cwd_known):
        cls, desc = "exec", "исполняемый файл в рабочей папке может подменить безопасную команду чтения"
    return prog, cls, desc

def _danger_reasons(command: str, parts) -> list:
    c = command.lower()
    reasons = []
    checks = [
        (r"rm\s+(-[a-z]*[rf][a-z]*\s+)+(/|~|\*|/\*)", "рекурсивное удаление корня или дома"),
        (r"--no-preserve-root", "удаление с --no-preserve-root"),
        (r"\bmkfs\b|\bformat\s+[a-z]:", "форматирование диска"),
        (r"\bdd\b.*of=/dev/", "запись напрямую на диск"),
        (r"\bshutdown\b|\breboot\b|\bpoweroff\b|\bhalt\b", "выключение/перезагрузка машины"),
        (r"\btaskkill\b.*\b/im\b", "принудительное убийство процессов"),
        (r"\breg\s+delete\b", "удаление веток реестра"),
        (r"\bdel\s+/[fsq].*\bc:\\", "удаление файлов на системном диске"),
        (r"\brd\s+/s.*\bc:\\", "удаление папок на системном диске"),
        (r":\(\)\s*\{.*:\|\:&", "fork-бомба"),
        (r"(curl|wget)[^|]*\|\s*(sudo\s+)?(ba|z)?sh", "запуск скачанного из сети скрипта"),
        (r"\bchmod\s+-R\s+777\s+/", "открытие прав на весь диск"),
    ]
    for pattern, why in checks:
        if re.search(pattern, c):
            reasons.append(why)
    return reasons

def _workspace_path(workspace_dir: Path | str | None = None) -> Path:
    return Path(workspace_dir or AGENT_WORKSPACE_DIR).expanduser().resolve()

def _path_is_within_workspace(path: Path, workspace_dir: Path | str | None = None) -> bool:
    """Resolve links and compare normalized paths so aliases cannot silently escape the chat cwd."""
    try:
        root = os.path.normcase(str(_workspace_path(workspace_dir)))
        candidate = os.path.normcase(str(path.resolve(strict=False)))
        return os.path.commonpath([root, candidate]) == root
    except (OSError, ValueError):
        return False

def _clean_path_token(value: str) -> str:
    return os.path.expandvars(os.path.expanduser(str(value).strip().strip('"').strip("'").rstrip(",;")))

def _resolved_workspace_target(value: str, workspace_dir: Path | str | None = None) -> Path | None:
    token = _clean_path_token(value)
    if not token or token in ("&1", "&2", "NUL", "nul", "/dev/null"):
        return None
    # Unresolved shell variables may expand to an absolute path only at execution time.
    if re.search(r"\$|%[A-Za-z_][A-Za-z0-9_]*%|![A-Za-z_][A-Za-z0-9_]*!", token):
        return None
    path = Path(token)
    if not path.is_absolute():
        path = _workspace_path(workspace_dir) / path
    try:
        return path.resolve(strict=False)
    except OSError:
        return path.absolute()

def _command_write_targets(sub: str, prog: str, workspace_dir: Path | str | None = None) -> list[str]:
    """Best-effort output path extraction for common file-mutating commands."""
    try:
        _parsed_prog, args = _prog_and_args(sub)
    except Exception:
        args = sub.split()[1:]

    targets: list[str] = []
    redir = re.compile(r"(?<![<>])(?:[0-9]+)?(?:<>|>>|>)\s*(\"[^\"]*\"|'[^']*'|[^\s;&|]+)")
    for match in redir.finditer(sub):
        token = _clean_path_token(match.group(1))
        if token and not token.startswith("&"):
            targets.append(token)

    output_flags = {"-o", "--output", "--output-dir", "--out", "-d", "--directory", "-c", "-C",
                    "-t", "--target-directory"}
    positional: list[str] = []
    skip_next = False
    for arg in args:
        token = _clean_path_token(arg)
        low = token.lower()
        if skip_next:
            targets.append(token)
            skip_next = False
            continue
        if prog == "nvidia-smi" and low in {"-f", "--filename", "--output-file"}:
            skip_next = True
            continue
        if prog == "nvidia-smi" and low.startswith(("--filename=", "--output-file=", "-f=")):
            targets.append(token.split("=", 1)[1])
            continue
        if low in output_flags:
            skip_next = True
            continue
        if low.startswith(("--output=", "--output-dir=", "--target-directory=", "--directory=")):
            targets.append(token.split("=", 1)[1])
            continue
        if prog == "sort" and low.startswith("-o") and len(token) > 2:
            targets.append(token[2:])
            continue
        if prog in {"cp", "mv", "move"} and low.startswith("-t") and len(token) > 2:
            targets.append(token[2:])
            continue
        if prog == "tar" and token.startswith("-C") and len(token) > 2:
            targets.append(token[2:])
            continue
        if prog in ("7z", "7za") and low.startswith("-o") and len(token) > 2:
            targets.append(token[2:])
            continue
        if prog == "tar" and low == "-f":
            skip_next = True
            continue
        if arg.startswith("-") and arg != "-":
            continue
        if os.name == "nt" and re.fullmatch(r"/[A-Za-z][A-Za-z0-9-]*", arg):
            continue
        positional.append(token)

    if prog in {"mkdir", "md", "touch", "rm", "del", "erase", "rd", "rmdir", "unlink", "shred"}:
        targets.extend(positional)
    elif prog in {"cp", "copy", "xcopy", "ln"}:
        if positional:
            targets.append(positional[-1])
    elif prog in {"mv", "move", "ren"}:
        # Moving/renaming also removes the source entry, including sources outside the workspace.
        targets.extend(positional)
    elif prog == "robocopy":
        if len(positional) >= 2:
            targets.append(positional[1])
            if any(_clean_path_token(a).lower() in ("/mov", "/move") for a in args):
                targets.append(positional[0])
    elif prog == "tee":
        targets.extend(positional)
    elif prog == "uniq":
        output = _uniq_output_operand(args)
        if output is not None:
            targets.append(output)
    elif prog == "sed" and any(a == "-i" or a.startswith("-i") for a in args):
        if positional:
            targets.append(positional[-1])
    elif prog == "zip" and positional:
        targets.append(positional[0])
    elif prog in {"unzip", "7z", "7za", "unrar"}:
        if not targets:
            targets.append(str(_workspace_path(workspace_dir)))  # default extraction location is cwd
    elif prog == "tar":
        if not targets and any(flag in " ".join(args).lower() for flag in ("-x", "--extract")):
            targets.append(str(_workspace_path(workspace_dir)))
    elif prog in {"gzip", "gunzip", "xz", "bzip2"}:
        if positional:
            targets.append(positional[-1])  # output stays beside the input unless explicitly redirected
    elif prog == "git":
        # Git mutation targets are hard to infer (worktree, index and hooks); require one-shot review.
        return []
    return list(dict.fromkeys(t for t in targets if t))


_READ_OPTION_VALUE_FLAGS = {
    "head": {"-n", "--lines", "-c", "--bytes"},
    "tail": {"-n", "--lines", "-c", "--bytes"},
    "sort": {"-k", "-t", "--key", "--field-separator", "--buffer-size", "--parallel"},
    "tree": {"-L", "-P", "-I", "--charset", "--filelimit"},
    "grep": {"-e", "--regexp", "-f", "--file", "-m", "--max-count", "-A", "--after-context",
             "-B", "--before-context", "-C", "--context", "-d", "--directories", "-D", "--devices",
             "--binary-files", "--include", "--exclude", "--exclude-from",
             "--label", "--group-separator"},
    "egrep": {"-e", "--regexp", "-f", "--file", "-m", "--max-count", "-A", "--after-context",
              "-B", "--before-context", "-C", "--context", "-d", "--directories", "-D", "--devices",
              "--binary-files", "--include", "--exclude", "--exclude-from",
              "--label", "--group-separator"},
    "rg": {"-e", "--regexp", "-f", "--file", "-g", "--glob", "-t", "--type", "-T", "--type-not",
           "-m", "--max-count", "-A", "--after-context", "-B", "--before-context", "-C", "--context",
           "--maxdepth", "--max-depth", "--encoding", "--engine", "--sort", "--sortr",
           "--colors", "--max-columns", "--max-filesize"},
    "ls": {"-w", "--width", "-T", "--tabsize", "--block-size", "--format", "--sort",
           "--time", "--time-style", "--quoting-style", "--indicator-style", "--hide", "--ignore"},
    "du": {"-d", "--max-depth", "-t", "--threshold", "-B", "--block-size", "--time-style", "--files0-from"},
    "cut": {"-b", "--bytes", "-c", "--characters", "-f", "--fields", "-d", "--delimiter", "--output-delimiter"},
    "diff": {"-U", "--unified", "-C", "--context", "-L", "--label", "-S", "--starting-file",
             "-D", "--ifdef", "-W", "--width"},
}


def _read_option_file_targets(prog: str, args: list[str]) -> list[str]:
    targets = []
    path_options = {
        "grep": {"-f", "--file", "--exclude-from"},
        "egrep": {"-f", "--file", "--exclude-from"},
        "rg": {"-f", "--file", "--ignore-file", "--config-path"},
        "du": {"--files0-from"},
    }.get(prog, set())
    i = 0
    while i < len(args):
        arg = str(args[i]).strip('"').strip("'")
        low = arg.lower()
        if low in path_options and i + 1 < len(args):
            targets.append(args[i + 1])
            i += 2
            continue
        if any(low.startswith(option.lower() + "=") for option in path_options if option.startswith("--")):
            targets.append(arg.split("=", 1)[1])
            i += 1
            continue
        if prog in {"grep", "egrep", "rg"} and arg.startswith("-f") and len(arg) > 2:
            targets.append(arg[2:])
        if prog == "findstr" and low.startswith(("/g:", "/f:")):
            targets.append(arg.split(":", 1)[1])
        i += 1
    return targets


def _command_read_targets(sub: str, prog: str) -> list[str]:
    """Extract path operands from recognized read commands without mistaking patterns for paths."""
    try:
        _parsed_prog, args = _prog_and_args(sub)
    except Exception:
        args = sub.split()[1:]
    targets = _read_option_file_targets(prog, args)

    if prog == "certutil":
        if len(args) > 1 and str(args[0]).lower() == "-hashfile":
            targets.append(args[1])
        return list(dict.fromkeys(targets))
    if prog in {"cd", "pushd", "popd", "pwd", "env", "set", "whoami", "hostname", "date", "uname",
                "ps", "tasklist", "netstat", "systeminfo", "nvidia-smi"}:
        return list(dict.fromkeys(targets))

    if prog == "find":
        paths = []
        for raw in args:
            token = str(raw).strip('"').strip("'")
            if token in {"-H", "-L", "-P"}:
                continue
            if token == "--":
                continue
            if token.startswith(("-", "!", "(")) or token in {")", ","}:
                break
            paths.append(raw)
        if not paths:
            paths = ["."]
        return list(dict.fromkeys(targets + paths))

    end_options = False
    skip_next = False
    positional = []
    value_flags = _READ_OPTION_VALUE_FLAGS.get(prog, set())
    for raw in args:
        arg = str(raw).strip('"').strip("'")
        low = arg.lower()
        if skip_next:
            skip_next = False
            continue
        if not end_options and arg == "--":
            end_options = True
            continue
        if not end_options and (arg in value_flags or low in {flag.lower() for flag in value_flags}):
            skip_next = True
            continue
        if not end_options and any(low.startswith(flag.lower() + "=") for flag in value_flags if flag.startswith("--")):
            continue
        if not end_options and arg.startswith("-") and arg != "-":
            continue
        if not end_options and prog == "dir" and re.fullmatch(r"/[A-Za-z][A-Za-z0-9:-]*", arg):
            continue
        positional.append(raw)

    if prog in {"grep", "egrep", "rg", "findstr"}:
        has_pattern_option = any(
            str(arg).lower() in {"-e", "--regexp", "-f", "--file"}
            or str(arg).lower().startswith(("-e", "-f", "--regexp=", "--file="))
            for arg in args
        )
        rg_file_listing = prog == "rg" and any(str(arg).lower() == "--files" for arg in args)
        if positional and not has_pattern_option and not rg_file_listing:
            positional = positional[1:]  # first positional is the search pattern
        if prog == "rg" and not positional:
            positional = ["."]  # ripgrep searches the current directory by default
    if prog in {"ls", "dir", "tree", "du"} and not positional:
        positional = ["."]  # these commands list the current directory by default
    if prog == "find" and not positional:
        positional = ["."]
    targets.extend(positional)
    return list(dict.fromkeys(str(target) for target in targets if target))


def _input_redirection_targets(sub: str) -> list[str]:
    """Return shell input-redirection operands, excluding here-strings and process substitution."""
    pattern = re.compile(
        r"""(?<![<])(?:[0-9]+)?(?:<>|<(?![<]))\s*("[^"]*"|'[^']*'|[^\s;&|]+)"""
    )
    return [match.group(1) for match in pattern.finditer(sub)
            if match.group(1) not in {"&0", "&-"}]


def _resolve_read_target(value: str, command_cwd: Path | None) -> Path | None:
    token = _clean_path_token(value)
    if not token or token in {"-", "&0", "&1", "&2", "&-", "NUL", "nul", "/dev/null"}:
        return None
    if re.fullmatch(r"&[0-9]+", token):
        return None  # non-stdin descriptors may refer to data outside this command's visible paths
    windows_drive_path = bool(re.match(r"^[A-Za-z]:", token) and len(token) > 2
                              and token[2] in {"/", chr(92)})
    windows_unc_path = token.startswith((chr(92) * 2, "//"))
    if (windows_drive_path or windows_unc_path) and os.name != "nt":
        return None  # Windows absolute paths are outside this POSIX host's filesystem view.
    if os.sep == "/" and chr(92) in token:
        token = token.replace(chr(92), "/")
    if command_cwd is None:
        return None
    return _resolved_workspace_target(token, command_cwd)


def _resolve_read_targets(value: str, command_cwd: Path | None) -> list[Path] | None:
    """Expand bounded shell-style globs to catch symlinks that lead outside the chat."""
    token = _clean_path_token(value)
    if "{" in token or "}" in token:
        return None  # POSIX shells may expand brace lists before the command starts
    target = _resolve_read_target(token, command_cwd)
    if target is None:
        return None
    if not glob.has_magic(token):
        return [target]
    if command_cwd is None:
        return None
    pattern = token.replace(chr(92), "/") if os.sep == "/" else token
    pattern_path = Path(pattern)
    if not pattern_path.is_absolute():
        pattern_path = command_cwd / pattern_path
    matches = []
    try:
        for match in glob.iglob(str(pattern_path), recursive=True):
            if len(matches) >= 1000:
                return None  # fail closed rather than scan an unbounded tree in the permission check
            matches.append(Path(match).resolve(strict=False))
    except (OSError, ValueError):
        return None
    return matches or [target]


def _external_read_assessment(parts, workspace_dir: Path | str | None, contexts) -> dict:
    """Require one-shot confirmation whenever a command reads outside its chat directory."""
    root = _workspace_path(workspace_dir)
    external_targets: list[str] = []
    reasons: list[str] = []
    requires_once = False
    for index, (sub, prog, cls, _desc) in enumerate(parts):
        command_cwd, cwd_known = contexts[index] if index < len(contexts) else (root, True)
        targets = _command_read_targets(sub, prog) if cls in {"read", "check"} else []
        # Redirections open their input files before any command starts, regardless of class.
        targets.extend(_input_redirection_targets(sub))
        for raw in targets:
            cleaned = _clean_path_token(raw)
            if cleaned in {"-", "&0", "&-", "NUL", "nul", "/dev/null"}:
                continue
            candidates = _resolve_read_targets(raw, command_cwd if cwd_known else None)
            if candidates is None:
                requires_once = True
                external_targets.append(str(raw))
                reasons.append(f"путь чтения {raw} не удалось безопасно разрешить")
                continue
            for target in candidates:
                if not _path_is_within_workspace(target, root):
                    requires_once = True
                    external_targets.append(str(target))
                    reasons.append(f"чтение вне папки чата: {target}")

    return {
        "external_read_requires_once": requires_once,
        "external_read_targets": list(dict.fromkeys(external_targets))[:12],
        "external_read_reasons": list(dict.fromkeys(reasons))[:8],
    }


def _safe_public_http_url(url: str) -> bool:
    """Allow only simple public HTTP(S) URLs for no-prompt workspace downloads."""
    if re.search(r"\$|%[A-Za-z_][A-Za-z0-9_]*%|![A-Za-z_][A-Za-z0-9_]*!|`", str(url)):
        return False
    try:
        parsed = urllib.parse.urlsplit(str(url).strip())
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError:
        return False
    if (parsed.scheme.lower() not in {"http", "https"} or not host
            or parsed.username is not None or parsed.password is not None):
        return False
    if port is not None and port != (443 if parsed.scheme.lower() == "https" else 80):
        return False
    if host in {"localhost", "localhost.localdomain"} or host.endswith(
            (".localhost", ".local", ".localdomain", ".internal", ".lan", ".home", ".test", ".home.arpa", ".onion")):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host):
            return False  # reject non-canonical numeric IP spellings such as 127.1 or 0x7f000001
        labels = host.split(".")
        if len(labels) < 2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                  for label in labels):
            return False
    else:
        if not address.is_global:
            return False
    return True

def _download_filename_from_url(url: str) -> str | None:
    try:
        path = urllib.parse.unquote(urllib.parse.urlsplit(url).path, errors="strict")
    except (UnicodeError, ValueError):
        return None
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    if (not name or name in {".", ".."} or name.endswith((" ", "."))
            or any(ord(ch) < 32 or ch in '<>:"|?*' for ch in name)):
        return None
    if name.split(".", 1)[0].upper() in {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3",
                                         "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
                                         "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6",
                                         "LPT7", "LPT8", "LPT9"}:
        return None
    return name

def _safe_workspace_download_targets(sub: str, prog: str) -> list[str] | None:
    """Recognize a narrow, read-only curl/wget download form and return its output path."""
    if prog not in {"curl", "wget"}:
        return None
    try:
        parsed_prog, raw_args = _prog_and_args(sub)
    except Exception:
        return None
    if parsed_prog != prog or not raw_args:
        return None
    args = [str(arg).strip().strip('"').strip("'") for arg in raw_args]
    # Disable per-user config so hidden upload/output options cannot change the operation.
    if prog == "curl":
        if args[0].lower() not in {"--disable", "-q"}:
            return None
    elif args[0].lower() != "--no-config":
        return None

    urls: list[str] = []
    output: str | None = None
    output_dir: str | None = None
    remote_name = False
    if prog == "curl":
        simple_flags = {"-q", "-L", "-f", "-s", "-S", "-#"}
        simple_long_flags = {"--disable", "--location", "--fail", "--silent", "--show-error",
                             "--compressed", "--globoff", "--progress-bar"}
        value_flags = {"--output", "--url", "--max-time", "--connect-timeout", "--retry",
                       "--retry-delay", "--retry-max-time"}
        i = 0
        while i < len(args):
            token = args[i]
            low = token.lower()
            if token in simple_flags or low in simple_long_flags:
                i += 1
                continue
            if token == "-O" or low == "--remote-name":
                if remote_name or output is not None:
                    return None
                remote_name = True
                i += 1
                continue
            if token == "-o" or low in value_flags:
                if i + 1 >= len(args):
                    return None
                value = args[i + 1]
                if token == "-o" or low == "--output":
                    if output is not None:
                        return None
                    output = value
                elif low == "--url":
                    urls.append(value)
                i += 2
                continue
            if low.startswith("--output="):
                if output is not None:
                    return None
                output = token.split("=", 1)[1]
                i += 1
                continue
            if token.startswith("-o") and len(token) > 2:
                if output is not None:
                    return None
                output = token[2:]
                i += 1
                continue
            if token.startswith("-"):
                return None
            urls.append(token)
            i += 1
        if output is None and not remote_name:
            return None
    else:
        simple_flags = {"-q", "-nv", "-nc", "-c"}
        simple_long_flags = {"--no-config", "--quiet", "--no-verbose", "--no-clobber", "--continue"}
        i = 0
        while i < len(args):
            token = args[i]
            low = token.lower()
            if token in simple_flags or low in simple_long_flags:
                i += 1
                continue
            if token in {"-O", "-P"} or low in {"--output-document", "--directory-prefix", "--timeout", "--tries"}:
                if i + 1 >= len(args):
                    return None
                value = args[i + 1]
                if token == "-O" or low == "--output-document":
                    if output is not None:
                        return None
                    output = value
                elif token == "-P" or low == "--directory-prefix":
                    if output_dir is not None:
                        return None
                    output_dir = value
                i += 2
                continue
            if low.startswith("--output-document="):
                if output is not None:
                    return None
                output = token.split("=", 1)[1]
                i += 1
                continue
            if low.startswith("--directory-prefix="):
                if output_dir is not None:
                    return None
                output_dir = token.split("=", 1)[1]
                i += 1
                continue
            if token.startswith("-O") and len(token) > 2:
                if output is not None:
                    return None
                output = token[2:]
                i += 1
                continue
            if token.startswith("-P") and len(token) > 2:
                if output_dir is not None:
                    return None
                output_dir = token[2:]
                i += 1
                continue
            if token.startswith("-"):
                return None  # includes wget -o, a log-file option, not a download target
            urls.append(token)
            i += 1
        if output is not None and output_dir is not None:
            return None

    if len(urls) != 1 or not _safe_public_http_url(urls[0]):
        return None
    if output is None:
        filename = _download_filename_from_url(urls[0])
        if filename is None:
            return None
        output = str(Path(output_dir) / filename) if output_dir else filename
    if output == "-" or not output.strip():
        return None
    return [output]

def _workspace_write_exception_reason(sub: str, prog: str) -> str:
    """Keep destructive/opaque local file operations behind the normal approval UI."""
    if prog in {"mv", "move", "ren"}:
        return "перемещение/переименование также удаляет исходный путь"
    if prog == "ln":
        return "создание ссылок может открыть доступ за пределы рабочей папки"
    if prog in {"unzip", "7z", "7za", "unrar"}:
        return "содержимое архива может включать пути за пределами папки назначения"
    try:
        args = [str(a).strip().strip('"').strip("'").lower() for a in _prog_and_args(sub)[1:]]
    except Exception:
        args = []
    if prog == "tar" and any(a in {"--extract", "-x"} or (a.startswith("-") and not a.startswith("--") and "x" in a[1:]) for a in args):
        return "содержимое архива может включать пути за пределами папки назначения"
    if prog == "cp" and any(a in {"-s", "--symbolic-link", "-l", "--link"} for a in args):
        return "создание ссылок может открыть доступ за пределы рабочей папки"
    if prog == "robocopy" and any(a in {"/mov", "/move"} for a in args):
        return "перемещение файлов может удалить исходные данные"
    return ""

def _external_write_assessment(parts: list[tuple[str, str, str, str]],
                               workspace_dir: Path | str | None = None) -> dict:
    """Classify writes outside a chat workspace and narrowly safe local writes/downloads.

    This is a command-level consent barrier, not an OS sandbox. Opaque code execution,
    unclear paths and non-GET network actions always need one-shot review.
    """
    external_targets: list[str] = []
    reasons: list[str] = []
    requires_once = False
    auto_write_eligible = True
    auto_write_seen = False
    has_directory_change = any(
        prog in {"cd", "pushd", "popd"} for _sub, prog, _cls, _desc in parts
    )
    has_mutating_or_opaque = any(
        cls in {"write", "delete", "net", "exec", "danger"}
        for _sub, _prog, cls, _desc in parts
    )
    if has_directory_change and has_mutating_or_opaque:
        requires_once = True
        auto_write_eligible = False
        reasons.append("в составной команде меняется текущая папка; относительные цели записи неоднозначны")
    if re.search(r"`|\$\(|<\(|>\(", "; ".join(p[0] for p in parts)):
        requires_once = True
        auto_write_eligible = False
        reasons.append("shell-подстановка может запускать вложенные команды или скрытые записи")
    for sub, prog, cls, _desc in parts:
        if cls == "read":
            continue
        if cls in {"exec", "danger"}:
            requires_once = True
            auto_write_eligible = False
            reasons.append(f"у {prog or 'команды'} возможны непроверяемые записи/побочные эффекты")
            continue
        if cls == "net":
            raw_targets = _safe_workspace_download_targets(sub, prog)
            if not raw_targets:
                requires_once = True
                auto_write_eligible = False
                reasons.append(f"{prog or 'сетевая команда'} не является распознанной безопасной GET-загрузкой в рабочую папку")
                continue
            part_is_local = True
            for raw in raw_targets:
                target = _resolved_workspace_target(raw, workspace_dir)
                if target is None:
                    requires_once = True
                    auto_write_eligible = False
                    part_is_local = False
                    reasons.append(f"цель загрузки {prog} не распознана")
                elif not _path_is_within_workspace(target, workspace_dir):
                    requires_once = True
                    auto_write_eligible = False
                    part_is_local = False
                    external_targets.append(str(target))
            if part_is_local:
                auto_write_seen = True
            continue
        if cls not in {"write", "delete", "check"}:
            auto_write_eligible = False
            continue
        raw_targets = _command_write_targets(sub, prog, workspace_dir)
        if not raw_targets:
            requires_once = True
            auto_write_eligible = False
            reasons.append(f"не удалось определить все цели записи команды {prog or sub[:30]}")
            continue
        if cls != "write":
            auto_write_eligible = False  # deletion and checks never use the local-write shortcut
        exception_reason = _workspace_write_exception_reason(sub, prog) if cls == "write" else ""
        if exception_reason:
            requires_once = True
            auto_write_eligible = False
            reasons.append(f"{prog}: {exception_reason}")
        part_is_local = True
        for raw in raw_targets:
            target = _resolved_workspace_target(raw, workspace_dir)
            if target is None:
                requires_once = True
                auto_write_eligible = False
                part_is_local = False
                reasons.append(f"цель записи команды {prog or '?'} не распознана")
            elif not _path_is_within_workspace(target, workspace_dir):
                requires_once = True
                auto_write_eligible = False
                part_is_local = False
                external_targets.append(str(target))
        if cls == "write" and part_is_local and not exception_reason:
            auto_write_seen = True
    return {
        "external_write_requires_once": requires_once,
        "external_write_targets": list(dict.fromkeys(external_targets))[:12],
        "external_write_reasons": list(dict.fromkeys(reasons))[:8],
        "workspace_write_auto_allow": bool(auto_write_eligible and auto_write_seen and not requires_once),
    }

def _next_command_cwd(sub: str, prog: str, command_cwd: Path | None,
                      cwd_known: bool) -> tuple[Path | None, bool]:
    """Track literal cd targets so later reads and Windows command shadows use the right cwd."""
    if prog != "cd":
        return command_cwd, cwd_known
    if not cwd_known or command_cwd is None:
        return None, False
    try:
        _parsed_prog, args = _prog_and_args(sub)
    except Exception:
        args = []
    targets = []
    for raw in args:
        token = str(raw).strip('"').strip("'")
        low = token.lower()
        if token == "--" or (_cmd_exe_quoting() and low == "/d") or token in {"-L", "-P"}:
            continue
        if token.startswith("-"):
            return None, False
        targets.append(token)
    if not targets:
        if _cmd_exe_quoting():
            return command_cwd, True  # cmd.exe `cd` without a target only prints the cwd
        return Path.home().expanduser().resolve(), True
    if len(targets) != 1 or targets[0] == "-":
        return None, False
    target = _resolve_read_target(targets[0], command_cwd)
    if target is None:
        return None, False
    try:
        if not target.is_dir():
            return None, False
    except OSError:
        return None, False
    return target, True


def analyze_command(command: str, workspace_dir: Path | str | None = None) -> dict:
    parts = []
    contexts = []
    workspace_root = _workspace_path(workspace_dir)
    command_cwd: Path | None = workspace_root
    cwd_known = True
    for sub in _split_subcommands(command):
        contexts.append((command_cwd, cwd_known))
        prog, cls, desc = _classify_sub(
            sub, workspace_dir, command_cwd=command_cwd, cwd_known=cwd_known
        )
        parts.append((sub, prog, cls, desc))
        command_cwd, cwd_known = _next_command_cwd(sub, prog, command_cwd, cwd_known)
    if not parts:
        parts = [(command.strip(), "", "read", "пустая команда")]
    klass = max((p[2] for p in parts), key=lambda c: CLASS_ORDER.index(c) if c in CLASS_ORDER else 0)
    sensitive = sorted({hint for hint in SENSITIVE_HINTS if hint in command.lower()})

    def has_non_null_redirect(sub: str) -> bool:
        targets = re.findall(
            r"(?<![<>])(?:[0-9]+)?(?:<>|>>|>)\s*(\"[^\"]*\"|'[^']*'|[^\s;&|]+)", sub)
        return any(_clean_path_token(target) not in ("/dev/null", "NUL", "nul", "&1", "&2")
                   for target in targets)

    if any(has_non_null_redirect(sub) for sub, *_ in parts) and klass in ("read", "check"):
        klass = "write"
        parts = [(sub, prog, "write" if cls in ("read", "check") else cls, desc)
                 for sub, prog, cls, desc in parts]

    assessment = _external_write_assessment(parts, workspace_dir)
    assessment.update(_external_read_assessment(parts, workspace_dir, contexts))
    try:
        safe_action = workspace_ops.recognize(command, _workspace_path(workspace_dir))
    except (OSError, ValueError, workspace_ops.WorkspaceError):
        safe_action = None
    if safe_action and len(parts) == 1 and (
        (safe_action["kind"] == "download" and klass == "net") or
        (safe_action["kind"] != "download" and klass == "write")
    ):
        # Only the tightly parsed internal operation runs; the original string never reaches a shell.
        assessment.update({
            "external_write_requires_once": False,
            "external_write_targets": [],
            "external_write_reasons": [],
            "workspace_write_auto_allow": True,
        })
    else:
        safe_action = None
        if any(cls in ("write", "net") for _sub, _prog, cls, _desc in parts):
            # A guessed output path or an ordinary network command is not enough to bypass consent.
            assessment["external_write_requires_once"] = True
            assessment["workspace_write_auto_allow"] = False
            extra = "сложная или неоднозначная запись требует проверки"
            assessment["external_write_reasons"] = list(dict.fromkeys(
                assessment.get("external_write_reasons", []) + [extra]
            ))[:8]

    return {
        "parts": parts,
        "klass": klass,
        "danger_reasons": _danger_reasons(command, parts),
        "sensitive": sensitive,
        "safe_workspace_action": safe_action,
        **assessment,
    }

def _rule_kind(rule: str):
    r = rule.strip()
    m = re.match(r"^Bash\((.*)\)$", r, re.DOTALL)
    if m:
        return "bash", m.group(1).strip()
    if r.lower().startswith("class:"):
        return "class", r.split(":", 1)[1].strip().lower()
    if r.lower() in CLASS_ORDER:
        return "class", r.lower()
    return "bash", r

def _bash_match(pattern: str, cmd: str) -> bool:
    pattern, cmd = pattern.strip(), cmd.strip()
    if pattern.endswith(":*"):
        base = pattern[:-2].strip()
        return cmd == base or cmd.startswith(base + " ")
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatchcase(cmd, pattern)
    return cmd == pattern

def _rule_hits(rule: str, sub: str, cls: str) -> bool:
    kind, pat = _rule_kind(rule)
    if kind == "class":
        return pat == cls
    return _bash_match(pat, sub)

def _analysis_rule_hits(rule: str, sub: str, prog: str, cls: str) -> bool:
    if _rule_hits(rule, sub, cls):
        return True
    kind, pat = _rule_kind(rule)
    if kind != "class" or pat != "exec":
        return False
    # Some commands are also writes/checks, but still start an interpreter or
    # configurable helper. A saved deny/ask for execution must apply to both.
    if prog in ("awk", "sed"):
        return True
    if prog == "git" and not re.fullmatch(r"\s*git(?:\.exe)?\s+(?:--version|version)\s*", sub, re.I):
        return True
    if prog in ("python", "python3", "py") and cls == "check":
        return True
    if prog == "sort" and "--compress-program" in sub.lower():
        return True
    try:
        tokens = shlex.split(sub, posix=("\\" not in sub))
    except ValueError:
        tokens = sub.split()
    while tokens and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0]):
        tokens.pop(0)
    executable = tokens[0].strip('"').strip("'") if tokens else ""
    return bool(executable and ("/" in executable or "\\" in executable))

def permission_decision(command: str, workspace_dir: Path | str | None = None):
    """Возвращает (verdict, анализ, причина). verdict: allow | ask | deny."""
    policy = _load_policy()
    analysis = analyze_command(command, workspace_dir)
    for rule in list(DEFAULT_DENY) + policy["deny"]:
        if any(_analysis_rule_hits(rule, sub, prog, cls)
               for sub, prog, cls, _desc in analysis["parts"]):
            return "deny", analysis, f"запрет {rule}"
    if analysis.get("external_read_requires_once"):
        details = (analysis.get("external_read_targets")
                   or analysis.get("external_read_reasons") or ["возможное чтение вне папки чата"])
        return "ask", analysis, "разовое подтверждение чтения: " + "; ".join(details[:4])
    if analysis.get("external_write_requires_once"):
        details = (analysis.get("external_write_targets")
                   or analysis.get("external_write_reasons") or ["возможны внешние записи"])
        return "ask", analysis, "разовое подтверждение: " + "; ".join(details[:4])
    if analysis["danger_reasons"]:
        return "ask", analysis, "опасная конструкция: " + "; ".join(analysis["danger_reasons"])
    for rule in policy["ask"]:
        if any(_analysis_rule_hits(rule, sub, prog, cls)
               for sub, prog, cls, _desc in analysis["parts"]):
            if analysis.get("safe_workspace_action"):
                analysis["external_write_requires_once"] = True
            return "ask", analysis, f"правило ask {rule}"
    if analysis["sensitive"]:
        if analysis.get("safe_workspace_action"):
            analysis["external_write_requires_once"] = True
        return "ask", analysis, "трогает чувствительные данные (" + ", ".join(analysis["sensitive"][:3]) + ")"
    if analysis.get("safe_workspace_action"):
        return "allow", analysis, "простая внутренняя операция только в папке этого чата"
    if analysis.get("workspace_write_auto_allow") and not analysis.get("external_write_requires_once"):
        return "allow", analysis, "распознанная безопасная запись/загрузка внутри рабочей папки чата"
    for sub, prog, cls, _desc in analysis["parts"]:
        if cls == "read":
            continue
        if not any(_analysis_rule_hits(rule, sub, prog, cls) for rule in policy["allow"]):
            if not policy["allow"]:
                return "ask", analysis, "правил пока нет — это первое разрешение"
            return "ask", analysis, f"нет правила для «{sub[:40]}»"
    return "allow", analysis, "разрешено правилом"

def _perm_summary() -> str:
    pol = _load_policy()
    allowed = ", ".join(pol["allow"]) if pol["allow"] else "нет постоянных правил"
    return (f"Права: {PERMISSIONS_FILE}\n  автоматически разрешено правилами: {allowed}\n"
            "  без вопроса: распознанная безопасная запись/перезапись и обычная HTTP(S)-загрузка в папку этого чата; "
            "чтение вне папки чата, запуск кода, удаление и внешние записи требуют отдельной проверки.")

def _menu_choice(items, default_idx):
    """Ввод в настоящем терминале без фонового потока; None означает отсутствие TTY."""
    if not sys.stdin.isatty():
        return None
    if os.name == "nt":
        os.system("")  # включаем ANSI-управление в консоли Windows
    sel = default_idx
    deadline = time.monotonic() + PERMISSION_TIMEOUT_SECONDS

    def draw(first):
        if not first:
            sys.stdout.write(f"\x1b[{len(items)}A")
        for i, (_k, label) in enumerate(items):
            if i == sel:
                line = _paint(f"  ▶ {label}", "1;36") if sys.stdout.isatty() else f"  > {label}"
            else:
                line = f"    {label}"
            sys.stdout.write("\r\x1b[2K" + line + "\n")
        sys.stdout.flush()

    draw(True)
    with _raw_mode():
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return PERMISSION_TIMEOUT_CHOICE
            k = _read_key(timeout=remaining)
            # A key that arrived too late must never turn into an approval.
            if k is None or time.monotonic() >= deadline:
                return PERMISSION_TIMEOUT_CHOICE
            if k == "up":
                sel = (sel - 1) % len(items)
            elif k == "down":
                sel = (sel + 1) % len(items)
            elif k == "enter":
                return items[sel][0]
            elif k in ("esc", "ctrl_c"):
                return "n"
            elif len(k) == 1 and k.lower() in [x[0] for x in items]:
                return k.lower()
            else:
                continue
            draw(False)

def _permission_stdin_ready(fd: int, wait: float):
    """True=data/EOF, False=not ready, None=unsupported; never spawns a reader thread."""
    if os.name != "nt":
        import select
        try:
            return bool(select.select([fd], [], [], wait)[0])
        except (OSError, ValueError):
            return None
    # Windows select() cannot wait on a redirected stdin pipe. Peek before os.read;
    # ordinary disk files are immediately readable. Unknown handles fail closed.
    try:
        import ctypes
        import msvcrt
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = msvcrt.get_osfhandle(fd)
        kernel.GetFileType.argtypes = [ctypes.c_void_p]
        kernel.GetFileType.restype = ctypes.c_ulong
        kind = kernel.GetFileType(handle)
        if kind == 1:  # FILE_TYPE_DISK
            return True
        if kind != 3:  # FILE_TYPE_PIPE
            return None
        available = ctypes.c_ulong()
        kernel.PeekNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong,
                                        ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
        kernel.PeekNamedPipe.restype = ctypes.c_int
        if not kernel.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None):
            # Broken/closed pipe: let os.read observe EOF without blocking.
            return True if ctypes.get_last_error() in (109, 232, 233) else None
        if available.value:
            return True
        time.sleep(wait)
        return False
    except (ImportError, AttributeError, OSError, ValueError):
        return None

def _read_permission_line():
    """Timed redirected stdin fallback, without an abandoned input() thread."""
    try:
        fd = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):
        return None
    deadline = time.monotonic() + PERMISSION_TIMEOUT_SECONDS
    buf = bytearray()
    sys.stdout.write("  > ")
    sys.stdout.flush()
    while True:
        if _restart_requested():
            raise _AgentRestartRequested
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return PERMISSION_TIMEOUT_CHOICE
        ready = _permission_stdin_ready(fd, min(0.1, remaining))
        if ready is None:
            return None  # cannot wait safely for this kind of redirected stdin
        if not ready:
            continue
        if time.monotonic() >= deadline:
            return PERMISSION_TIMEOUT_CHOICE
        try:
            ch = os.read(fd, 1)
        except (OSError, ValueError):
            return None
        if not ch:
            return None  # EOF is not a yes or a timeout
        if ch in (b"\n", b"\r"):
            encoding = getattr(sys.stdin, "encoding", None) or "utf-8"
            return bytes(buf).decode(encoding, errors="replace").strip().lower()
        if len(buf) < 256:
            buf.extend(ch)

def ask_permission(command: str, an: dict, why: str) -> str:
    """Спрашивает человека стрелками (или буквой) и при необходимости дописывает правило в файл."""
    print()
    print(f"  Что это: {CLASS_RU.get(an['klass'], an['klass'])}")
    for _sub, prog, cls, desc in an["parts"]:
        tag = CLASS_RU.get(cls, cls).split(" —")[0]
        print(f"    • {prog or '?'} — {desc}  [{tag}]")
    for reason in an["danger_reasons"]:
        print(_paint(f"    ! внимание: {reason}", "31"))
    if an["sensitive"]:
        print(_paint("    ! чувствительные данные: " + ", ".join(an["sensitive"][:3]), "33"))
    print(f"  Почему спрашиваю: {why}")
    risky = an["klass"] in ("delete", "danger")
    once_only = bool(an.get("external_write_requires_once") or an.get("external_read_requires_once"))
    if once_only:
        items = [("y", "ДА, выполнить один раз"),
                 ("n", "отказ"),
                 ("d", "запретить навсегда")]
        default = 1  # внешние/непрозрачные побочные эффекты - по умолчанию отказ
    elif risky:
        items = [("y", "ДА, выполнить"),
                 ("a", "всегда для этого класса (рискованно)"),
                 ("n", "отказ"),
                 ("d", "запретить навсегда")]
        default = 2  # по умолчанию - отказ
    else:
        items = [("y", "выполнить"),
                 ("a", "всегда для этого класса"),
                 ("b", "всегда для этих команд"),
                 ("n", "отказ"),
                 ("d", "запретить навсегда")]
        default = 3  # Enter без выбора не должен случайно разрешить команду
    print("  На ответ отведено 30 минут; без ответа команда не выполнится.")
    if WEB_MODE and callable(WEB_PERMISSION_HANDLER):
        ans = WEB_PERMISSION_HANDLER(command, an, why)
    else:
        print("  Выбери стрелками ↑ ↓ и нажми Enter (или нажми букву):")
        ans = _menu_choice(items, default)
        if ans is None:
            if once_only:
                print("  [y] выполнить один раз · [n] отказ · [d] запретить")
            else:
                print("  [y] выполнить · [a] всегда для класса · [b] всегда для команд · [n] отказ · [d] запретить")
            try:
                ans = _read_permission_line()
            except KeyboardInterrupt:
                return "cancelled"
            if ans is None:
                print("\n  Нет доступного ввода для подтверждения; команда не выполнится.")
                return "unavailable"
    ans = ans.strip().lower() if isinstance(ans, str) else ""
    if ans == PERMISSION_TIMEOUT_CHOICE:
        print("\n  Время подтверждения истекло; пользователь не ответил, команда не выполнена.")
        return "timed_out"
    if ans == "cancelled" or (WEB_MODE and WEB_CANCEL_EVENT.is_set()):
        return "cancelled"
    if once_only and ans not in ("y", "yes", "да", "n", "no", "нет", "д", "q", "d", "deny"):
        return "denied"
    if ans in ("n", "no", "нет", "д", "q"):
        return "denied"
    if ans in ("d", "deny"):
        with _PERMISSION_POLICY_LOCK:
            pol = _load_policy()
            for sub, _p, _c, _d in an["parts"]:
                if sub not in pol["deny"]:
                    pol["deny"].append(sub)
            err = _save_policy(pol)
        print(_paint("  Запрещено навсегда." + (f" ({err})" if err else f" Записано в {PERMISSIONS_FILE}"), "31"))
        return "denied"
    if ans in ("a", "always"):
        if not any(key == "a" for key, _label in items):
            return "denied"
        with _PERMISSION_POLICY_LOCK:
            pol = _load_policy()
            rule = "class:" + an["klass"]
            if rule not in pol["allow"]:
                pol["allow"].append(rule)
            err = _save_policy(pol)
        print(_paint(f"  Класс «{CLASS_RU.get(an['klass'], an['klass'])}» разрешён навсегда."
                     + (f" ({err})" if err else f" Правило {rule} в {PERMISSIONS_FILE}"), "32"))
        return "allowed"
    if ans in ("b", "both", "prefix"):
        if not any(key == "b" for key, _label in items):
            return "denied"
        with _PERMISSION_POLICY_LOCK:
            pol = _load_policy()
            added = []
            for _sub, prog, _c, _d in an["parts"]:
                if not prog:
                    continue
                rule = f"Bash({prog} *)"
                if rule not in pol["allow"]:
                    pol["allow"].append(rule)
                    added.append(rule)
            err = _save_policy(pol)
        print(_paint("  Разрешено навсегда: " + (", ".join(added) if added else "(уже было)")
                     + (f" ({err})" if err else ""), "32"))
        return "allowed"
    # Unknown, empty, stale and malformed responses must fail closed for every class.
    return "allowed" if ans in ("y", "yes", "да") else "denied"

