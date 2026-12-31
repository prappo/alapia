"""Web page for the voice chat. The page only shows controls; audio and models stay in this process."""
import json, os, queue, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import httpx, psutil
import talk

PORT, OLLAMA, SETTINGS = 8765, "http://localhost:11434", "settings.json"
ASR = [("vosk", "Vosk streaming · lightest"),
       ("fastconformer", "FastConformer · second pass, +0.5–0.8 GB")]
TTS = [("piper:bn_IN-rasa_female-medium", "Rasa female · clearest light voice"),
       ("piper:bn_IN-rasa_male-medium", "Rasa male · light"),
       *[(f"zonos:{v}", f"ZONOS3 {v.title()} · most natural, +1.6 GB") for v in ("arjun", "chaitanya", "ananya", "sravya")],
       *[(f"piper:bn_BD-google-medium:{i}", f"Bangladesh voice {i + 1} · light") for i in range(16)]]
MODELS = {"gemma4:e4b": "default, 6.6 GB", "gemma4:e2b": "lighter, 4.6 GB", "gemma3:4b": "light, 3.3 GB"}


class App:
    def __init__(self):
        self.clients, self.bot, self.mic = [], None, None
        self.status, self.busy = "Loading models…", True
        self.progress, self.lock = {}, threading.Lock()
        self.last_seen, self.cable = time.time(), self.has_cable()
        self.http = httpx.Client(timeout=5)
        self.me = psutil.Process()
        try:
            saved = json.load(open(SETTINGS))
            self.settings = {k: saved[k] for k in talk.DEFAULTS if k in saved}
        except (OSError, ValueError):
            self.settings = {}
        threading.Thread(target=self.load, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()

    def send(self, kind, **d):
        if kind in ("user", "bot") and d.get("text") and self.bot and self.bot.call:
            os.makedirs("calls", exist_ok=True)      # so the messages it promises to pass on really are kept
            with open(self.call_file, "a") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {'Caller' if kind == 'user' else 'AI'}: {d['text']}\n")
        if kind == "cut":                    # numbers only, to diagnose unwanted stops
            with open("cuts.log", "a") as f:
                f.write(json.dumps(d) + "\n")
        msg = json.dumps({"kind": kind, **d}, ensure_ascii=False)
        for q in list(self.clients):
            q.put(msg)

    def load(self):
        try:
            self.bot = talk.Assistant(self.settings, OLLAMA, self.send)
            self.status = ""
        except httpx.ConnectError:
            self.status = "Can't reach Ollama. Open the Ollama app, then press Retry."
        except Exception as e:
            self.status = f"Could not load: {e}"
            self.settings = {}               # a bad saved choice must not lock the user out
        self.busy = False
        self.push()

    @staticmethod
    def has_cable():
        return all(os.path.exists(f"/Library/Audio/Plug-Ins/HAL/{d.replace(' ', '')}.driver")
                   for d in (talk.CALL_IN, talk.CALL_OUT))

    def models(self):
        try:
            have = [m["name"] for m in self.http.get(f"{OLLAMA}/api/tags").json()["models"]]
        except (httpx.HTTPError, KeyError, ValueError):
            have = []
        names = have + [m for m in MODELS if m not in have]
        return [{"id": m, "label": m + (f" · {MODELS[m]}" if m in MODELS else ""), "installed": m in have} for m in names]

    def state(self):
        return {"ready": bool(self.bot), "busy": self.busy, "status": self.status, "listening": bool(self.mic),
                "call": bool(self.bot and self.bot.call), "cable": self.cable,
                "settings": self.bot.s if self.bot else {**talk.DEFAULTS, **self.settings},
                "asr": ASR, "tts": TTS, "models": self.models(), "progress": self.progress}

    def push(self):
        self.send("state", **self.state())

    def act(self, d):
        """Handle one request from the page. Slow ones run in the background, one at a time."""
        do = d.get("do")
        if do == "download" and d.get("model") in MODELS:
            if d["model"] not in self.progress:
                threading.Thread(target=self.download, args=(d["model"],), daemon=True).start()
            return
        if do == "retry" and not self.bot and not self.busy:
            self.busy, self.status = True, "Loading models…"
            self.push()
            threading.Thread(target=self.load, daemon=True).start()
            return
        if not self.bot:
            return
        if do == "quick":                    # takes effect immediately, nothing to load
            for k, lo, hi in (("speed", 0.6, 1.6), ("pause", 0.3, 1.5)):
                if isinstance(d.get(k), (int, float)):
                    self.bot.s[k] = min(hi, max(lo, d[k]))
            if d.get("echo") in ("cancel", "headphones", "mute"):
                self.bot.s["echo"] = d["echo"]
            for k, most in (("call_greeting", 300), ("call_notes", 600)):
                if isinstance(d.get(k), str) and (d[k].strip() or k == "call_notes"):
                    self.bot.s[k] = d[k].strip()[:most]
            if isinstance(d.get("call_monitor"), bool):
                self.bot.s["call_monitor"] = d["call_monitor"]
            if d.get("call_via") in ("air", "cable"):
                self.bot.s["call_via"] = d["call_via"]
            self.save()
        elif do == "refresh":
            self.push()
        elif do == "hush":
            self.bot.interrupt()
        elif do == "forget":
            self.bot.interrupt()
            self.bot.history.clear()
        elif do in ("start", "call", "stop", "set"):
            threading.Thread(target=self.slow, args=(d,), daemon=True).start()

    def slow(self, d):
        with self.lock:
            self.busy = True
            try:
                if d["do"] == "stop":
                    self.stop_mic()
                elif d["do"] == "start" and not self.mic:
                    self.status = "Starting…"
                    self.push()
                    self.mic = talk.Mic(self.bot)
                elif d["do"] == "call":
                    self.cable = self.has_cable()
                    self.stop_mic()
                    self.status = "Joining the call…"
                    self.push()
                    self.call_file = time.strftime("calls/%Y-%m-%d %H.%M.%S.txt")
                    self.mic = talk.Mic(self.bot, call=self.bot.s["call_via"])
                elif d["do"] == "set":
                    key, value = d.get("key"), d.get("value")
                    allowed = {"asr": [a for a, _ in ASR], "tts": [t for t, _ in TTS],
                               "model": [m["id"] for m in self.models() if m["installed"]]}
                    if value in allowed.get(key, []):
                        self.status = "Switching…" + (" (first use downloads 1.4 GB)" if value.startswith("zonos") else "")
                        self.push()
                        getattr(self.bot, f"set_{key}")(value)
                        self.save()
                self.status = ""
            except Exception as e:
                self.status = f"That didn't work: {e}"
            self.busy = False
        self.push()

    def stop_mic(self):
        mic, self.mic = self.mic, None
        if mic:
            mic.close()

    def save(self):
        with open(SETTINGS, "w") as f:
            json.dump(self.bot.s, f, indent=1)

    def download(self, model):
        self.progress[model] = 0
        self.push()
        try:
            with httpx.stream("POST", f"{OLLAMA}/api/pull", json={"model": model}, timeout=None) as r:
                sizes, shown = {}, 0
                for line in r.iter_lines():
                    m = json.loads(line)
                    if "error" in m:
                        raise RuntimeError(m["error"])
                    if m.get("total"):
                        sizes[m["digest"]] = (m.get("completed", 0), m["total"])
                        self.progress[model] = int(100 * sum(a for a, _ in sizes.values()) / sum(b for _, b in sizes.values()))
                        if time.time() - shown > 1:
                            shown = time.time()
                            self.send("progress", progress=self.progress)
        except Exception as e:
            self.send("error", text=f"Download failed: {e}")
        self.progress.pop(model, None)
        self.push()

    def watch(self):
        """Report resource use while someone is looking; switch the mic off when the page is closed."""
        llm = []
        while True:
            time.sleep(3)
            if self.clients:
                self.last_seen = time.time()
                llm = [p for p in llm if p.is_running()] or \
                      [p for p in psutil.process_iter(["name"]) if p.info["name"] == "llama-server"]
                try:
                    self.send("usage", app_cpu=round(self.me.cpu_percent()), app_mb=self.me.memory_info().rss >> 20,
                              llm_cpu=round(sum(p.cpu_percent() for p in llm)),
                              llm_mb=sum(p.memory_info().rss for p in llm) >> 20)
                except psutil.Error:
                    llm = []
            # A cable call carries on without the page, but ends itself once the line has gone dead.
            mic = self.mic
            if mic and (time.time() - mic.last_sound > 30 if self.bot.call == "cable" else time.time() - self.last_seen > 10):
                with self.lock:
                    self.stop_mic()
                self.push()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def allowed(self):
        # This page controls a microphone, so refuse requests that other websites could trigger.
        hosts = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (not origin or origin.split("//")[-1] in hosts)

    def respond(self, code, body=b"", kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.respond(403)
        if self.path == "/":
            return self.respond(200, open("ui.html", "rb").read(), "text/html; charset=utf-8")
        if self.path != "/events":
            return self.respond(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        q = queue.Queue()
        q.put(json.dumps({"kind": "state", **app.state()}, ensure_ascii=False))
        app.clients.append(q)
        try:
            while True:
                try:
                    msg = f"data: {q.get(timeout=5)}\n\n"
                except queue.Empty:
                    msg = ": ping\n\n"
                self.wfile.write(msg.encode())
                self.wfile.flush()
        except OSError:
            pass
        finally:
            app.clients.remove(q)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not self.allowed() or self.headers.get("Content-Type") != "application/json" or n > 10000:
            self.close_connection = True
            return self.respond(403)
        try:
            app.act(json.loads(self.rfile.read(n)))
        except (ValueError, AttributeError, TypeError):
            return self.respond(400)
        self.respond(200, b"{}")


if __name__ == "__main__":
    url = f"http://localhost:{PORT}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print("Already running, opening the page.")
        webbrowser.open(url)
        raise SystemExit
    server.daemon_threads = True
    app = App()
    print(f"Voice chat is at {url}\nKeep this window open. Press Ctrl+C to quit.")
    if not os.environ.get("NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nClosing…")
        app.stop_mic()
        if app.bot:
            app.bot.unload()                 # give the AI model's memory back straight away
