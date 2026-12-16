#!/usr/bin/env python3
"""Local AI speed monitor (Python standard library only).

  aimon.py serve                      web page + JSON API (default http://127.0.0.1:8099); follows the logs named in
                                      config.json (a systemd journal unit on Linux, Ollama's log file on a Mac)
  aimon.py push NAME URL CMD...       on another machine: runs CMD (a log follower), forwards its timing lines
  aimon.py pushmlx NAME URL LOGFILE   on a Mac that reports to a monitor elsewhere: follows Ollama's log
  aimon.py scandays                   stdin = journalctl -o short-iso; tokens read and written per day
  aimon.py scanmlx LOGFILE            totals for a whole Mac Ollama log (tokens read and written, per day)

llama.cpp (and Ollama's llama.cpp runner) print timing lines for every request; Ollama's MLX runner on Apple
silicon does not, so for it the figures are worked out from the token counts and time stamps it does log.
The model server itself is only asked what it has loaded (Ollama's /api/ps), so the monitor costs it nothing.
Folder: $AIMON_HOME (default ~/aimon) holds config.json, state.json and, if other machines push, token.
"""
import json, os, re, subprocess, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOME = os.path.expanduser(os.environ.get("AIMON_HOME", "~/aimon"))
PORT = int(os.environ.get("AIMON_PORT", "8099"))
BIND = os.environ.get("AIMON_BIND", "127.0.0.1")     # set to 0.0.0.0 to let other machines on the network see the page
RE_READ = re.compile(r"prompt eval time =\s*([\d.]+) ms /\s*(\d+) tokens.*?([\d.]+) tokens per second")
RE_REUSED = re.compile(r"reused = (\d+) tokens")     # added by Mlx below; llama.cpp counts only what it processed
RE_WRITE = re.compile(r"(?<!prompt )eval time =\s*([\d.]+) ms /\s*(\d+) tokens.*?([\d.]+) tokens per second")
RE_LIVE_R = re.compile(r"prompt processing, n_tokens =\s*(\d+).*?/\s*([\d.]+) tokens per second")
RE_LIVE_W = re.compile(r"n_gen =\s*(\d+), tg =\s*([\d.]+) t/s")
RE_SLOT = re.compile(r"id\s+(\d+) \| task (-?\d+)")
KEEP = re.compile(r"print_timing|launch_slot_|release:")
LOCK = threading.Lock()
HOSTS = {}                       # name -> state


def host(name):
    h = HOSTS.get(name)
    if h is None:
        h = HOSTS[name] = {"name": name, "model": "", "since": time.time(), "in_tok": 0, "cached_tok": 0, "out_tok": 0, "in_ms": 0.0,
                           "out_ms": 0.0, "requests": 0, "last_write": 0.0, "last_read": 0.0, "live_write": 0.0,
                           "live_read": 0.0, "phase": "idle", "running": {}, "recent": [], "last_seen": 0.0,
                           "write_max": 20, "read_max": 300, "days": {}, "peaks": {}, "mem": None}
    return h


def day(ts): return time.strftime("%Y-%m-%d", time.localtime(ts))


def peak(h, ts, k, n, ms, tps):
    """Keep each day's highest speed (k = 0 writing, 1 reading) for the gauge; very short replies say nothing."""
    if n >= (20, 100)[k] and ms >= 200:
        p = h["peaks"].setdefault(day(ts), [0, 0]); p[k] = max(p[k], tps)


def scale(h, k, now):
    """Top of the gauge: the figure in config.json, or the next round number above the past week's highest speed."""
    floor = h[("write_max", "read_max")[k]]
    top = max((p[k] for d, p in h["peaks"].items() if d >= day(now - 6 * 86400)), default=0)
    if top <= floor: return floor
    unit = 10 ** (len(str(int(top))) - 1)
    return next((int(unit * m) for m in (1, 1.5, 2, 3, 4, 5, 6, 8) if unit * m >= top), unit * 10)


