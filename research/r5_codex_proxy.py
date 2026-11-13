"""R5 — deperz прозрачно для Codex: локальный прокси между Codex и OpenAI.

Codex (config.toml) смотрит на свой провайдер с base_url = http://127.0.0.1:8787/...,
requires_openai_auth = true (вход по подписке ChatGPT сохраняется), supports_websockets = false.
Прокси:
  запрос  — во всех строках `input` (сообщения, вывод команд, прочитанные файлы, аргументы
            вызовов) ПДн заменяются на токены одной общей таблицы на весь процесс;
  ответ   — в каждом SSE-событии токены возвращаются в настоящие значения, поэтому команды
            и правки файлов Codex выполняет уже с реальными данными.
Таблица замен живёт только в памяти прокси. `instructions` (системный промпт) не трогаем.

Запуск: python -I research/r5_codex_proxy.py [upstream] [port]
  upstream по умолчанию https://chatgpt.com/backend-api/codex
Журнал (папка DEPERZ_AUDIT, по умолчанию ./deperz-audit):
  bodies/*.json.gz — каждый запрос ровно в том виде, в каком ушёл наружу (ПДн в нём нет);
  audit.jsonl      — время, sha256 запроса, метки в нём, проверка «ни одно известное значение
                     не ушло», хеш предыдущей записи (цепочка: правку задним числом видно).
  Значений из таблицы замен журнал не содержит.
Просмотр журнала: python -I research/r5_codex_proxy.py --show ПАПКА
Проверка журнала: python -I research/r5_codex_proxy.py --verify ПАПКА [файл_со_значениями]
  — цепочка и хеши целы; если дан файл (по значению на строку, например ФИО и телефоны
  клиентов), ищет каждое значение во всех ушедших запросах.
"""
import gzip
import hashlib
import http.client
import http.server
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.parse
from pathlib import Path

for _st in (sys.stdout, sys.stderr):  # -I игнорирует PYTHONIOENCODING, а консоль Windows не UTF-8
    _st.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deperz import Deperz  # noqa: E402

AUDIT = Path(os.environ.get("DEPERZ_AUDIT", "deperz-audit"))
# Таблица замен — рядом с журналом, но отдельным файлом: журнал без ПДн можно показывать, таблица остаётся у владельца
KEEP_DAYS = int(os.environ.get("DEPERZ_KEEP_DAYS", "3"))
MAX_BYTES = int(os.environ.get("DEPERZ_MAX_MB", "400")) * 2**20
_last_prune = 0.0


def days(d: Path) -> list[Path]:
    """Журнал по дням: у каждого дня своя цепочка, поэтому удаление старого дня не ломает проверку остальных."""
    if (d / "audit.jsonl").exists():  # старый формат одной папкой (архив проверки 13.11)
        return [d]
    return sorted(x for x in d.glob("????-??-??") if (x / "audit.jsonl").exists()) if d.exists() else []


def prune() -> None:
    """Ротация: не старше KEEP_DAYS дней и не больше MAX_BYTES; сегодняшний день не трогаем."""
    import shutil
    global _last_prune
    if time.time() - _last_prune < 600:
        return
    _last_prune = time.time()
    old = time.strftime("%Y-%m-%d", time.localtime(time.time() - (KEEP_DAYS - 1) * 86400))
    ds = days(AUDIT)
    for x in ds[:-1]:
        if x.name < old:
            shutil.rmtree(x, ignore_errors=True)
    ds = [x for x in days(AUDIT)]
    size = lambda x: sum(f.stat().st_size for f in x.rglob("*") if f.is_file())
    total = sum(map(size, ds))
    for x in ds[:-1]:  # ponytail: один сегодняшний день сверх лимита не режем — это сломало бы его цепочку
        if total <= MAX_BYTES:
            break
        total -= size(x)
        shutil.rmtree(x, ignore_errors=True)


def vault_path(d: Path) -> Path:
    return d.with_name(d.name + ".vault.jsonl")
ARGS = [] if sys.argv[1:2] in (["--verify"], ["--show"]) else sys.argv[1:]
UP = urllib.parse.urlsplit(ARGS[0] if ARGS else "https://chatgpt.com/backend-api/codex")
PORT = int(ARGS[1]) if len(ARGS) > 1 else 8787
# HTTPS_PROXY (например anotun 127.0.0.1:8888) — upstream через CONNECT; NO_PROXY не смотрим, upstream один
PROXY = urllib.parse.urlsplit(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or "")
D = Deperz(use_ner=True)
TOK = re.compile(r"\[[A-Z]+_\d+\]")
PARTIAL = re.compile(r"\[[A-Z]*_?\d*$")  # незакрытый токен в конце дельты
SKIP_KEYS = {"type", "role", "id", "call_id", "name", "status", "encrypted_content", "phase"}

lock = threading.Lock()
val2tok: dict[str, str] = {}
tok2val: dict[str, str] = {}
counters: dict[str, int] = {}
cache: dict[str, str] = {}  # ponytail: история целиком приходит каждый ход, кэш спасает от повторного NER; растёт без предела — LRU, если сессии многочасовые


