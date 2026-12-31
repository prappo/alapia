"""The app's engine process. The Mac app starts it and they talk in lines of JSON over stdin and stdout:
no network port, and when the app goes away this ends too."""
import base64, importlib, json, os, shutil, subprocess, sys, threading, time
# Audio libraries print to stdout, which would garble the conversation with the app: keep a private copy.
OUT = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)
import psutil
import brain, store
from brain import MODELS
from knowledge import Knowledge
from languages import LANGS, NEEDS, SCRIPT, VOICE, ZONOS

EXTRAS = f"{store.HOME}/extras"                   # optional Python packages, one folder each
sys.path += [f"{EXTRAS}/zonos", *(f"{EXTRAS}/{lang}" for lang in NEEDS)]
SETTINGS = f"{store.HOME}/settings.json"
ZONOS_REPO, ADDON = "mlx-community/ZONOS3-Mini", "mlx-audio==0.6.13"
MULTI = {"en", "es", "fr", "de", "ru", "zh"}      # have a small recogniser, and Nemotron can hear them too
NOTE = {"light": "Light and fast", "nemotron": "More accurate, uses more memory", "omnilingual": "Covers many languages, less accurate"}


def default_voice(lang):
    return "piper:" + (VOICE.get(lang) or next(k for k, v in store.CATALOG["voices"].items() if v["lang"] == lang))


class Call:
    """One phone call: its own conversation, sound and transcript."""
    def __init__(self, name):
        self.name, self.bot, self.mic, self.over = name, None, None, False
        self.file = f"{store.HOME}/calls/{time.strftime('%Y-%m-%d %H.%M.%S')}{' ' + name if name else ''}.txt"