def ollama_mem(base):
    """What Ollama says is loaded (its /api/ps; asking does not touch the model) and, with an NVIDIA card, its state."""
    out = None
    try:
        ms = json.load(urllib.request.urlopen(base + "/api/ps", timeout=5)).get("models") or []
        if ms:
            m = max(ms, key=lambda x: x.get("size", 0))
            out = {"size": m.get("size", 0), "vram": m.get("size_vram", 0), "ctx": m.get("context_length", 0)}
    except Exception: pass
    try:
        g = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10).stdout.strip().splitlines()
        if g:
            t, u, tot = (int(float(x)) for x in g[0].split(","))
            out = {**(out or {}), "gpu_temp": t, "gpu_used": u * 2**20, "gpu_total": tot * 2**20}
    except (OSError, ValueError, subprocess.SubprocessError): pass
    return out


def llama_mem():
    """A llama.cpp server on this Linux box (AMD graphics): graphics memory its process holds, from /proc. The split is
    given only when every layer was sent to graphics (-ngl 99 or more); otherwise just the temperature."""
    import glob
    out = {}
    for d in glob.glob("/proc/[0-9]*"):
        try:
            a = open(d + "/cmdline", "rb").read().decode(errors="replace").split("\0")
            if not a[0].endswith("llama-server"): continue
            seen = {}
            for f in glob.glob(d + "/fdinfo/*"):
                t = open(f).read()
                if (c := re.search(r"drm-client-id:\s*(\d+)", t)):
                    seen[c[1]] = sum(int(x) * 1024 for x in re.findall(r"drm-memory-(?:vram|gtt):\s*(\d+) KiB", t))
            used = sum(seen.values())
            opt = {k: v for k, v in zip(a, a[1:]) if k.startswith("-")}
            if used and opt.get("-ngl", "").isdigit() and int(opt["-ngl"]) >= 99: out.update(size=used, vram=used)
            if opt.get("-c", "").isdigit(): out["ctx"] = int(opt["-c"]) // max(1, int(opt.get("-np", "1")))
            break
        except (OSError, ValueError): continue
    for f in glob.glob("/sys/class/drm/card[0-9]/device/hwmon/hwmon*/temp1_input"):
        try: out["gpu_temp"] = int(open(f).read()) // 1000; break
        except (OSError, ValueError): pass
    return out or None


def set_mem(name, mem):
    """Numbers only: this may have come over the network."""
    keys = ("size", "vram", "ctx", "gpu_temp", "gpu_used", "gpu_total")
    clean = {k: int(mem[k]) for k in keys if isinstance(mem.get(k), (int, float))} if isinstance(mem, dict) else None
    with LOCK: host(name)["mem"] = clean or None


def watch_mem(name, base):
    while True:
        set_mem(name, ollama_mem(base)); time.sleep(15)


def periods(days, now):
    """Tokens [read, written, re-used] for today, this week (from Monday) and this calendar month, from the per-day counts."""
    t = time.localtime(now); today = day(now); month = today[:7]
    monday = day(now - t.tm_wday * 86400)
    out = {"day": [0, 0, 0], "week": [0, 0, 0], "month": [0, 0, 0]}
    for d, v in days.items():
        for key, hit in (("day", d == today), ("week", monday <= d <= today), ("month", d[:7] == month)):
            if hit:
                for k, n in enumerate(v): out[key][k] += n
    return out


def feed(name, line, ts=None):
    ts = ts or time.time()
    with LOCK:
        h = host(name)
        h["last_seen"] = max(h["last_seen"], ts)
        h["since"] = min(h["since"], ts)
        s = RE_SLOT.search(line)
        sid = s.group(1) if s else "0"
        if "launch_slot_" in line and "processing task" in line:
            h["running"][sid] = ts; h["phase"] = "reading prompt"
        elif "release:" in line:
            h["running"].pop(sid, None)
            if not h["running"]:
                h["phase"] = "idle"; h["live_write"] = h["live_read"] = 0.0
        elif (m := RE_READ.search(line)):
            ms, n, tps = float(m.group(1)), int(m.group(2)), float(m.group(3))
            h["in_tok"] += n; h["in_ms"] += ms; h["last_read"] = tps; peak(h, ts, 1, n, ms, tps)
            c = int(r.group(1)) if (r := RE_REUSED.search(line)) else 0
            h["cached_tok"] += c
            d = h.setdefault("days", {}).setdefault(day(ts), [0, 0, 0]); d += [0] * (3 - len(d))
            d[0] += n; d[2] += c
        elif (m := RE_WRITE.search(line)):
            ms, n, tps = float(m.group(1)), int(m.group(2)), float(m.group(3))
            h["out_tok"] += n; h["out_ms"] += ms; h["last_write"] = tps; h["requests"] += 1; peak(h, ts, 0, n, ms, tps)
            h.setdefault("days", {}).setdefault(day(ts), [0, 0, 0])[1] += n
            h["recent"].append([ts, n, round(tps, 1)]); h["recent"] = h["recent"][-400:]
        elif (m := RE_LIVE_R.search(line)):
            h["live_read"] = float(m.group(2)); h["phase"] = "reading prompt"; h["running"].setdefault(sid, ts)
        elif (m := RE_LIVE_W.search(line)):
            h["live_write"] = float(m.group(2)); h["phase"] = "writing"; h["running"].setdefault(sid, ts)


