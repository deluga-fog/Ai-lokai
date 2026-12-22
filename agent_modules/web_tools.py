# Source section executed in agent.__dict__ by agent_modules.loader.
from __future__ import annotations

UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36")

TIMEOUT = 15

MAX_DOWNLOAD_BYTES = 5_000_000  # страницы тяжелее ~5 МБ не качаем: модель утонет в них

CONFIG = os.path.expanduser("~/.config/websearch.json")

SEARX_DEFAULT = os.environ.get("SEARX_URL", "https://searx.be")

SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "form", "iframe"}

def fetch(url, data=None, headers=None, timeout=TIMEOUT):
    """Вернуть (body:str, status:int); неизвестный исход не повторяется."""
    h = {"User-Agent": UA,
         "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
         "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7"}
    if headers:
        h.update(headers)
    form = data if isinstance(data, dict) else ({"q": data} if data else None)

    if shutil.which("curl"):
        # Не используем --compressed: некоторые Windows-сборки curl собраны без
        # поддержки сжатия и завершаются с ошибкой ещё до сетевого запроса.
        cmd = ["curl", "-sSL", "-m", str(timeout),
               "--max-filesize", str(MAX_DOWNLOAD_BYTES),
               "-A", h.get("User-Agent", UA),
               "-H", "Accept-Language: " + h["Accept-Language"]]
        for k, v in (headers or {}).items():
            cmd += ["-H", f"{k}: {v}"]
        if form:
            for k, v in form.items():
                cmd += ["--data-urlencode", f"{k}={v}"]
        cmd.append(url)
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=timeout + 10,
                               creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.environ.get("AI_DESKTOP_WINDOWED") == "1" and os.name == "nt" else 0))
            if p.returncode == 63:  # --max-filesize сработал
                return "__ERR__страница больше 5 МБ, загрузка остановлена", 0
            if p.returncode == 0:
                _set_fetch_err("")
                return p.stdout.decode("utf-8", "replace"), 200
            _set_fetch_err(f"curl код {p.returncode}: "
                           + p.stderr.decode("utf-8", "replace").strip()[:160])
            return "__ERR__исход запроса неизвестен; автоматический повтор отключён", 0
        except FileNotFoundError:
            # The executable did not start; no network request was made.
            pass
        except Exception as e:
            _set_fetch_err(f"curl ошибка: {type(e).__name__}: {str(e)[:160]}")
            return "__ERR__исход запроса неизвестен; автоматический повтор отключён", 0

    try:
        body = urllib.parse.urlencode(form).encode() if form else None
        req = urllib.request.Request(url, data=body, headers=h)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(MAX_DOWNLOAD_BYTES)
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            _set_fetch_err("")
            return raw.decode("utf-8", "replace"), r.status
    except Exception as e:
        _set_fetch_err(f"{type(e).__name__}: {str(e)[:160]}")
        return f"__ERR__{e}", 0

class _PublicFetchError(Exception):
    pass

def _public_fetch_destination(url: str):
    """Parse a public HTTP(S) destination and pin its DNS result for the request."""
    if not isinstance(url, str) or not url or any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in url):
        raise _PublicFetchError("некорректный URL")
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname
        explicit_port = parsed.port
    except (ValueError, UnicodeError) as e:
        raise _PublicFetchError("некорректный URL") from e
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not host:
        raise _PublicFetchError("разрешены только публичные http/https URL")
    if parsed.username is not None or parsed.password is not None:
        raise _PublicFetchError("учётные данные в URL запрещены")
    port = explicit_port if explicit_port is not None else (443 if scheme == "https" else 80)
    if port != (443 if scheme == "https" else 80):
        raise _PublicFetchError("разрешены только стандартные порты 80 и 443")
    if "%" in host:
        raise _PublicFetchError("зоны IPv6 в URL запрещены")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            host_ascii = host.rstrip(".").encode("idna").decode("ascii").lower()
        except UnicodeError as e:
            raise _PublicFetchError("некорректное имя хоста") from e
        if (not host_ascii or host_ascii == "localhost"
                or host_ascii.endswith((".localhost", ".local", ".internal"))):
            raise _PublicFetchError("локальные имена хостов запрещены")
        try:
            infos = socket.getaddrinfo(host_ascii, port, type=socket.SOCK_STREAM)
        except OSError as e:
            raise _PublicFetchError(f"не удалось разрешить хост: {e}") from e
        addresses = []
        for info in infos:
            try:
                ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
            except (IndexError, TypeError, ValueError) as e:
                raise _PublicFetchError("некорректный DNS-ответ") from e
            if not ip.is_global:
                raise _PublicFetchError("URL запрещён: хост разрешается во внутренний/непубличный IP")
            address = ip.compressed
            if address not in addresses:
                addresses.append(address)
        if not addresses:
            raise _PublicFetchError("URL запрещён: у хоста нет публичных IP")
    else:
        if not literal.is_global:
            raise _PublicFetchError("URL запрещён: адрес не является публичным")
        host_ascii = literal.compressed
        addresses = [host_ascii]
    return parsed, host_ascii, port, tuple(addresses)