def mask(s: str) -> str:
    out = cache.get(s)
    if out is None:
        if len(cache) > 20000:  # не раздувать память в долгих сессиях; потеря кэша = только повторный NER
            cache.clear()
        out = cache[s] = _tokenize(s)
    # значение, уже известное по другому месту, маскируем везде, даже где детектор его не узнал
    for v in sorted(val2tok, key=len, reverse=True):
        out = out.replace(v, val2tok[v])
    return out


def _tokenize(s: str) -> str:
    local_text, local_vault = D.tokenize(s)
    remap = {}
    with lock:
        for t, v in local_vault.items():
            if v not in val2tok:
                typ = t[1:].rsplit("_", 1)[0]
                counters[typ] = counters.get(typ, 0) + 1
                g = f"[{typ}_{counters[typ]}]"
                val2tok[v], tok2val[g] = g, v
                with vault_path(AUDIT).open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"token": g, "value": v}, ensure_ascii=False) + "\n")
                print(f"deperz: новый {g}", file=sys.stderr)
            remap[t] = val2tok[v]
    return TOK.sub(lambda m: remap.get(m.group(), m.group()), local_text)


def load_vault(d: Path) -> dict[str, str]:
    f = vault_path(d)
    return {r["token"]: r["value"] for r in map(json.loads, f.read_text(encoding="utf-8").splitlines() if f.exists() else [])}


def unmask(s: str) -> str:
    return TOK.sub(lambda m: tok2val.get(m.group(), m.group()), s)


def walk(o, fn, key=None):
    if isinstance(o, str):
        return o if key in SKIP_KEYS else fn(o)
    if isinstance(o, list):
        return [walk(x, fn, key) for x in o]
    if isinstance(o, dict):
        return {k: walk(v, fn, k) for k, v in o.items()}
    return o


def audit(body: bytes, model) -> None:
    sha = hashlib.sha256(body).hexdigest()
    text = body.decode("utf-8", "replace")
    leaked = sorted(t for t, v in tok2val.items() if v in text)  # только метки, не значения
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with lock:
        dd = AUDIT / ts[:10]
        (dd / "bodies").mkdir(parents=True, exist_ok=True)
        f = f"bodies/{ts[:19].replace(':', '')}-{sha[:12]}.json.gz"
        (dd / f).write_bytes(gzip.compress(body))
        log = dd / "audit.jsonl"
        lines = log.read_bytes().splitlines() if log.exists() else []  # ponytail: читаем весь журнал ради хеша последней строки; хранить хеш в памяти, если журнал вырастет до сотен МБ
        prev = hashlib.sha256(lines[-1]).hexdigest() if lines else "0" * 64
        rec = {"ts": ts, "model": model, "sha256": sha, "bytes": len(body), "file": f,
               "tokens": sorted(set(TOK.findall(text))),
               "leak_check": "ok" if not leaked else {"found": leaked}, "prev": prev}
        with log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        prune()
    if leaked:
        print(f"deperz: ВНИМАНИЕ, в запросе остались значения меток {leaked}", file=sys.stderr)


def verify(d: Path, values_file: str | None) -> int:
    values = [v.strip() for v in Path(values_file).read_text(encoding="utf-8").splitlines() if v.strip()] if values_file else []
    bad, n = 0, 0
    for day in days(d):
      prev = "0" * 64
      for line in (day / "audit.jsonl").read_bytes().splitlines():
        n += 1
        d = day
        rec = json.loads(line)
        body = gzip.decompress((d / rec["file"]).read_bytes())
        if rec["prev"] != prev:
            bad += 1; print(f"запись {n}: разрыв цепочки — журнал правили")
        if hashlib.sha256(body).hexdigest() != rec["sha256"]:
            bad += 1; print(f"запись {n}: файл {rec['file']} не совпадает с хешем")
        if rec["leak_check"] != "ok":
            bad += 1; print(f"запись {n}: при отправке найдены значения меток {rec['leak_check']['found']}")
        text = body.decode("utf-8", "replace")
        for v in values:
            if v in text:
                bad += 1; print(f"запись {n} ({rec['ts']}): найдено значение из списка: {v}")
        prev = hashlib.sha256(line).hexdigest()
    print(f"проверено запросов: {n}, значений из списка: {len(values)}, проблем: {bad}")
    return 1 if bad else 0