def snapshot():
    now = time.time()
    out = []
    with LOCK:
        for h in HOSTS.values():
            stale = [k for k, t in h["running"].items() if now - t > 3600]
            for k in stale: h["running"].pop(k)
            rec = [r for r in h["recent"] if now - r[0] <= 300]
            out.append({**{k: h[k] for k in ("name", "model", "since", "in_tok", "cached_tok", "out_tok", "requests", "last_write",
                                             "last_read", "live_write", "live_read", "mem")},
                        "hot": h.get("hot", 80), "write_max": scale(h, 0, now), "read_max": scale(h, 1, now),
                        "phase": h["phase"] if h["running"] else "idle", "running": len(h["running"]),
                        "avg_write": round(h["out_tok"] / h["out_ms"] * 1000, 1) if h["out_ms"] else 0,
                        "avg_read": round(h["in_tok"] / h["in_ms"] * 1000, 1) if h["in_ms"] else 0,
                        "recent": rec[-12:], "recent_n": len(rec), "recent_out": sum(r[1] for r in rec),
                        "periods": periods(h.get("days", {}), now),
                        "seen_ago": round(now - h["last_seen"]) if h["last_seen"] else None})
    return {"now": now, "hosts": out, "prices": PRICES}


def save():
    with LOCK:
        d = {n: {k: v for k, v in h.items() if k not in ("running",)} for n, h in HOSTS.items()}
    tmp = HOME + "/state.json.tmp"
    json.dump(d, open(tmp, "w")); os.replace(tmp, HOME + "/state.json")


def load():
    try:
        for n, d in json.load(open(HOME + "/state.json")).items():
            h = host(n); h.update(d); h["running"] = {}; h["phase"] = "idle"
    except (FileNotFoundError, ValueError):
        pass