class App:
    def __init__(self):
        self.bot = self.mic = self.play = None    # the owner's own conversation
        self.know = Knowledge()
        self.calls = {}                           # id -> Call; each runs beside it
        self.status, self.busy, self.error = "", False, ""
        self.jobs, self.cancels = {}, {}          # downloads: id -> {title, done, total}
        self.lock, self.out = threading.Lock(), threading.Lock()
        self.usage, self.alive = False, 0.0
        self.brain = brain.Brain()
        ram = psutil.virtual_memory().total / 2**30
        self.s = {"language": "en", "model": "gemma4:e4b" if ram >= 15 else "gemma4:e2b", "asr": {}, "voices": {},
                  "speed": 1.0, "pause": 0.5, "echo": "cancel", "call_aloud": False, "calls": "off",
                  "call_notes": "", "call_greetings": {}, "ready": False}
        self.recommended = self.s["model"]
        try:
            saved = json.load(open(SETTINGS))
            self.s.update({k: saved[k] for k in self.s if type(saved.get(k)) is type(self.s[k])})
        except (OSError, ValueError):
            pass
        if self.s["model"] not in MODELS:
            self.s["model"] = self.recommended
        if self.s["language"] not in LANGS:
            self.s["language"] = "en"

    # ---- talking to the app
    def send(self, kind, **d):
        call = self.calls.get(d.get("line"))
        if call and kind in ("user", "bot") and d.get("text"):
            os.makedirs(f"{store.HOME}/calls", exist_ok=True)    # so messages it promises to pass on are kept
            with open(call.file, "a") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {'Caller' if kind == 'user' else 'AI'}: {' '.join(d['text'].split())}\n")
        if kind == "cut":                         # numbers only, to diagnose unwanted stops
            with open(f"{store.HOME}/cuts.log", "a") as f:
                f.write(json.dumps(d) + "\n")
            return
        line = json.dumps({"kind": kind, **d}, ensure_ascii=False)
        with self.out:
            try:
                OUT.write(line + "\n")
            except OSError:
                pass

    def catalogue(self):
        """Things that never change while running, sent once."""
        self.send("catalogue", languages=[
            {"id": c, "name": r[0], "native": r[1], "bytes": store.size("asr", r[2]) + store.size("voices", default_voice(c)[6:]),
             "basic": r[2] == "omnilingual", "greeting": r[8]} for c, r in sorted(LANGS.items(), key=lambda x: (x[0] != "en", x[1][0]))], home=store.HOME)

    def teach(self):
        """Give every conversation what its listener may know, and nothing else."""
        for b, facts in [(self.bot, self.know.me), *((c.bot, self.know.callers) for c in list(self.calls.values()))]:
            if b:
                b.facts = facts

    def show_knowledge(self):
        self.send("knowledge", knowledge=self.know.items)

    def asr_choices(self, lang):
        first = LANGS[lang][2]
        return [first] + (["nemotron"] if lang in MULTI else []) + (["omnilingual"] if lang == "bn" else [])

    def asr(self, lang):
        k = self.s["asr"].get(lang)
        return k if k in self.asr_choices(lang) else LANGS[lang][2]

    def voices(self, lang):
        out = []
        for k, v in store.CATALOG["voices"].items():
            if v["lang"] == lang:
                n = min(v["speakers"], 16 if lang == "bn" else 4)
                for i in range(n):
                    out.append({"id": f"piper:{k}" + (f":{i}" if n > 1 else ""),
                                "name": v["name"].title() + (f" {i + 1}" if n > 1 else ""), "detail": v["country"],
                                "bytes": store.size("voices", k), "installed": store.installed("voices", k), "expressive": False})
        for z in ZONOS.get(lang, "").split():
            out.append({"id": f"zonos:{z}", "name": z.title(), "detail": "Expressive", "bytes": self.addon_bytes(),
                        "installed": self.has_addon(), "expressive": True})
        if lang in ZONOS and store.my_voice(lang):
            out.insert(0, {"id": "zonos:me", "name": "My Voice", "detail": "", "bytes": self.addon_bytes(), "installed": self.has_addon(), "expressive": True})
        return out

    def voice(self, lang):
        v = self.s["voices"].get(lang)
        return v if v in [x["id"] for x in self.voices(lang)] else default_voice(lang)

    @staticmethod
    def has_addon():
        hub = os.path.expanduser(f"~/.cache/huggingface/hub/models--{ZONOS_REPO.replace('/', '--')}/snapshots")
        return os.path.isdir(f"{EXTRAS}/zonos") and os.path.isdir(hub)

    def addon_bytes(self):
        """What is still to be downloaded for expressive voices."""
        hub = os.path.expanduser(f"~/.cache/huggingface/hub/models--{ZONOS_REPO.replace('/', '--')}")
        return (0 if os.path.isdir(f"{EXTRAS}/zonos") else 500_000_000) + (0 if os.path.isdir(f"{hub}/snapshots") else 1_400_000_000)

    @staticmethod
    def has_cable():
        have = lambda *names: all(os.path.exists(f"/Library/Audio/Plug-Ins/HAL/{d}.driver") for d in names)
        return have("AlapiaAudio") or have("BlackHole2ch", "BlackHole16ch")

    def state(self):
        lang = self.s["language"]
        greeting = self.s["call_greetings"].get(lang) or LANGS[lang][8]
        models = [{"id": k, "name": a, "detail": b, "bytes": store.size("llm", brain.folder(k)), "installed": brain.installed(k)} for k, (a, b) in MODELS.items()]
        asr = [{"id": k, "name": store.CATALOG["asr"][k]["label"], "detail": NOTE.get(k, NOTE["light"]), "bytes": store.size("asr", k),
                "installed": store.installed("asr", k)} for k in self.asr_choices(lang)]
        have = [c for c in LANGS if self.has_language(c)]
        return {"loaded": bool(self.bot and self.bot.lang), "busy": self.busy, "status": self.status, "error": self.error,
                "listening": bool(self.mic), "calls": list(self.calls), "cable": self.has_cable(),
                "recommended": self.recommended, "jobs": self.jobs, "have_languages": have,
                "settings": {k: v for k, v in self.s.items() if k not in ("asr", "voices", "call_greetings")}
                | {"asr": self.asr(lang), "voice": self.voice(lang), "call_greeting": greeting},
                "models": models, "asr_choices": asr, "voices": self.voices(lang),
                "my_voice": bool(store.my_voice(lang)), "script": list(SCRIPT.get(lang.split("-")[0], ())), "addon_bytes": self.addon_bytes(),
                "storage": store.used()}

    def push(self):
        self.send("state", **self.state())

    def save(self):
        os.makedirs(store.HOME, exist_ok=True)
        with open(SETTINGS + ".new", "w") as f:
            json.dump(self.s, f, ensure_ascii=False, indent=1)
        os.replace(SETTINGS + ".new", SETTINGS)

    # ---- slow work, one at a time
    def slow(self, status, job, busy=True):
        def run():
            with self.lock:
                self.busy, self.status, self.error = busy, status if busy else "", ""
                self.push()
                try:
                    job()
                except store.Cancelled:
                    pass
                except Exception as e:
                    print(repr(e), file=sys.stderr)
                    self.error = "A speech file is damaged. Delete it in Settings, Storage, then download it again." \
                        if "Load model" in str(e) else str(e) or type(e).__name__
                self.busy, self.status = False, ""
                self.push()
        threading.Thread(target=run, daemon=True).start()

    def boot(self):
        brain.adopt()
        lang = self.s["language"]
        if self.s["ready"] and not brain.installed(self.s["model"]):
            self.s["ready"] = False               # back to the welcome screens, which fetch whatever is missing
        if self.s["ready"] and store.installed("asr", self.asr(lang)):
            self.load()

    def load(self):
        """Load whatever the settings say. The AI model warms up alongside the speech models."""
        import voice
        lang, spec = self.s["language"], self.voice(self.s["language"])
        if not self.voice_installed(spec):
            spec = self.s["voices"][lang] = default_voice(lang)
        if not self.voice_installed(spec):
            raise RuntimeError("This language isn't downloaded yet.")
        self.bot = self.bot or voice.Assistant(self.for_bot(), self.brain, self.send)
        self.teach()
        problem = []

        def warm():
            try:
                self.brain.start(self.s["model"])
                self.bot.warm(voice.Language(lang))
            except Exception as e:
                problem.append(f"The AI model didn't load: {e}")
        t = threading.Thread(target=warm)
        t.start()
        self.bot.use(lang, self.asr(lang), spec)
        t.join()
        self.error = problem[0] if problem else ""

    def voice_installed(self, spec):
        return self.has_addon() if spec.startswith("zonos") else store.installed("voices", spec.split(":")[1])

    def for_bot(self):
        return {k: self.s[k] for k in ("model", "speed", "pause", "echo", "call_notes", "call_aloud")} \
            | {"call_greeting": self.s["call_greetings"].get(self.s["language"], "")}

    def stop_mic(self):
        mic, self.mic = self.mic, None
        if mic:
            mic.close()

    # ---- downloads
    def fetch(self, title, items):
        """Download speech files, showing progress. Runs inside whichever thread asked."""
        items = [i for i in items if not store.installed(*i)]
        if items:
            self.progress("speech", title, lambda show, stop: store.download(items, show, stop))

    def pull(self, model):
        if not brain.installed(model):
            self.progress("model", f"AI model · {MODELS[model][0]}", lambda show, stop: store.download([("llm", brain.folder(model))], show, stop))

    def progress(self, key, title, job):
        stop, shown = threading.Event(), [0.0]
        self.cancels[key], self.jobs[key] = stop, {"title": title, "done": 0, "total": 1}

        def show(done, total):
            self.jobs[key].update(done=done, total=max(total, 1))
            if time.time() - shown[0] > 0.2:
                shown[0] = time.time()
                self.send("progress", jobs=self.jobs)
        self.push()
        try:
            job(show, stop)
        finally:
            self.jobs.pop(key, None)
            self.cancels.pop(key, None)
            self.push()

    def setup(self, lang, model):
        """The welcome screens: get everything for one language, speech files and AI model side by side."""
        self.s["language"], self.s["model"] = lang, model
        if self.bot:
            self.bot.s["model"] = model
        self.save()
        failed = []

        def model_job():
            try:
                self.pull(model)
            except store.Cancelled:
                failed.append("")
            except Exception as e:
                failed.append(f"The AI model didn't download: {e}")
                if "speech" in self.cancels:
                    self.cancels["speech"].set()
        t = threading.Thread(target=model_job)
        t.start()
        try:
            self.fetch_language(lang)
        except BaseException:
            if "model" in self.cancels:
                self.cancels["model"].set()
            t.join()
            if any(failed):
                raise RuntimeError(failed[0])
            raise
        t.join()
        if failed:
            raise RuntimeError(failed[0]) if failed[0] else store.Cancelled
        self.status = "Getting ready…"
        self.push()
        self.load()
        if self.error:
            raise RuntimeError(self.error)
        self.s["ready"] = True
        self.save()

    def change(self, key, value):
        """Settings that need something loaded, and maybe downloaded first. Kept only if it worked."""
        lang = value if key == "language" else self.s["language"]
        was = json.loads(json.dumps(self.s))
        listening = bool(self.mic)
        if self.calls and key != "voice":
            raise RuntimeError("Wait until your calls have ended, then change this.")
        try:
            if key == "language":
                self.s["language"] = value
                self.fetch_language(lang)
            elif key == "asr":
                self.s["asr"][lang] = value
                self.fetch(store.CATALOG["asr"][value]["label"], [("asr", value)])
            elif key == "voice":
                if value.startswith("piper"):
                    self.fetch("Voice", [("voices", value.split(":")[1])])
                elif not self.has_addon():
                    self.install_addon()
                self.s["voices"][lang] = value
            elif key == "model":
                self.pull(value)
            self.status = "Switching…"
            self.push()
            if key == "model":
                self.bot.set_model(value)
                self.s["model"] = value
            elif key == "voice":
                self.bot.set_voice(value)
            else:
                self.stop_mic()                   # the recogniser is being replaced
                self.bot.use(lang, self.asr(lang), self.voice(lang) if self.voice_installed(self.voice(lang)) else default_voice(lang))
                self.bot.s.update(self.for_bot())
                if listening:
                    self.start_mic(self.mic_name)
            self.save()
        except BaseException:
            self.s = was
            if not (self.bot.listen and self.bot.tts):    # it failed halfway: go back to what worked
                self.bot.use(was["language"], self.asr(was["language"]), self.voice(was["language"]))
            raise

    def has_language(self, lang):
        return store.installed("asr", self.asr(lang)) and store.installed("voices", default_voice(lang)[6:]) \
            and (lang not in NEEDS or os.path.isdir(f"{EXTRAS}/{lang}"))

    def fetch_language(self, lang):
        title = f"{LANGS[lang][0]} · listening and voice"
        self.fetch(title, [("asr", self.asr(lang)), ("voices", default_voice(lang)[6:])])
        if lang in NEEDS and not os.path.isdir(f"{EXTRAS}/{lang}"):
            self.progress("speech", f"{LANGS[lang][0]} · pronunciation", lambda show, stop: self.pip(lang, NEEDS[lang], 360_000_000, show, stop))

    @staticmethod
    def wait(command, show, stop):
        """Run a helper to the end, or end it if the user cancels."""
        p = subprocess.Popen([sys.executable, *command], stdin=subprocess.DEVNULL, stdout=2,
                             env={k: v for k, v in os.environ.items() if k != "HF_HUB_OFFLINE"})
        while p.poll() is None:
            if stop.wait(0.5):
                p.terminate()
                raise store.Cancelled
            show()
        if p.returncode:
            raise RuntimeError("The download didn't finish. Check your internet connection and try again.")

    def pip(self, name, packages, total, show, stop):
        new, dest = f"{EXTRAS}/{name}.new", f"{EXTRAS}/{name}"
        shutil.rmtree(new, ignore_errors=True)
        self.wait(["-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary", ":all:", "--target", new, *packages],
                  lambda: show(min(total - 1, folder_size(new)), total), stop)
        shutil.rmtree(dest, ignore_errors=True)
        os.rename(new, dest)
        importlib.invalidate_caches()

    def install_addon(self):
        """Expressive voices need Apple's MLX library and a 1.4 GB model; most people never want them."""
        def job(show, stop):
            total, package, hub = self.addon_bytes(), 0 if os.path.isdir(f"{EXTRAS}/zonos") else 500_000_000, os.path.expanduser(f"~/.cache/huggingface/hub/models--{ZONOS_REPO.replace('/', '--')}")
            if package:
                self.pip("zonos", [ADDON], 500_000_000, lambda done, _: show(done, total), stop)
            code = "import sys;sys.path.append(sys.argv[1]);from huggingface_hub import snapshot_download as d;d(sys.argv[2])"
            self.wait(["-c", code, f"{EXTRAS}/zonos", ZONOS_REPO],
                      lambda: show(min(total - 1, package + folder_size(hub)), total), stop)
        self.progress("speech", "Expressive voices", job)

    def copy_me(self, mic):
        """Copy the owner's voice: they read a short text, starting with a sentence that agrees to it."""
        import numpy as np, soxr, voice
        lang, stop = self.s["language"].split("-")[0], threading.Event()
        self.cancels["record"] = stop
        try:
            x = voice.record(mic, 25, stop, lambda mode, left, level: self.send("recording", mode=mode, left=left, me=round(level, 3)))
            self.send("recording", mode="copy")
            self.keep_me(x, lang, np, soxr)
            self.change("voice", "zonos:me")
            self.send("recording", mode="done")
        except BaseException:
            self.send("recording", mode="")
            raise
        finally:
            self.cancels.pop("record", None)
        self.preview()

    def keep_me(self, x, lang, np, soxr):
        loud = float(np.abs(x).max())
        steps = [float(np.abs(x[i:i + 4410]).max()) for i in range(0, len(x), 4410)]
        if loud < 0.02 or np.mean([s > max(0.01, loud * 0.08) for s in steps]) < 0.3:
            raise RuntimeError("I could hardly hear you. Move closer to the microphone and try again.")
        x = x / loud * 0.8
        heard = self.bot.listen.another().final(soxr.resample(x[:15 * 44100], 44100, 16000).astype(np.float32))
        if self.bot.lang.said(SCRIPT[lang][0], heard) < 0.6:
            raise RuntimeError("I didn't hear the first sentence, the one that says it's your voice. Read it clearly and try again.")
        me = self.bot.copy_voice(x)
        os.makedirs(store.MINE, mode=0o700, exist_ok=True)
        with open(os.open(f"{store.MINE}/{lang}.npy", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            np.save(f, me)

    def forget_me(self):
        """Delete the copy, and go back to an ordinary voice wherever it was in use."""
        used = self.voice(self.s["language"]) == "zonos:me"
        self.s["voices"] = {k: v for k, v in self.s["voices"].items() if v != "zonos:me"}
        shutil.rmtree(store.MINE, ignore_errors=True)
        self.save()
        if used:
            self.bot.set_voice(default_voice(self.s["language"]))

    def start_mic(self, mic=""):
        import voice
        self.stop_mic()
        self.mic_name = mic
        self.bot.s.update(self.for_bot())
        threading.Thread(target=self.rewarm, daemon=True).start()
        self.mic = voice.Mic(self.bot, mic=mic, alone=not self.calls)

    def answer(self, key, via, mic, cable):
        """Take a call, beside the owner's own conversation and any other calls."""
        import voice
        c = self.calls.get(key)
        if not c or c.over:
            return
        try:
            if via == "air":
                self.stop_mic()                   # both would need the room's speakers and microphone
            used = [o.bot.slot for o in self.calls.values() if o.bot]
            c.bot = voice.Assistant(self.for_bot(), self.brain, lambda kind, **d: self.send(kind, **{**d, "line": key}), beside=self.bot,
                                    slot=next((n for n in range(1, brain.SLOTS) if n not in used), -1))
            c.bot.call = via                      # so it's instructed for a caller from the start
            self.teach()
            threading.Thread(target=self.rewarm, args=(c.bot,), daemon=True).start()
            c.mic = voice.Mic(c.bot, call=via, mic=mic, cable=cable,
                              alone=not self.mic and not any(o.mic for o in self.calls.values()))
        except BaseException:
            self.hang_up(key)
            raise
        if c.over:                                # it ended while we were getting ready
            self.hang_up(key)

    def hang_up(self, key):
        c = self.calls.pop(key, None)
        if c:
            c.over = True
            if c.mic:
                c.mic.close()
            if c.bot:
                c.bot.end()

    def rewarm(self, bot=None):
        """An idle model leaves memory; have it loading, and reading, while the greeting plays."""
        try:
            (bot or self.bot).warm()
        except Exception:
            pass                                  # the first question will report it properly

    def preview(self):
        """Say the greeting in the current voice."""
        import sounddevice as sd, numpy as np
        if self.mic or not self.bot:
            return
        x = np.concatenate(list(self.bot.mouth.stream(self.bot.lang.greeting, self.s["speed"])))
        sd.play(x, 48000)

    # ---- requests from the app
    def act(self, d):
        do = d.get("do")
        if do == "alive":
            self.alive = time.time()
            return
        if do == "sound":                         # many times a second, so first
            c = self.calls.get(d.get("line"))
            if c and c.mic:
                c.mic.remote(base64.b64decode(d["pcm"]))
            return
        if do == "hello":
            self.catalogue()
            self.show_knowledge()
            self.push()
            self.slow("Starting…", self.boot)
        elif do == "setup" and d.get("language") in LANGS and self.valid_model(d.get("model")) and not self.busy:
            self.slow("Downloading…", lambda: self.setup(d["language"], d["model"]))
        elif do == "cancel":
            for c in list(self.cancels.values()):
                c.set()
        elif do == "retry" and not self.busy:
            self.slow("Starting…", self.boot)
        elif do == "change" and not self.busy and self.bot:
            k, v = d.get("key"), d.get("value")
            ok = {"language": v in LANGS, "asr": v in self.asr_choices(self.s["language"]), "model": self.valid_model(v),
                  "voice": v in [x["id"] for x in self.voices(self.s["language"])]}
            if ok.get(k):
                self.slow("Switching…", lambda: self.change(k, v))
        elif do == "set":
            self.quick(d)
        elif do in ("know", "unknow"):
            key = d.get("id") if isinstance(d.get("id"), str) else ""
            if do == "unknow":
                self.know.drop(key)
            elif isinstance(d.get("text"), str) and d["text"].strip():
                self.know.put(key, str(d.get("title", "")), d["text"], d.get("callers"))
            self.teach()
            self.show_knowledge()
            if self.bot and self.bot.lang and not self.busy:
                threading.Thread(target=self.rewarm, daemon=True).start()
        elif do == "usage":
            self.usage = bool(d.get("on"))
        elif do == "remove" and not self.busy:
            lang = self.s["language"]
            if (d.get("type"), d.get("id")) not in (("asr", self.asr(lang)), ("voices", self.voice(lang).split(":")[1]),
                                                  ("llm", brain.folder(self.s["model"]))):
                store.remove(d.get("type"), d.get("id"))
            self.push()
        elif self.bot and self.bot.lang:
            if do == "start" and not self.mic:
                self.slow("Turning on the microphone…", lambda: self.start_mic(str(d.get("mic", ""))))
            elif do == "call" and isinstance(d.get("line"), str) and d["line"] not in self.calls:
                via, key = "app" if d.get("via") == "app" else "air", d["line"]
                self.calls[key] = Call("".join(c for c in str(d.get("app", "")) if c.isalnum() or c in " -")[:40])
                self.push()
                self.slow("", lambda: self.answer(key, via, str(d.get("mic", "")), str(d.get("cable", ""))), busy=False)
                if "record" in self.cancels:      # a call can't wait for that
                    self.cancels["record"].set()
            elif do == "addon" and not self.busy and not self.has_addon():
                self.slow("Downloading…", self.install_addon)
            elif do in ("record", "forget_me") and not (self.busy or self.mic or self.calls):
                if do == "forget_me":
                    self.slow("Switching…", self.forget_me)
                elif self.has_addon() and self.s["language"] in ZONOS:
                    self.slow("Listening to your voice…", lambda: self.copy_me(str(d.get("mic", ""))))
            elif do == "stop" and d.get("line"):
                if c := self.calls.get(d["line"]):
                    c.over = True
                    self.slow("", lambda: self.hang_up(d["line"]), busy=False)
            elif do == "stop":
                self.slow("Stopping…", self.stop_mic)
            elif do == "hush":
                c = self.calls.get(d.get("line"))
                bot = c.bot if c else None if d.get("line") else self.bot
                if bot:
                    bot.interrupt()
            elif do == "forget":
                self.bot.interrupt()
                self.bot.history.clear()
            elif do == "preview":
                threading.Thread(target=self.preview, daemon=True).start()

    def valid_model(self, m):
        return isinstance(m, str) and m in MODELS

    def quick(self, d):
        """Takes effect immediately, nothing to load."""
        for k, lo, hi in (("speed", 0.6, 1.6), ("pause", 0.3, 1.5)):
            if isinstance(d.get(k), (int, float)) and not isinstance(d[k], bool):
                self.s[k] = min(hi, max(lo, float(d[k])))
        if d.get("echo") in ("cancel", "headphones", "mute"):
            self.s["echo"] = d["echo"]
        if isinstance(d.get("call_aloud"), bool):
            self.s["call_aloud"] = d["call_aloud"]
        if d.get("calls") in ("off", "ask", "auto"):
            self.s["calls"] = d["calls"]
        if isinstance(d.get("call_notes"), str):
            self.s["call_notes"] = d["call_notes"].strip()[:600]
        if isinstance(d.get("call_greeting"), str):
            lang, text = self.s["language"], d["call_greeting"].strip()[:300]
            self.s["call_greetings"].pop(lang, None)
            if text and text != LANGS[lang][8]:
                self.s["call_greetings"][lang] = text
        for b in [self.bot, *(c.bot for c in list(self.calls.values()))]:
            if b:
                b.s.update(self.for_bot())
        self.save()
        self.push()

    # ---- background
    def levels(self):
        """How loud each side is, for the display. Only while someone is talking to us."""
        while True:
            live = [(k, c.bot) for k, c in list(self.calls.items()) if c.mic] + ([(None, self.bot)] if self.mic else [])
            time.sleep(0.05 if live else 0.25)
            for line, b in live:
                me, ai = b.level["me"], b.level["ai"]
                b.level.update(me=0.0, ai=0.0)
                mode = "speaking" if len(b.buf) and not b.hold and not b.paused else "thinking" if b.generating and not b.hold else "listening"
                self.send("level", me=round(me, 3), ai=round(ai, 3), mode=mode, line=line)

    def watch(self):
        me, llm = psutil.Process(), []
        while True:
            time.sleep(2)
            if self.alive and time.time() - self.alive > 8:
                self.alive = 0.0                  # the window is stuck, or the Mac slept; a healthy app takes over again by itself
                self.restore_microphone()
            if self.usage:
                try:
                    llm = [p for p in llm if p.is_running()] or self.brain.processes()
                    self.send("usage", cpu=round(me.cpu_percent()), mb=me.memory_info().rss >> 20,
                              model_mb=sum(p.memory_info().rss for p in llm) >> 20)
                except psutil.Error:
                    llm = []

    def quit(self):
        for c in list(self.cancels.values()):
            c.set()
        try:
            self.stop_mic()
            for key in list(self.calls):
                self.hang_up(key)
            self.brain.close()
        finally:
            self.restore_microphone()             # in case the app crashed
            os._exit(0)

    @staticmethod
    def restore_microphone():
        shell = f"{store.HERE}/../../MacOS/Alapia"
        if os.path.exists(shell):
            subprocess.Popen([shell, "--restore-microphone"], stdin=subprocess.DEVNULL, stdout=2)


def folder_size(p):
    return sum(os.lstat(os.path.join(a, f)).st_size for a, _, fs in os.walk(p) for f in fs if not os.path.islink(os.path.join(a, f))) if os.path.isdir(p) else 0


if __name__ == "__main__":
    app = App()
    threading.Thread(target=app.levels, daemon=True).start()
    threading.Thread(target=app.watch, daemon=True).start()
    for line in sys.stdin:
        try:
            app.act(json.loads(line))
        except (ValueError, AttributeError, TypeError) as e:
            print("bad request:", repr(e), file=sys.stderr)
    app.quit()