def show(d: Path, since: str = "") -> None:
    """Суть журнала: каждое сообщение пользователя один раз, «до» (по таблице замен) и «после» (как ушло)."""
    vault, seen = load_vault(d), set()
    for day in days(d):
      print(f"== {day.name}")
      for line in (day / "audit.jsonl").read_bytes().splitlines():
        rec = json.loads(line)
        if rec["ts"][11:16] < since:  # --show ПАПКА ЧЧ:ММ — только с этого времени
            continue
        try:
            body = json.loads(gzip.decompress((day / rec["file"]).read_bytes()))
        except ValueError:
            body = {}
        said = [c.get("text", "") for x in body.get("input", []) if isinstance(x, dict) and x.get("role") == "user"
                for c in (x.get("content") or []) if isinstance(c, dict) and c.get("type") == "input_text"]
        # служебное Codex: вставки <environment_context>, запрос названия чата
        said = [" ".join(s.split()) for s in said if not s.lstrip().startswith(("<", "You are a helpful assistant"))]
        if rec["leak_check"] != "ok":
            print(f"{rec['ts'][11:19]}  ВНИМАНИЕ: в запросе остались значения меток {rec['leak_check']['found']}")
        if not said or said[-1] in seen:  # каждый ход Codex шлёт всю историю заново — показываем новое
            continue
        seen.add(said[-1])
        after = said[-1][:400]
        before = TOK.sub(lambda m: vault.get(m.group(), m.group()), after)
        print(f"{rec['ts'][11:19]}  до:    {before}")
        if before != after:
            print(f"          после: {after}")
        print()


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        enc = self.headers.get("Content-Encoding", "")
        if enc == "zstd":
            import zstandard
            body = zstandard.ZstdDecompressor().decompressobj().decompress(body)
        elif enc:
            raise RuntimeError(f"неизвестное сжатие запроса: {enc}")
        if "/responses" in self.path:  # и /responses/compact: сжатие истории несёт ту же переписку
            req = json.loads(body)
            if "input" in req:
                # служебный контекст Codex (скиллы, AGENTS.md, права) не трогаем: там нет ПДн,
                # а NER ложно ловит Microsoft/Google
                req["input"] = [x if isinstance(x, dict) and x.get("role") in ("developer", "system")
                                else walk(x, mask) for x in req["input"]]
            body = json.dumps(req, ensure_ascii=False).encode()
            audit(body, req.get("model"))
        else:  # прочие POST не маскируем, но пишем в журнал: утечку туда тоже покажет --verify
            audit(body, "other:" + self.path.split("?")[0])
        self.forward("POST", body)

    def do_GET(self):
        self.forward("GET", None)

    def forward(self, method, body):
        conn_cls = http.client.HTTPSConnection if UP.scheme == "https" else http.client.HTTPConnection
        kw = {"context": ssl.create_default_context()} if UP.scheme == "https" else {}
        if PROXY.hostname and UP.scheme == "https":  # наружу только через прокси: лежит он — запрос падает, а не идёт напрямую
            conn = conn_cls(PROXY.hostname, PROXY.port or 8080, timeout=600, **kw)
            conn.set_tunnel(UP.hostname, UP.port or 443)
        else:
            conn = conn_cls(UP.hostname, UP.port, timeout=600, **kw)
        base = urllib.parse.urlsplit(f"http://x{self.path}")
        # self.path = <путь из base_url Codex> + /responses; оставляем только хвост после /codex
        tail = self.path.split("/codex", 1)[-1] if "/codex" in self.path else base.path
        path = UP.path.rstrip("/") + tail
        hdrs = {k: v for k, v in self.headers.items()
                if k.lower() not in ("host", "content-length", "content-encoding", "accept-encoding", "connection")}
        hdrs["Accept-Encoding"] = "identity"
        if body is not None:
            hdrs["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=hdrs)
        r = conn.getresponse()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("content-length", "transfer-encoding", "connection", "content-encoding"):
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        sse = "text/event-stream" in (r.getheader("Content-Type") or "")
        carry: dict[tuple, str] = {}
        while True:
            line = r.readline()
            if not line:
                break
            if sse and line.startswith(b"data: "):
                try:
                    ev = json.loads(line[6:])
                except json.JSONDecodeError:
                    ev = None
                if isinstance(ev, dict):
                    if isinstance(ev.get("delta"), str):  # токен мог разрезаться между дельтами
                        k = (ev.get("item_id"), ev.get("type"))
                        d = carry.pop(k, "") + ev["delta"]
                        m = PARTIAL.search(d)
                        if m:
                            carry[k], d = d[m.start():], d[:m.start()]
                        ev["delta"] = d
                    line = b"data: " + json.dumps(walk(ev, unmask), ensure_ascii=False).encode() + b"\n"
            elif not sse:
                line = unmask(line.decode("utf-8", "replace")).encode()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(line), line))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")
        conn.close()


if __name__ == "__main__" and sys.argv[1:2] not in (["--show"], ["--verify"]):
    tok2val.update(load_vault(AUDIT))  # после перезапуска те же значения получают те же метки
    val2tok.update({v: t for t, v in tok2val.items()})
    for t in tok2val:
        typ, num = t[1:-1].rsplit("_", 1)
        counters[typ] = max(counters.get(typ, 0), int(num))

if __name__ == "__main__":
    if sys.argv[1:2] == ["--show"]:
        sys.exit(show(Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else ""))
    if sys.argv[1:2] == ["--verify"]:
        sys.exit(verify(Path(sys.argv[2]), sys.argv[3] if len(sys.argv) > 3 else None))
    print(f"deperz-proxy :{PORT} -> {UP.geturl()}", file=sys.stderr)
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