class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP connection pinned to an already-vetted IP to prevent DNS rebinding."""
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port, timeout=timeout)
        self._pinned_address = address

    def connect(self):
        self.sock = socket.create_connection((self._pinned_address, self.port), self.timeout, self.source_address)

class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to an IP while retaining hostname TLS validation/SNI."""
    def __init__(self, host: str, port: int, address: str, timeout: float):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._pinned_address = address

    def connect(self):
        raw = socket.create_connection((self._pinned_address, self.port), self.timeout, self.source_address)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise

def _public_page_get_once(parsed, host: str, port: int, addresses: tuple[str, ...], timeout: float):
    path = urllib.parse.quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    if parsed.query:
        path += "?" + urllib.parse.quote(parsed.query, safe="/%?:@!$&'()*+,;=-._~&=+")
    host_header = f"[{host}]" if ":" in host else host
    headers = {
        "Host": host_header,
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    last_error = None
    for address in addresses:
        conn = None
        try:
            conn_type = _PinnedHTTPSConnection if parsed.scheme.lower() == "https" else _PinnedHTTPConnection
            conn = conn_type(host, port, address, timeout)
            conn.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
            for key, value in headers.items():
                conn.putheader(key, value)
            conn.endheaders()
            response = conn.getresponse()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            if response.status in (301, 302, 303, 307, 308) or response.status >= 400:
                body = b""
            else:
                body = response.read(MAX_DOWNLOAD_BYTES + 1)
                if len(body) > MAX_DOWNLOAD_BYTES:
                    raise _PublicFetchError("страница больше 5 МБ")
            encoding = response_headers.get("content-encoding", "").lower().strip()
            if body and encoding in ("gzip", "x-gzip"):
                try:
                    with gzip.GzipFile(fileobj=io.BytesIO(body)) as gz:
                        body = gz.read(MAX_DOWNLOAD_BYTES + 1)
                except (OSError, EOFError) as e:
                    raise _PublicFetchError(f"ошибка распаковки gzip: {e}") from e
                if len(body) > MAX_DOWNLOAD_BYTES:
                    raise _PublicFetchError("распакованная страница больше 5 МБ")
            elif body and encoding not in ("", "identity"):
                raise _PublicFetchError(f"неподдерживаемое сжатие страницы: {encoding}")
            return response.status, response_headers, body
        except _PublicFetchError:
            raise
        except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError, UnicodeError) as e:
            last_error = e
        finally:
            if conn is not None:
                conn.close()
    if last_error is None:
        raise _PublicFetchError("соединение не установлено")
    raise _PublicFetchError(f"ошибка соединения: {type(last_error).__name__}: {last_error}")

def _fetch_public_page(url: str, timeout: float = TIMEOUT, max_redirects: int = 5):
    """Follow redirects manually; revalidate and DNS-pin every hop."""
    current = url
    for hop in range(max_redirects + 1):
        parsed, host, port, addresses = _public_fetch_destination(current)
        status, headers, body = _public_page_get_once(parsed, host, port, addresses, timeout)
        if status not in (301, 302, 303, 307, 308):
            if status < 200 or status >= 400:
                return f"__ERR__HTTP {status}", status, current
            charset_match = re.search(r"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", headers.get("content-type", ""), re.I)
            charset = charset_match.group(1) if charset_match else "utf-8"
            try:
                text = body.decode(charset, errors="replace")
            except LookupError:
                text = body.decode("utf-8", errors="replace")
            return text, status, current
        location = headers.get("location")
        if not location:
            return "__ERR__redirect without Location", status, current
        if hop >= max_redirects:
            raise _PublicFetchError("слишком много перенаправлений")
        current = urllib.parse.urljoin(current, location)
    raise _PublicFetchError("слишком много перенаправлений")

def _safe_read_page(url: str, timeout: float = TIMEOUT):
    try:
        return _fetch_public_page(url, timeout=timeout)
    except _PublicFetchError as e:
        return f"__ERR__{e}", 0, url
    except Exception as e:  # noqa: BLE001 — сетевые ошибки возвращаются в формате fetch()
        return f"__ERR__{type(e).__name__}: {e}", 0, url

class Textizer(HTMLParser):
    def __init__(self, keep_links=False):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.links, self.title = [], 0, [], ""
        self._in_title = False
        self.keep_links = keep_links
        self.block = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "pre", "section", "article"}

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.block:
            self.out.append("\n")
        if tag == "a" and self.keep_links:
            href = dict(attrs).get("href", "")
            if href.startswith(("http", "/")):
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag in SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.block:
            self.out.append("\n")

    def handle_data(self, d):
        if self._in_title:  # заголовок внутри <head>, который целиком в SKIP
            self.title += d
        if self.skip:
            return
        t = d.strip()
        if t:
            self.out.append(t + " ")

    def text(self):
        t = "".join(self.out)
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r"\n\s*\n\s*", "\n\n", t)
        return t.strip()

def to_text(page, keep_links=False):
    p = Textizer(keep_links)
    try:
        p.feed(page)
    except Exception:
        pass
    return p

