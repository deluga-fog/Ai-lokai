# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

def _paint(text: str, code: str) -> str:
    """Красит строку ANSI-цветом только при выводе в настоящий терминал."""
    if sys.stdout.isatty() and os.environ.get("TERM") != "dumb":
        return f"\033[{code}m{text}\033[0m"
    return text

_COLOR_CODES = {"red": "31", "green": "32", "yellow": "33", "blue": "34",
                "magenta": "35", "cyan": "36", "bold": "1"}

_COLOR_TAG_RE = re.compile(r"\[\[(red|green|yellow|blue|magenta|cyan|bold)\]\](.*?)\[\[/\]\]", re.S)

def _render_colors(text: str) -> str:
    """Показ ответа: [[red]]текст[[/]] становится цветным в терминале, без терминала - просто текстом.
    В истории чата текст остаётся исходным, так что модель видит свою разметку как есть."""
    if not text or "[[" not in text:
        return text
    if sys.stdout.isatty() and os.environ.get("TERM") != "dumb":
        return _COLOR_TAG_RE.sub(lambda m: f"\033[{_COLOR_CODES[m.group(1)]}m{m.group(2)}\033[0m", text)
    return _COLOR_TAG_RE.sub(lambda m: m.group(2), text)

def _status_icon(ok: bool) -> str:
    enc = (sys.stdout.encoding or "").lower()
    if "utf" in enc:
        return "✔" if ok else "✖"
    return "OK" if ok else "X"

def _format_duration(seconds: float) -> str:
    if seconds < 1:
        return f"{seconds * 1000:.0f} мс"
    if seconds < 60:
        return f"{seconds:.2f} с"
    return f"{int(seconds // 60)} мин {seconds % 60:.1f} с"

BLOCKS: list = []        # завершённые блоки чата: {"num", "kind", "title", "body", "meta"}

BLOCKS_MAX = 40

BLOCK_SEQ = [0]

BLOCK_BODY_MAX = 20000

BLOCK_SHOW_LINES = 25

PREVIEW_LINES = 3

LIVE_REASON: list = []   # куски размышления текущего ответа, пока он идёт

PANEL_FOOTER = "↑/↓ выбор · Enter раскрыть · Tab/Esc/q закрыть · Ctrl+Пробел все полностью"

SHOW_FULL = [False]     # Ctrl+Пробел: показывать блоки целиком, без лимита строк

LIVE_CMD = {"on": False, "lines": []}   # вывод команды, которая идёт сейчас

def _add_block(kind: str, title: str, body: str, meta: str) -> dict:
    BLOCK_SEQ[0] += 1
    block = {"num": BLOCK_SEQ[0], "kind": kind, "title": title, "body": body, "meta": meta}
    BLOCKS.append(block)
    if len(BLOCKS) > BLOCKS_MAX:
        del BLOCKS[0]
    return block

def _block_icon(kind: str) -> str:
    return "🧠" if kind == "reasoning" else ">_"

def _block_header(block: dict, expanded: bool) -> str:
    mark = "▾" if expanded else "▸"
    return f"{_block_icon(block['kind'])} {block['title']} {mark} #{block['num']} · {block['meta']}"

def _term_width() -> int:
    return max(40, shutil.get_terminal_size((80, 24)).columns - 2)

def _wrap_text(text: str, width: int) -> list:
    """Переносит длинные строки по ширине терминала, ничего не отрезая."""
    out = []
    w = max(20, width - 4)
    for ln in (text or "").splitlines():
        if not ln.strip():
            out.append("")
            continue
        out.extend(textwrap.wrap(ln, width=w, break_long_words=True, break_on_hyphens=False,
                                 drop_whitespace=False, replace_whitespace=False) or [""])
    return out

def _preview_rows(body: str, width: int) -> list:
    tail = [ln for ln in _wrap_text(body, width) if ln.strip()][-PREVIEW_LINES:]
    return ["    " + ln for ln in tail]

def _block_rows(block: dict, expanded: bool, width: int, selected: bool = False) -> list:
    prefix = "▶ " if selected else "  "
    head = prefix + _block_header(block, expanded)
    rows = [_paint(head, "1;36") if selected else head]
    if expanded:
        body_lines = _wrap_text(block["body"], width) or ["(пусто)"]
        limit = 10 ** 9 if SHOW_FULL[0] else BLOCK_SHOW_LINES
        for ln in body_lines[:limit]:
            rows.append(_paint("    " + ln, "90"))
        if len(body_lines) > limit:
            rows.append(_paint(f"    … ещё {len(body_lines) - limit} строк", "90"))
    else:
        for ln in _preview_rows(block["body"], width):
            rows.append(_paint(ln, "90"))
    return rows