def tail_journal(name, unit):
    """Follow the unit's journal; on the first start read back 7 days so the totals have a history."""
    while True:
        with LOCK:
            last = host(name)["last_seen"]
        since = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last + 1)) if last else "-7 days"
        p = subprocess.Popen(["journalctl", "-u", unit, "-o", "short-unix", "--since", since, "-f", "--no-pager"],
                             stdout=subprocess.PIPE, text=True, errors="replace")
        for line in p.stdout:
            if KEEP.search(line):
                try: ts = float(line.split(" ", 1)[0])
                except ValueError: ts = None
                feed(name, line, ts)
        time.sleep(5)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/api/state"): self.send(200, json.dumps(snapshot()))
        elif self.path in ("/", "/index.html"): self.send(200, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb").read(), "text/html; charset=utf-8")
        elif self.path == "/healthz": self.send(200, "ok", "text/plain")
        else: self.send(404, "{}")

    def do_POST(self):
        if self.path != "/api/push" or not TOKEN or self.headers.get("X-Aimon-Token", "") != TOKEN:
            return self.send(403, "{}")
        d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0")) or 0) or b"{}")
        name = str(d.get("name", ""))[:40]
        if name in ALLOWED_PUSH:
            with LOCK: host(name)["last_seen"] = time.time()
            if "mem" in d: set_mem(name, d["mem"])
            for line in d.get("lines", [])[:2000]:
                feed(name, str(line)[:600])
        self.send(200, "{}")


def serve():
    global TOKEN, PRICES, ALLOWED_PUSH
    os.makedirs(HOME, exist_ok=True)
    cfg = json.load(open(HOME + "/config.json"))
    TOKEN = open(HOME + "/token").read().strip() if os.path.exists(HOME + "/token") else None; PRICES = cfg["prices"]; ALLOWED_PUSH = set(cfg.get("push_hosts", []))
    load()
    for name, c in cfg["hosts"].items():
        with LOCK: host(name).update({k: c[k] for k in ("model", "write_max", "read_max", "hot") if k in c})
        if c.get("journal_unit"):
            threading.Thread(target=tail_journal, args=(name, c["journal_unit"]), daemon=True).start()
        if c.get("mlx_log"):
            threading.Thread(target=tail_mlx, args=(name, os.path.expanduser(c["mlx_log"])), daemon=True).start()
        if c.get("ollama"):
            threading.Thread(target=watch_mem, args=(name, c["ollama"]), daemon=True).start()
    def saver():
        while True:
            time.sleep(30); save()
    threading.Thread(target=saver, daemon=True).start()
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()


def push(name, url, cmd):
    token = open(HOME + "/token").read().strip()
    buf, lock = [], threading.Lock()
    def sender():
        n, mem = 0, None
        while True:
            time.sleep(2)
            if n % 8 == 0: mem = llama_mem()
            n += 1
            with lock: lines = buf[:]; buf.clear()
            try:
                req = urllib.request.Request(url, json.dumps({"name": name, "lines": lines, "mem": mem}).encode(),
                                             {"Content-Type": "application/json", "X-Aimon-Token": token})
                urllib.request.urlopen(req, timeout=10).read()
            except Exception:
                with lock: buf[:0] = lines[-500:]
                time.sleep(10)
    threading.Thread(target=sender, daemon=True).start()
    while True:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        for line in p.stdout:
            if KEEP.search(line):
                with lock: buf.append(line.rstrip()[:600])
        time.sleep(10)


RE_MT = re.compile(r"^time=(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)")
RE_HIT = re.compile(r'msg="cache (?:hit|miss)".*?total=(\d+).*?left=(\d+)')
RE_SPEC = re.compile(r'msg="speculative decode stats" iterations=(\d+) drafted=\d+ accepted=(\d+)')


class Mlx:
    """Ollama's MLX runner (Apple silicon) logs, per request: 'cache hit total=<prompt tokens> left=<to read>',
    'Prompt processing progress', then 'speculative decode stats iterations=I accepted=A'. Tokens written =
    I + A - 1 (checked against eval_count, Ollama 0.40.21, Dec 2026). Reading time = cache line to last progress line;
    'left' is what was really read; total - left was re-used from an earlier prompt and is counted apart.
    writing time = from there to the stats line. Returns llama.cpp-style timing lines for feed()."""
    def __init__(self): self.t0 = None
    def line(self, ln):
        if "print_timing" in ln or "launch_slot_" in ln or "release:" in ln: return [ln], None   # GGUF models: as is
        m = RE_MT.match(ln)
        if not m: return [], None
        from datetime import datetime
        ts = datetime.fromisoformat(m.group(1)).timestamp()
        if (h := RE_HIT.search(ln)):
            self.t0, self.t1, self.total, self.left = ts, ts, int(h.group(1)), int(h.group(2))
            return ["launch_slot_: id  0 | task 1 | processing task"], None
        if self.t0 is None: return [], None
        if "Prompt processing progress" in ln: self.t1 = ts; return [], None
        if (sp := RE_SPEC.search(ln)):
            n_out = max(1, int(sp.group(1)) + int(sp.group(2)) - 1)
            rms, wms = max(1.0, (self.t1 - self.t0) * 1000), max(1.0, (ts - self.t1) * 1000)
            out = ["print_timing: prompt eval time = %.2f ms / %d tokens ( x, %.2f tokens per second) reused = %d tokens" % (rms, self.left, self.left / rms * 1000, self.total - self.left),
                   "print_timing:        eval time = %.2f ms / %d tokens ( x, %.2f tokens per second)" % (wms, n_out, n_out / wms * 1000),
                   "release: id  0 | task 1 | stop processing"]
            rec = (ts, self.left, n_out, rms, wms, self.total - self.left); self.t0 = None
            return out, rec
        return [], None


def tail_mlx(name, logfile):
    """Follow a Mac's Ollama log from its first line; requests older than what the state already holds are skipped,
    so the first start counts the whole log (history, by day) and later starts pick up where the last one stopped."""
    from datetime import datetime
    with LOCK:
        last = host(name)["last_seen"]
    mlx = Mlx()
    while True:
        p = subprocess.Popen(["tail", "-n", "+1", "-F", logfile], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        for line in p.stdout:
            m = RE_MT.match(line)
            ts = datetime.fromisoformat(m.group(1)).timestamp() if m else None
            out, _ = mlx.line(line)
            if ts is not None and ts <= last: continue
            for x in out: feed(name, x, ts)
            if ts: last = max(last, ts)
        time.sleep(10)


def pushmlx(name, url, logfile):
    token = open(HOME + "/token").read().strip()
    buf, lock, mlx = [], threading.Lock(), Mlx()
    def sender():
        n, mem = 0, None
        while True:
            time.sleep(2)
            if n % 8 == 0: mem = ollama_mem(os.environ.get("AIMON_OLLAMA", "http://127.0.0.1:11434"))
            n += 1
            with lock: lines = buf[:]; buf.clear()
            try:
                req = urllib.request.Request(url, json.dumps({"name": name, "lines": lines, "mem": mem}).encode(),
                                             {"Content-Type": "application/json", "X-Aimon-Token": token})
                urllib.request.urlopen(req, timeout=10).read()
            except Exception:
                with lock: buf[:0] = lines[-1500:]
                time.sleep(10)
    threading.Thread(target=sender, daemon=True).start()
    # Local mirror for the desktop panel: http://127.0.0.1:8098/api/state hands on the monitor's state, so the
    # panel only ever talks to this Mac.
    base = url.rsplit("/api/", 1)[0]
    class M(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            try: b = urllib.request.urlopen(base + "/api/state", timeout=5).read(); code = 200
            except Exception: b = b"{}"; code = 502
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
    def mirror():
        try: ThreadingHTTPServer(("127.0.0.1", 8098), M).serve_forever()
        except OSError: pass
    threading.Thread(target=mirror, daemon=True).start()
    while True:
        p = subprocess.Popen(["tail", "-n", "0", "-F", logfile], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        for line in p.stdout:
            out, _ = mlx.line(line)
            if out:
                with lock: buf.extend(x.rstrip()[:600] for x in out)
        time.sleep(10)


def scanmlx(logfile):
    mlx, days, tot = Mlx(), {}, [0, 0, 0, 0.0, 0.0, 0]
    first = None
    for line in open(logfile, errors="replace"):
        if "print_timing" in line:
            if (m := RE_READ.search(line)): tot[0] += int(m.group(2)); tot[3] += float(m.group(1)); days.setdefault("gguf", [0, 0, 0])[0] += int(m.group(2))
            elif (m := RE_WRITE.search(line)): tot[1] += int(m.group(2)); tot[2] += 1; tot[4] += float(m.group(1)); d = days.setdefault("gguf", [0, 0, 0]); d[1] += int(m.group(2)); d[2] += 1
            continue
        _, rec = mlx.line(line)
        if rec:
            ts, i, o, rms, wms, c = rec; first = first or ts
            tot[0] += i; tot[1] += o; tot[2] += 1; tot[3] += rms; tot[4] += wms; tot[5] += c
            d = days.setdefault(time.strftime("%Y-%m-%d", time.localtime(ts)), [0, 0, 0, 0]); d[0] += i; d[1] += o; d[2] += 1; d[3] += c
    print(json.dumps({"in_tok": tot[0], "out_tok": tot[1], "cached_tok": tot[5], "requests": tot[2], "in_ms": tot[3], "out_ms": tot[4], "first_mlx": first, "days": days}))


def scandays():
    """stdin: `journalctl -o short-iso` lines of a llama.cpp / Ollama server. Prints tokens read and written per day."""
    days = {}
    for ln in sys.stdin:
        d = ln[:10]
        if (m := RE_READ.search(ln)): days.setdefault(d, [0, 0])[0] += int(m.group(2))
        elif (m := RE_WRITE.search(ln)): days.setdefault(d, [0, 0])[1] += int(m.group(2))
    print(json.dumps(days))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "push": push(sys.argv[2], sys.argv[3], sys.argv[4:])
    elif len(sys.argv) > 1 and sys.argv[1] == "pushmlx": pushmlx(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) > 1 and sys.argv[1] == "scanmlx": scanmlx(sys.argv[2])
    elif len(sys.argv) > 1 and sys.argv[1] == "scandays": scandays()
    else: serve()