def strip_tags(s):
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()

def clean_ddg_url(u):
    """DDG отдаёт ссылки-редиректы вида //duckduckgo.com/l/?uddg=<urlencoded>"""
    if "uddg=" in u:
        m = re.search(r"uddg=([^&]+)", u)
        if m:
            return urllib.parse.unquote(m.group(1))
    if u.startswith("//"):
        u = "https:" + u
    return u

def _mk(title, url, snip=""):
    return {"title": strip_tags(title)[:200], "url": url, "snippet": strip_tags(snip)[:400]}

def srch_ddg_lite(q, n=10):
    page, st = fetch("https://lite.duckduckgo.com/lite/", data=q)
    if st == 202 or "anomaly" in (page or "").lower():
        _set_fetch_err("DuckDuckGo: проверка бота (HTTP 202)")
    res = []
    for m in re.finditer(r'<a[^>]+class="result-link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        res.append(_mk(m.group(2), clean_ddg_url(m.group(1))))
    snips = re.findall(r'class="result-snippet"[^>]*>(.*?)</td>', page, re.S)
    for i, s in enumerate(snips):
        if i < len(res):
            res[i]["snippet"] = strip_tags(s)[:400]
    return res[:n]

def srch_ddg_html(q, n=10):
    page, st = fetch("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(q))
    if st == 202 or "anomaly" in (page or "").lower():
        _set_fetch_err("DuckDuckGo: проверка бота (HTTP 202)")
    res = []
    for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        res.append(_mk(m.group(2), clean_ddg_url(m.group(1))))
    snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.S)
    for i, s in enumerate(snips):
        if i < len(res):
            res[i]["snippet"] = strip_tags(s)[:400]
    return res[:n]

def srch_brave(q, n=10):
    page, st = fetch("https://search.brave.com/search?q=" + urllib.parse.quote(q))
    res = []
    for b in re.split(r'data-type="web"', page)[1:]:
        urls = [u for u in re.findall(r'href="(https?://[^"]+)"', b)
                if "brave.com" not in u and "imgs.search" not in u]
        if not urls:
            continue
        tm = re.search(r'class="title[^"]*"[^>]*title="([^"]*)"', b)
        title = html.unescape(tm.group(1)) if tm else ""
        if not title:
            tm2 = re.search(r'class="title[^"]*"[^>]*>(.*?)</div>', b, re.S)
            title = strip_tags(tm2.group(1)) if tm2 else ""
        if not title:
            continue
        # сниппет = самый длинный текстовый узел блока, не совпадающий с заголовком
        cands = [strip_tags(x) for x in re.findall(r">([^<>]+)<", b)]
        cands = [c for c in cands if len(c) > 45 and c != title
                 and not c.startswith("http") and "{" not in c and "›" not in c]
        snip = max(cands, key=len) if cands else ""
        res.append(_mk(title, urls[0], snip))
        if len(res) >= n:
            break
    return res

def _bing_real_url(u):
    """Bing оборачивает ссылку в bing.com/ck/a?...&u=a1<base64>. Достаём настоящий адрес."""
    if "bing.com/ck/a" not in u:
        return u
    m = re.search(r"[?&]u=([^&]+)", u)
    if not m:
        return u
    v = urllib.parse.unquote(m.group(1))
    if v.startswith("a1"):
        v = v[2:]
    try:
        return base64.urlsafe_b64decode(v + "=" * (-len(v) % 4)).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return u

def srch_bing(q, n=10):
    page, st = fetch("https://www.bing.com/search?q=" + urllib.parse.quote(q) + f"&count={max(n*2,20)}")
    res = []
    for block in re.split(r'<li[^>]+class="b_algo"', page or "")[1:]:
        block = block.split("</li>")[0]
        am = re.search(r'<a[^>]+href="(https?://[^"]+)"', block)
        if not am:
            continue
        url = _bing_real_url(html.unescape(am.group(1)))
        if "bing.com" in url:
            continue
        tm = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        title = strip_tags(tm.group(1)) if tm else ""
        pm = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        snip = strip_tags(pm.group(1))[:400] if pm else ""
        if title:
            res.append(_mk(title, url, snip))
        if len(res) >= n:
            break
    return res

def srch_mojeek(q, n=10):
    page, st = fetch("https://www.mojeek.com/search?q=" + urllib.parse.quote(q))
    res = []
    for m in re.finditer(r'<a[^>]+class="ob"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a[^>]+class="ob"|<h2|$)',
                         page, re.S):
        sm = re.search(r'<p class="s"[^>]*>(.*?)</p>', m.group(3), re.S)
        res.append(_mk(m.group(2), m.group(1), sm.group(1) if sm else ""))
        if len(res) >= n:
            break
    return res

def srch_searx(q, n=10):
    for base in [SEARX_DEFAULT, "https://searxng.site", "https://search.inetol.net"]:
        page, st = fetch(f"{base}/search?q={urllib.parse.quote(q)}")
        if "<article" not in page:
            continue
        res = []
        for art in re.findall(r"<article.*?</article>", page, re.S)[:n]:
            um = re.search(r'<a[^>]+href="(https?://[^"]+)"[^>]*class="url_header"', art) \
                 or re.search(r'href="(https?://[^"]+)"[^>]*class="url_wrapper"', art) \
                 or re.search(r'<a[^>]+href="(https?://[^"]+)"', art)
            tm = re.search(r"<h3>.*?<a[^>]*>(.*?)</a>", art, re.S) or re.search(r"<h3>(.*?)</h3>", art, re.S)
            pm = re.search(r'<p class="content">(.*?)</p>', art, re.S)
            if um and tm:
                res.append(_mk(tm.group(1), um.group(1), pm.group(1) if pm else ""))
        if res:
            return res
    return []

def srch_generic(q, n=10):
    """Аварийный сбор ссылок: сначала Bing, затем Brave."""
    query = urllib.parse.quote(q)
    for prefix, host in (("https://www.bing.com/search?q=", "bing"),
                         ("https://search.brave.com/search?q=", "brave")):
        page, _ = fetch(prefix + query)
        seen, res = set(), []
        for m in re.finditer(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', page or "", re.S):
            url, title = html.unescape(m.group(1)), strip_tags(m.group(2))
            if host == "bing":
                url = _bing_real_url(url)
            bad_hosts = ("bing.com", "search.brave.com", "imgs.search")
            if url in seen or len(title) < 15 or any(h in url.lower() for h in bad_hosts):
                continue
            seen.add(url)
            res.append(_mk(title, url))
            if len(res) >= n:
                break
        if res:
            return res
    return []

ENGINES = [
    ("bing", srch_bing),
    ("ddg-html", srch_ddg_html),
    ("ddg-lite", srch_ddg_lite),
    ("mojeek", srch_mojeek),
    ("searx", srch_searx),
    # Brave остаётся запасным: его текущий HTML-парсер иногда смешивает заголовки и ссылки.
    ("brave", srch_brave),
]

ENGINE_MAP = dict(ENGINES)

def load_order():
    """Bing остаётся быстрым первым источником, DDG HTML — точным вторым; Brave последним."""
    default = [e for e, _ in ENGINES]
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
        saved = data.get("order", []) if isinstance(data, dict) else []
        if not isinstance(saved, list):
            saved = []
    except Exception:
        saved = []

    middle = ["ddg-html"] if "ddg-html" in ENGINE_MAP else []
    for item in saved:
        if (isinstance(item, str) and item in ENGINE_MAP
                and item not in ("bing", "ddg-html", "brave") and item not in middle):
            middle.append(item)
    middle.extend(e for e in default if e not in ("bing", "ddg-html", "brave") and e not in middle)
    order = (["bing"] if "bing" in ENGINE_MAP else []) + middle
    if "brave" in ENGINE_MAP:
        order.append("brave")
    return order

def save_order(order):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    try:
        with open(CONFIG, "w") as f:
            json.dump({"order": order}, f)
    except Exception:
        pass

def raw_github(url):
    """Страница репозитория на GitHub рендерится JS — лучше взять сырой README."""
    m = re.match(r"https://github\.com/([^/]+)/([^/#?]+)(?:/tree/([^/]+))?/?$", url)
    if not m:
        return None
    user, repo, br = m.group(1), m.group(2), m.group(3) or "HEAD"
    for branch in ([br] if br != "HEAD" else ["main", "master"]):
        for name in ("README.md", "readme.md", "README.MD"):
            raw_url = ("https://raw.githubusercontent.com/" +
                       "/".join(urllib.parse.quote(part, safe="") for part in (user, repo, branch, name)))
            body, status, _final_url = _safe_read_page(raw_url)
            if status == 200 and body and not body.startswith("__ERR__"):
                return f"# README {user}/{repo}\n\n" + body
    return None

def read_url(url, limit=20000, links=False):
    source_url = url
    if "github.com" in url and "raw.githubusercontent" not in url:
        page = raw_github(url)
        if page:
            status = 200
        else:
            page, status, source_url = _safe_read_page(url)
    else:
        page, status, source_url = _safe_read_page(url)
    if page.startswith("__ERR__"):
        return f"ОШИБКА загрузки {source_url}: {page[7:]}"
    p = to_text(page, keep_links=links)
    body = p.text()
    out = [f"# {p.title.strip() or source_url}", f"# URL: {source_url}", ""]
    out.append(body[:limit])
    if len(body) > limit:
        out.append(f"\n... [обрезано, всего {len(body)} символов]")
    if links:
        seen, ls = set(), []
        for link in p.links:
            full = urllib.parse.urljoin(source_url, link)
            if full not in seen:
                seen.add(full)
                ls.append(full)
        out.append("\n## Ссылки на странице:\n" + "\n".join(ls[:60]))
    return "\n".join(out)

_LAST_FETCH_ERR = [""]

_SEARCH_TRACE = []   # по каждому движку: что случилось (для честного ответа модели)

_SEARCH_DIAGNOSTICS_LOCK = threading.Lock()

_SEARCH_DIAGNOSTICS = {
    "status": "not_checked", "started_at": None, "completed_at": None,
    "elapsed_ms": None, "started_monotonic": None,
    "engines": [], "result_count": None, "selected_engines": [],
}

def _search_diagnostics_begin() -> str:
    diagnostic_id = uuid.uuid4().hex
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    started_monotonic = time.monotonic()
    with _SEARCH_DIAGNOSTICS_LOCK:
        _SEARCH_DIAGNOSTICS.clear()
        _SEARCH_DIAGNOSTICS.update({
            "id": diagnostic_id, "status": "running", "started_at": now,
            "completed_at": None, "elapsed_ms": None,
            "started_monotonic": started_monotonic,
            "engines": [], "result_count": None, "selected_engines": [],
        })
    return diagnostic_id

def _search_diagnostics_engine(diagnostic_id: str, name: str, status: str,
                               raw_count: int = 0, relevant_count: int = 0) -> None:
    allowed_statuses = {"results", "no_results", "network_error", "error", "irrelevant"}
    if status not in allowed_statuses or name not in ENGINE_MAP and name != "generic-fallback":
        return
    entry = {"id": name, "status": status,
             "raw_count": max(0, min(1000, int(raw_count))),
             "relevant_count": max(0, min(1000, int(relevant_count)))}
    with _SEARCH_DIAGNOSTICS_LOCK:
        if _SEARCH_DIAGNOSTICS.get("id") == diagnostic_id:
            _SEARCH_DIAGNOSTICS["engines"].append(entry)

def _search_diagnostics_finish(diagnostic_id: str, results: list, engine_names: list[str]) -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with _SEARCH_DIAGNOSTICS_LOCK:
        if _SEARCH_DIAGNOSTICS.get("id") != diagnostic_id:
            return
        entries = _SEARCH_DIAGNOSTICS.get("engines", [])
        started_monotonic = _SEARCH_DIAGNOSTICS.get("started_monotonic")
        elapsed_ms = (max(0, min(3600000, int((time.monotonic() - started_monotonic) * 1000)))
                      if isinstance(started_monotonic, (int, float)) else None)
        has_errors = any(item.get("status") in {"network_error", "error"} for item in entries)
        has_responses = any(item.get("status") in {"results", "no_results", "irrelevant"} for item in entries)
        _SEARCH_DIAGNOSTICS.update({
            "status": ("results" if results else "network_error" if has_errors and not has_responses
                       else "no_results"),
            "completed_at": now,
            "elapsed_ms": elapsed_ms,
            "result_count": max(0, min(20, len(results))),
            "selected_engines": [name for name in engine_names if name in ENGINE_MAP or name == "generic-fallback"],
        })

def desktop_search_diagnostics() -> dict:
    """Return coarse network status only; never expose query, URLs, snippets, or errors."""
    with _SEARCH_DIAGNOSTICS_LOCK:
        snapshot = copy.deepcopy(_SEARCH_DIAGNOSTICS)
    snapshot.pop("id", None)
    snapshot.pop("started_monotonic", None)
    return snapshot

_SEARCH_STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "onto", "how", "what", "where", "when", "why", "who", "which",
    "best", "top", "recommended", "recommend", "guide", "guides", "review", "reviews", "official", "latest", "new",
    "current", "free", "online", "good", "popular", "please", "about", "find", "search",
    "как", "что", "где", "когда", "зачем", "почему", "для", "про", "при", "над", "под", "или", "без", "самый",
    "самая", "самое", "лучший", "лучшие", "лучшее", "рекомендуемые", "рекомендуемый", "последние", "новые",
    "официальный", "инструкция", "обзор", "подборка", "найди", "поиск", "пожалуйста",
}

_SEARCH_RU_SUFFIXES = tuple(sorted({
    "иями", "ями", "ами", "иях", "ьями", "ого", "его", "ому", "ему", "ыми", "ими",
    "ая", "яя", "ое", "ее", "ые", "ие", "ый", "ий", "ой", "ую", "юю",
    "ом", "ем", "ам", "ям", "ах", "ях", "ей", "ов", "ев", "а", "я", "ы", "и", "у", "ю", "е", "о", "ь",
}, key=len, reverse=True))

_SEARCH_EN_UNCOUNTABLE_S = {"news", "series", "species", "physics", "mathematics", "economics", "politics"}

def _search_words(value: str) -> set[str]:
    return {word for word in re.findall(r"[^\W_]+", str(value or "").casefold())
            if (len(word) >= 3 or word.isdigit()) and word not in _SEARCH_STOPWORDS}

def _search_word_forms(word: str) -> set[str]:
    """Exact form plus conservative English plurals / Russian endings, never arbitrary prefixes."""
    word = str(word or "").casefold()
    forms = {word}
    if re.fullmatch(r"[a-z]+", word):
        if word in _SEARCH_EN_UNCOUNTABLE_S:
            return forms
        if len(word) > 4 and word.endswith("ies"):
            forms.add(word[:-3] + "y")
        if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
            forms.add(word[:-1])
        if len(word) > 5 and word.endswith("es"):
            forms.add(word[:-2])
    elif re.fullmatch(r"[а-яё]+", word):
        for suffix in _SEARCH_RU_SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 4:
                forms.add(word[:-len(suffix)])
                break
    return forms

def _search_term_matches(query_term: str, result_term: str) -> bool:
    return bool(_search_word_forms(query_term) & _search_word_forms(result_term))

def _search_query_terms(query: str) -> list[str]:
    """Stable unique terms; inflectional forms of the same word count only once."""
    terms = []
    for word in sorted(_search_words(query)):
        if not any(_search_term_matches(word, old) for old in terms):
            terms.append(word)
    return terms

SEARCH_RESULT_MIN_SCORE = 0.25

SEARCH_SOURCE_GOOD_SCORE = 0.68

def _search_result_score(query: str, result: dict) -> float:
    """Weighted query-term coverage: title > snippet > URL."""
    query_terms = _search_query_terms(query)
    if not query_terms:
        return 1.0
    fields = [("title", 3), ("snippet", 2), ("url", 1)]
    field_terms = [(weight, _search_words(result.get(field, ""))) for field, weight in fields]
    score = 0
    for term in query_terms:
        for weight, candidates in field_terms:
            if any(_search_term_matches(term, candidate) for candidate in candidates):
                score += weight
                break
    return score / (3 * len(query_terms))

def _search_result_relevant(query: str, result: dict) -> bool:
    """Reject results with weak keyword coverage or no match on a distinctive term."""
    query_terms = _search_query_terms(query)
    if not query_terms:
        return True  # A query made only of generic words has no safe relevance anchors.
    if _search_result_score(query, result) < SEARCH_RESULT_MIN_SCORE:
        return False
    result_terms = _search_words(" ".join(str(result.get(key) or "") for key in ("title", "snippet", "url")))
    matched = {term for term in query_terms
               if any(_search_term_matches(term, candidate) for candidate in result_terms)}
    # Multiword queries need at least two distinct matches: one shared keyword
    # must not let an unrelated page through merely because it names a brand.
    return len(matched) >= (1 if len(query_terms) == 1 else 2)

_SEARCH_SERP_HOSTS = {
    "bing.com", "duckduckgo.com", "brave.com", "yahoo.com", "google.com",
    "mojeek.com", "searx.be", "searxng.site", "search.inetol.net", "yandex.ru", "yandex.com",
}

def _is_search_serp_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower().removeprefix("www.")
        params = urllib.parse.parse_qs(parsed.query)
        return host in _SEARCH_SERP_HOSTS and (
            parsed.path.startswith("/search") or "q" in params or "p" in params
        )
    except ValueError:
        return False

def _search_result_url_key(url: str) -> str:
    """Canonical key for cross-engine deduplication, ignoring common tracking parameters."""
    try:
        parsed = urllib.parse.urlsplit(str(url or "").strip())
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if not host:
            return ""
        port = parsed.port
        if port not in (None, 80, 443):
            host += f":{port}"
        path = (parsed.path or "/").rstrip("/") or "/"
        tracking = {"fbclid", "gclid", "yclid", "ref", "ref_src", "mc_cid", "mc_eid"}
        query = sorted(
            (key, value) for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in tracking
        )
        suffix = urllib.parse.urlencode(query)
        return host + path + ("?" + suffix if suffix else "")
    except ValueError:
        return str(url or "").strip().lower()

def _set_fetch_err(msg):
    _LAST_FETCH_ERR[0] = msg

SEARCH_MIN_RELEVANT = 3

SEARCH_RERANKER = None  # optional callback: (query, list[dict]) -> reordered/subset results

_SEARCH_ROTATION = {"index": 0}

_SEARCH_ROTATION_LOCK = threading.Lock()

def search_web(q, n=8):
    """Ротирует движки, оценивает качество, фильтрует выдачу и добирает уникальные релевантные ссылки."""
    diagnostic_id = _search_diagnostics_begin()
    base_order = list(load_order())
    _SEARCH_TRACE.clear()
    if not base_order:
        base_order = [name for name, _fn in ENGINES]
    if base_order:
        with _SEARCH_ROTATION_LOCK:
            start = _SEARCH_ROTATION["index"] % len(base_order)
            _SEARCH_ROTATION["index"] += 1
        order = base_order[start:] + base_order[:start]
    else:
        order = []

    try:
        target = max(1, min(20, int(n)))
    except (TypeError, ValueError):
        target = 8
    fetch_n = min(20, max(target * 2, target))
    enough = min(target, SEARCH_MIN_RELEVANT)
    pool: dict[str, tuple[float, dict, str]] = {}
    best_engine = ""
    best_score = 0.0

    def merge(raw_results, engine_name):
        nonlocal best_engine, best_score
        scored = []
        for item in raw_results or []:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            try:
                parsed = urllib.parse.urlsplit(url)
                if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
                    continue
            except ValueError:
                continue
            if _is_search_serp_url(url):
                continue
            clean = {
                "title": str(item.get("title") or ""),
                "url": url,
                "snippet": str(item.get("snippet") or ""),
            }
            score = _search_result_score(q, clean)
            if score >= SEARCH_RESULT_MIN_SCORE and _search_result_relevant(q, clean):
                scored.append((score, clean))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        if scored and scored[0][0] > best_score:
            best_engine, best_score = engine_name, scored[0][0]
        for score, item in scored:
            key = _search_result_url_key(item["url"])
            if not key:
                continue
            old = pool.get(key)
            if old is None or score > old[0]:
                pool[key] = (score, item, engine_name)
        return scored

    for name in order:
        fn = ENGINE_MAP.get(name)
        if not fn:
            continue
        _LAST_FETCH_ERR[0] = ""
        try:
            raw_results = fn(q, fetch_n)
            exc = ""
        except Exception as e:  # noqa: BLE001
            raw_results, exc = [], f"{type(e).__name__}: {str(e)[:120]}"
        if not raw_results:
            if exc:
                _SEARCH_TRACE.append(f"{name}: ошибка ({exc})")
                diagnostic_status = "error"
            elif _LAST_FETCH_ERR[0]:
                _SEARCH_TRACE.append(f"{name}: нет связи ({_LAST_FETCH_ERR[0]})")
                diagnostic_status = "network_error"
            else:
                _SEARCH_TRACE.append(f"{name}: ответ без результатов")
                diagnostic_status = "no_results"
            _search_diagnostics_engine(diagnostic_id, name, diagnostic_status)
            continue

        scored = merge(raw_results, name)
        if len(scored) < len(raw_results):
            _SEARCH_TRACE.append(f"{name}: отфильтровано нерелевантных результатов: {len(raw_results) - len(scored)}")
        if not scored:
            _SEARCH_TRACE.append(f"{name}: {len(raw_results)} результатов не совпадают с запросом; пробую следующий движок")
            _search_diagnostics_engine(diagnostic_id, name, "irrelevant", len(raw_results), 0)
            continue
        _search_diagnostics_engine(diagnostic_id, name, "results", len(raw_results), len(scored))

        quality = scored[0][0]
        if len(pool) >= enough and quality >= SEARCH_SOURCE_GOOD_SCORE:
            break
        if quality < SEARCH_SOURCE_GOOD_SCORE:
            _SEARCH_TRACE.append(f"{name}: лучшая оценка релевантности {quality:.2f}; проверяю следующий движок")
        elif len(pool) < enough:
            _SEARCH_TRACE.append(f"{name}: качество хорошее, релевантных результатов {len(pool)}/{enough}; добираю выдачу")

    # Keep the existing generic fallback, but only add it when more sources may help.
    if len(pool) < enough or best_score < SEARCH_SOURCE_GOOD_SCORE:
        fallback_error = False
        _LAST_FETCH_ERR[0] = ""
        try:
            raw_results = srch_generic(q, fetch_n)
        except Exception:  # noqa: BLE001
            raw_results = []
            fallback_error = True
        if raw_results:
            scored = merge(raw_results, "generic-fallback")
            if scored:
                _search_diagnostics_engine(diagnostic_id, "generic-fallback", "results",
                                           len(raw_results), len(scored))
            else:
                _search_diagnostics_engine(diagnostic_id, "generic-fallback", "irrelevant",
                                           len(raw_results), 0)
                _SEARCH_TRACE.append(f"резервный поиск: {len(raw_results)} результатов не совпадают с запросом")
        else:
            fallback_status = ("error" if fallback_error else
                               "network_error" if _LAST_FETCH_ERR[0] else "no_results")
            _search_diagnostics_engine(diagnostic_id, "generic-fallback", fallback_status)

    if not pool:
        _search_diagnostics_finish(diagnostic_id, [], [])
        return [], "generic-fallback"

    ranked = sorted(pool.values(), key=lambda row: row[0], reverse=True)
    if callable(SEARCH_RERANKER):
        original_by_url = {_search_result_url_key(row[1]["url"]): row for row in ranked}
        try:
            proposed = SEARCH_RERANKER(
                q,
                [{**row[1], "score": row[0], "engine": row[2]} for row in ranked],
            )
            if isinstance(proposed, (list, tuple)) and proposed:
                reranked, seen = [], set()
                for item in proposed:
                    if not isinstance(item, dict):
                        continue
                    key = _search_result_url_key(item.get("url", ""))
                    row = original_by_url.get(key)
                    if row is None or key in seen:
                        continue
                    score, original, _engine = row
                    if score < SEARCH_RESULT_MIN_SCORE or not _search_result_relevant(q, original):
                        continue
                    reranked.append(row)
                    seen.add(key)
                if reranked:
                    ranked = reranked  # reorder/filter only; new URLs and false positives are ignored
        except Exception as e:  # noqa: BLE001
            _SEARCH_TRACE.append(f"rerank: ошибка ({type(e).__name__}: {str(e)[:100]}); оставляю лексический порядок")
    ranked = ranked[:target]
    engines = list(dict.fromkeys(row[2] for row in ranked))
    if (best_engine in ENGINE_MAP and best_score >= SEARCH_SOURCE_GOOD_SCORE
            and base_order and base_order[0] != best_engine):
        try:
            save_order([best_engine] + [engine for engine in base_order if engine != best_engine])
        except OSError:
            pass
    results = [row[1] for row in ranked]
    _search_diagnostics_finish(diagnostic_id, results, engines or ([best_engine] if best_engine else []))
    return results, ", ".join(engines) or best_engine or "generic-fallback"

_FETCHED_URLS = {}     # нормализованный URL -> (заголовок, символов)

_SEARCHED_QUERIES = {}  # нормализованный запрос -> (время, движок, кол-во)

_TURN_RUNTIME = contextvars.ContextVar("turn_runtime", default=None)

@contextmanager
def turn_runtime_scope(session: dict | None):
    # Persist only the uncertainty latch for the lifetime of this in-memory
    # session; never serialize it or treat it as exactly-once after restart.
    if isinstance(session, dict):
        state = session.setdefault("_b1_runtime", {})
        if not isinstance(state, dict):
            state = session["_b1_runtime"] = {}
    else:
        state = {}
    token = _TURN_RUNTIME.set({"session": state, "fetched": {}, "searched": {}})
    try:
        yield
    finally:
        _TURN_RUNTIME.reset(token)

def _turn_cache(name: str, fallback: dict) -> dict:
    state = _TURN_RUNTIME.get()
    return state[name] if state is not None else fallback

def _compact_runtime() -> dict:
    state = _TURN_RUNTIME.get()
    return state["session"] if state is not None else COMPACT_FAILS

def _normalize_url(url: str) -> str:
    try:
        u = urllib.parse.urlsplit(url.strip())
        path = u.path or "/"
        if path != "/":
            path = path.rstrip("/")
        return urllib.parse.urlunsplit((u.scheme.lower(), u.netloc.lower(), path, u.query, ""))
    except Exception:  # noqa: BLE001
        return url.strip()

def tool_web_search(query: str, read: str = "0") -> str:
    try:
        read_k = max(0, min(3, int(str(read).strip() or 0)))
    except ValueError:
        read_k = 0
    qkey = re.sub(r"\s+", " ", query.strip().lower())
    now = time.time()
    searched = _turn_cache("searched", _SEARCHED_QUERIES)
    hit = searched.get(qkey)
    if hit and now - hit[0] < 600 and read_k == 0:
        return (f"Такой поиск УЖЕ выполнялся недавно (движок: {hit[1]}, результатов: {hit[2]}). "
                "Результаты уже есть в истории выше - используй их, не ищи то же самое повторно. "
                "Нужны другие данные - переформулируй запрос.")
    res, eng = search_web(query, n=8)
    if not res:
        trace = "; ".join(_SEARCH_TRACE) or "движки не отвечали"
        net_down = bool(_SEARCH_TRACE) and all("нет связи" in t or "ошибка" in t for t in _SEARCH_TRACE)
        off_topic = any("не совпадают с запросом" in t for t in _SEARCH_TRACE)
        hint = ("Похоже, нет связи с интернетом с этого ПК: это НЕ значит, что по запросу ничего нет. "
                if net_down else
                "Поисковики вернули только результаты не по теме; не используй их и скажи пользователю, что выдача не совпала с запросом. "
                if off_topic else
                "Движки ответили, но без результатов: запрос мог быть узким или движки блокируют запрос. ")
        return ("Поиск не дал результатов. Причины по движкам: " + trace + ". " + hint +
                "Честно скажи пользователю именно это. НЕ используй отфильтрованные нерелевантные результаты, НЕ утверждай, что доступ к ресурсам "
                "ограничен или запрещён, и НЕ выдумывай ссылки и факты.")
    searched[qkey] = (now, eng, len(res))
    lines = [f"Результаты поиска (движок: {eng}):"]
    for i, r in enumerate(res, 1):
        line = f"[{i}] {r['title']}\n    {r['url']}"
        if r["snippet"]:
            line += f"\n    {r['snippet']}"
        lines.append(line)
    out = "\n".join(lines)
    for r in res[:read_k]:
        out += "\n\n" + "=" * 60 + "\n" + read_url(r["url"], limit=2500)
    return out

def tool_web_fetch(url: str, links: str = "") -> str:
    want_links = str(links).strip().lower() in ("1", "true", "yes", "да")
    key = _normalize_url(url) + ("|links" if want_links else "")
    fetched = _turn_cache("fetched", _FETCHED_URLS)
    if key in fetched:
        title, chars = fetched[key]
        return (f"Страница УЖЕ загружалась в этой сессии: {url} "
                f"(заголовок: {title!r}, {chars} символов текста). "
                "Повторная загрузка запрещена - текст уже есть в истории выше, используй его. "
                "Нужны другие данные - открой ДРУГУЮ страницу или дай финальный ответ.")
    text = read_url(url, limit=5500, links=want_links)
    if not text.startswith("ОШИБКА загрузки"):
        first = text.splitlines()[0].lstrip("# ").strip() if text else ""
        fetched[key] = (first[:80], len(text))
    return text

def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)