def _print_collapsed(block: dict) -> None:
    """Заголовок блока и 3 последние строки под ним."""
    for ln in _block_rows(block, False, _term_width()):
        print(ln, flush=True)

class _BlocksPanel:
    """Панель блоков. Рисуется сверху вниз и перерисовывается на месте.
    Работает и из потока чтения клавиш во время ответа, и из /b в приглашении."""

    def __init__(self):
        self.lock = threading.RLock()
        self.opened = False
        self.gen_live = False     # True, пока модель пишет ответ: показываем живое размышление
        self.sel = 0
        self.collapsed: set = set()   # по умолчанию все блоки раскрыты
        self.prev = 0

    def is_open(self) -> bool:
        return self.opened

    def _items(self) -> list:
        items = list(BLOCKS)
        if self.gen_live:
            body = "".join(LIVE_REASON).strip()
            items.append({"num": 0, "kind": "reasoning", "title": "Размышление (идёт)",
                          "body": body or "(пока пусто)", "meta": f"{len(body)} симв."})
        if LIVE_CMD["on"]:
            cmd_body = "\n".join(LIVE_CMD["lines"]).strip()
            items.append({"num": -1, "kind": "terminal", "title": "Вывод (идёт)",
                          "body": cmd_body or "(пока пусто)", "meta": f"{len(LIVE_CMD['lines'])} строк"})
        return items

    def _draw_locked(self) -> None:
        items = self._items()
        width = _term_width()
        rows = []
        if not items:
            rows.append("  Блоков пока нет.")
        else:
            self.sel = min(self.sel, len(items) - 1)
            for i, block in enumerate(items):
                rows.extend(_block_rows(block, block["num"] not in self.collapsed, width, i == self.sel))
        rows.append(_paint(PANEL_FOOTER, "90"))
        keep = max(5, shutil.get_terminal_size((80, 24)).lines - 2)
        if len(rows) > keep:  # выше окна курсор не поднять: показываем хвост, внизу подвал
            rows = rows[-keep:]
        if self.prev:
            sys.stdout.write(f"\x1b[{self.prev}A\r\x1b[J")  # вверх к началу панели и очистка ниже
        for row in rows:
            sys.stdout.write("\r\x1b[2K" + row + "\n")
        sys.stdout.flush()
        self.prev = len(rows)

    def refresh(self) -> None:
        with self.lock:
            if self.opened:
                self._draw_locked()

    def open_panel(self) -> None:
        with self.lock:
            if self.opened:
                return
            self.opened = True
            self.prev = 0
            self.sel = max(0, len(self._items()) - 1)
            self._draw_locked()

    def close_panel(self) -> None:
        with self.lock:
            if not self.opened:
                return
            if self.prev:
                sys.stdout.write(f"\x1b[{self.prev}A\r\x1b[J")
                sys.stdout.flush()
            self.prev = 0
            self.opened = False

    def finish_leave_visible(self) -> None:
        """Выход из панели, но список остаётся на экране (для /b)."""
        with self.lock:
            self.opened = False
            self.prev = 0

    def toggle(self) -> None:
        if self.opened:
            self.close_panel()
        else:
            self.open_panel()

    def move(self, step: int) -> None:
        with self.lock:
            if not self.opened:
                return
            items = self._items()
            if items:
                self.sel = (self.sel + step) % len(items)
                self._draw_locked()

    def enter(self) -> None:
        with self.lock:
            if not self.opened:
                return
            items = self._items()
            if not items:
                return
            num = items[min(self.sel, len(items) - 1)]["num"]
            if num in self.collapsed:
                self.collapsed.discard(num)
            else:
                self.collapsed.add(num)
            self._draw_locked()

PANEL = _BlocksPanel()

def toggle_full() -> None:
    """Ctrl+Пробел или F2 во время ответа или команды: мгновенно открыть все блоки целиком
    (размышление и вывод команды, которые идут сейчас, видны в панели). Повтор - закрыть и вернуть как было."""
    if PANEL.is_open() and SHOW_FULL[0]:
        SHOW_FULL[0] = False
        PANEL.close_panel()
        return
    SHOW_FULL[0] = True
    with PANEL.lock:
        PANEL.collapsed.clear()
    if PANEL.is_open():
        PANEL.refresh()
    else:
        PANEL.open_panel()

ctrl_space = toggle_full

def _print_all_blocks() -> None:
    """Ctrl+Пробел в приглашении: все блоки целиком печатаются в историю терминала."""
    if not BLOCKS:
        print("Блоков пока нет.", flush=True)
        return
    prev = SHOW_FULL[0]
    SHOW_FULL[0] = True
    try:
        for block in BLOCKS:
            for ln in _block_rows(block, True, _term_width()):
                print(ln, flush=True)
    finally:
        SHOW_FULL[0] = prev

def _read_escape_tail(fd):
    """После Esc: None - одиночный Esc; 'A'/'B'/... - буква стрелки; '' - другая клавиша."""
    import select
    ready, _, _ = select.select([fd], [], [], 0.05)
    if not ready:
        return None
    data = os.read(fd, 8)
    if data[:1] in (b"[", b"O") and len(data) >= 2:
        return chr(data[1])
    return ""

def _print_reasoning(reasoning: str) -> None:
    """Размышление одной строкой с превью. Полный текст - по Tab или /b."""
    if not reasoning:
        return
    text = reasoning.strip()
    # Streaming already forwards each provider-returned reasoning fragment. The
    # final combined value is only for the terminal UI and would duplicate it in
    # Desktop (and may include a presentation-only separator).
    if WEB_MODE and not LIVE_REASON:
        _ui_event("reasoning_full", text=text)
    if len(text) > BLOCK_BODY_MAX:
        text = text[:BLOCK_BODY_MAX] + "\n[... размышление обрезано ...]"
    block = _add_block("reasoning", "Размышление", text, f"{len(text)} симв.")
    _print_collapsed(block)

def _print_command_status(ok: bool, elapsed: float, output: str,
                          exit_code=None, error_label=None) -> None:
    """Статус команды (галочка/крест и время) и свёрнутый блок с выводом."""
    icon = _status_icon(ok)
    if ok:
        line = f"{icon} Команда выполнена: {_format_duration(elapsed)}"
        print(_paint(line, "32"), flush=True)
        state = "exit 0"
    else:
        detail = f"код {exit_code}" if exit_code is not None else (error_label or "ошибка")
        line = f"{icon} Команда завершилась с ошибкой ({detail}): {_format_duration(elapsed)}"
        print(_paint(line, "31"), flush=True)
        state = f"exit {exit_code}" if exit_code is not None else (error_label or "ошибка")

    text = (output or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    n_lines = len(text.splitlines()) if text else 0
    if len(text) > BLOCK_BODY_MAX:
        text = text[:BLOCK_BODY_MAX] + "\n[... вывод обрезан ...]"
    block = _add_block("terminal", "Терминал", text or "(без вывода)", f"{state} · {n_lines} строк")
    _print_collapsed(block)

def _plural(n: int, forms) -> str:
    """_plural(5, ("результат", "результата", "результатов")) -> "результатов"."""
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return forms[1]
    return forms[2]

def _print_command_rejected() -> None:
    enc = (sys.stdout.encoding or "").lower()
    icon = "⊘" if "utf" in enc else "SKIP"
    print(_paint(f"{icon} Команда отклонена пользователем", "33"), flush=True)

def _permission_timeout_result(action: str) -> str:
    seconds = max(0.0, float(PERMISSION_TIMEOUT_SECONDS))
    if seconds < 60:
        duration = f"{seconds:g} с"
    else:
        minutes = seconds / 60
        duration = f"{minutes:g} минут"
    outcomes = {
        "Команда": "Команда НЕ выполнена.",
        "Запуск тестов": "Тесты НЕ запущены.",
        "Откат": "Откат НЕ выполнен.",
        "Файл": "Файл НЕ изменён.",
        "Чтение изображения": "Изображение не прочитано и не передано модели.",
    }
    outcome = outcomes.get(action, f"{action} НЕ выполнено.")
    return (f"ТАЙМ-АУТ ПОДТВЕРЖДЕНИЯ: пользователь не ответил за {duration}. "
            f"{outcome} Это не явный отказ. Не повторяй тот же запрос; попробуй другой безопасный путь, "
            "не обходя подтверждения, или сообщи пользователю, что требуется подтверждение.")

def _print_web_status(name: str, result: str, elapsed: float) -> None:
    """Статус-строка для web-инструментов: движок, объём, время."""
    enc = (sys.stdout.encoding or "").lower()
    skip_icon = "⊘" if "utf" in enc else "SKIP"
    if name == "web_search":
        if "УЖЕ выполнялся" in result:
            print(_paint(f"{skip_icon} Поиск уже был недавно — повтор пропущен", "33"), flush=True)
            return
        m = re.search(r"\(движок: ([^)]+)\)", result)
        if m:
            count = len(re.findall(r"^\[\d+\] ", result, re.M))
            line = (f"{_status_icon(True)} Поиск: движок {m.group(1)} · "
                    f"{count} {_plural(count, ('результат', 'результата', 'результатов'))} · "
                    f"{_format_duration(elapsed)}")
            print(_paint(line, "32"), flush=True)
        else:
            line = f"{_status_icon(False)} Поиск: все движки вернули пусто · {_format_duration(elapsed)}"
            print(_paint(line, "31"), flush=True)
    elif name == "web_fetch":
        if "УЖЕ загружалась" in result:
            print(_paint(f"{skip_icon} Страница уже загружалась — повтор пропущен", "33"), flush=True)
        elif result.startswith("ОШИБКА загрузки") or not result.strip():
            line = f"{_status_icon(False)} Страница не загрузилась · {_format_duration(elapsed)}"
            print(_paint(line, "31"), flush=True)
        else:
            title = result.splitlines()[0].lstrip("# ").strip()[:60] if result else ""
            line = f"{_status_icon(True)} Страница: {title} · {_format_duration(elapsed)}"
            print(_paint(line, "32"), flush=True)

LIVE_TAIL = 3

class _LiveArea:
    """Область из нескольких строк внизу экрана, которая перерисовывается на месте."""

    def __init__(self):
        self.lock = threading.RLock()
        self.prev = 0

    def show(self, rows: list) -> None:
        if WEB_MODE or not sys.stdout.isatty():
            return
        with self.lock:
            if PANEL.is_open():
                return
            out = []
            if self.prev:
                out.append(f"\x1b[{self.prev}A\r\x1b[J")
            for row in rows:
                out.append("\r\x1b[2K" + row + "\n")
            sys.stdout.write("".join(out))
            sys.stdout.flush()
            self.prev = len(rows)

    def clear(self) -> None:
        with self.lock:
            if self.prev and sys.stdout.isatty():
                sys.stdout.write(f"\x1b[{self.prev}A\r\x1b[J")
                sys.stdout.flush()
            self.prev = 0

LIVE_AREA = _LiveArea()

def _live_rows(lines: list, status: str) -> list:
    width = _term_width()
    tail = [ln for ln in _wrap_text("\n".join(lines), width) if ln.strip()][-LIVE_TAIL:]
    rows = [_paint("    " + ln, "90") for ln in tail]
    rows.append(_paint(status, "36"))
    return rows

def _reason_lines() -> list:
    return "".join(LIVE_REASON).splitlines()

def _input_row() -> str:
    """Строка набора текста внизу живой области: видна, пока модель пишет."""
    text = bytes(INJECT["buf"]).decode("utf-8", "replace").replace("\n", " ⏎ ")
    shown = text[-max(10, _term_width() - 8):]
    return _paint("  ✎ " + shown + "▌", "97")

def _show_live() -> None:
    LIVE_AREA.show(_live_rows(_reason_lines(), INJECT.get("status", "")) + [_input_row()])

def _queue_typed_text() -> None:
    """Текст, набранный, но не отправленный к моменту конца ответа, уходит следующим сообщением."""
    text = bytes(INJECT["buf"]).decode("utf-8", "replace").strip()
    INJECT["buf"].clear()
    if text:
        INJECT["queue"].append(text)
        INJECT["cut"] = True

_INTERRUPTED = {"flag": False, "reason": ""}

INJECT = {"buf": bytearray(), "queue": [], "cut": False, "was_cut": False, "after_cr": False}

def _more_input(fd) -> bool:
    """Сразу после переноса строки пришёл ещё ввод: это вставка текста, не отправка."""
    import select as _select
    try:
        return bool(_select.select([fd], [], [], 0.04)[0])
    except (OSError, ValueError):
        return False

class _KeyWatch:
    """Слушает только Ctrl+Пробел и Tab: во время команды и на Windows во время ответа.
    Остальные клавиши здесь не обрабатываются (Esc и Ctrl+C - в _Cancel на Linux/macOS)."""

    def __init__(self):
        self.event = threading.Event()
        self._fd = None
        self._saved = None
        self._thread = None

    def start(self):
        if WEB_MODE or not (sys.stdin and sys.stdin.isatty()):
            return self
        if os.name == "nt":
            self._thread = threading.Thread(target=self._loop_win, daemon=True)
            self._thread.start()
            return self
        try:
            import termios
            import tty
            self._fd = sys.stdin.fileno()
            self._saved = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        except Exception:  # noqa: BLE001
            self._fd = None
            return self
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        import select
        while not self.event.is_set():
            try:
                ready, _, _ = select.select([self._fd], [], [], 0.1)
                if not ready:
                    continue
                ch = os.read(self._fd, 1)
            except (OSError, ValueError):
                return
            if not ch:
                return
            if ch == b"\x00":  # Ctrl+Пробел
                toggle_full()
            elif ch == b"\t":
                PANEL.toggle()
            elif ch == b"\x1b":  # F2 приходит как ESC O Q
                if _read_escape_tail(self._fd) == "Q":
                    toggle_full()

    def _loop_win(self):
        import msvcrt
        while not self.event.is_set():
            if not msvcrt.kbhit():
                time.sleep(0.05)
                continue
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                ch2 = msvcrt.getwch()
                if ch == "\x00" and ch2 in (" ", "\x39"):  # Ctrl+Пробел (код не проверен на ПК)
                    toggle_full()
                elif ch2 == "<":  # F2
                    toggle_full()
                continue
            if ch == "\t":
                PANEL.toggle()

    def stop(self):
        self.event.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None
        if self._fd is not None and self._saved is not None:
            try:
                import termios
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            except Exception:  # noqa: BLE001
                pass
        self._fd = None
        self._saved = None

@contextmanager
def _raw_mode():
    """Raw-режим терминала для чтения стрелок (POSIX). На Windows не нужен."""
    if os.name == "nt":
        yield
        return
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

def _read_key_posix(timeout: float | None = None) -> str | None:
    import select
    fd = sys.stdin.fileno()
    deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)

    def _next_byte(max_wait=None):
        end = None if max_wait is None else time.monotonic() + max(0.0, max_wait)
        if deadline is not None:
            end = deadline if end is None else min(end, deadline)
        while True:
            if _restart_requested():
                raise _AgentRestartRequested
            if end is not None and time.monotonic() >= end:
                return None
            wait = 0.1 if end is None else max(0.0, min(0.1, end - time.monotonic()))
            r, _, _ = select.select([fd], [], [], wait)
            if r:
                data = os.read(fd, 1)
                return data.decode("utf-8", "ignore") if data else "ctrl_c"

    ch = _next_byte()
    if ch is None:
        return None
    if ch == "\x1b":
        c2 = _next_byte(0.03)
        if c2 in ("[", "O"):
            c3 = _next_byte(0.03)
            if c3 == "A":
                return "up"
            if c3 == "B":
                return "down"
        return "esc"
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x03":
        return "ctrl_c"
    if ch in ("\x7f", "\x08"):
        return "backspace"
    return ch

def _read_key_win(timeout: float | None = None) -> str | None:
    import msvcrt
    deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)

    def _next_key():
        while not msvcrt.kbhit():
            if _restart_requested():
                raise _AgentRestartRequested
            if deadline is not None and time.monotonic() >= deadline:
                return None
            time.sleep(0.05 if deadline is None else max(0.0, min(0.05, deadline - time.monotonic())))
        if deadline is not None and time.monotonic() >= deadline:
            return None
        return msvcrt.getwch()

    ch = _next_key()
    if ch is None:
        return None
    if ch in ("\x00", "\xe0"):
        ch2 = _next_key()
        return None if ch2 is None else {"H": "up", "P": "down"}.get(ch2, "esc")
    if ch == "\r":
        return "enter"
    if ch == "\x03":
        return "ctrl_c"
    if ch == "\x08":
        return "backspace"
    if ch == "\x1b":
        return "esc"
    return ch

def _read_key(timeout: float | None = None) -> str | None:
    return _read_key_win(timeout) if os.name == "nt" else _read_key_posix(timeout)

def _note_ctx(messages) -> None:
    """Вызывать сразу после ответа модели: запоминаем реальный промпт и длину истории."""
    CTX_NOW.update({"n": len(messages), "real": LAST_STATS.get("prompt_tokens", 0)})

def _ctx_fmt(used: int) -> str:
    limit = CONTEXT_HINT
    free_pct = max(0, min(100, int((limit - used) * 100 / limit))) if limit else 0
    return f"контекст {used} из {limit} ток, свободно {free_pct}%"

