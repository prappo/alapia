"""Realtime Bangla voice chat, fully local: mic -> streaming ASR -> LLM -> TTS -> speaker.

This file is the engine plus a terminal front end; app.py puts a web page on top of it."""
import argparse, collections, gc, json, os, queue, re, threading, time
from concurrent.futures import ThreadPoolExecutor
import httpx, numpy as np, sherpa_onnx, soxr
from livekit import rtc

os.chdir(os.path.dirname(os.path.abspath(__file__)))
SR, BLOCK = 16000, 512       # 32 ms, the window Silero VAD expects
OUT_SR = 48000
SPECULATE = 0.2              # start preparing a reply after this much silence
TRIGGER = 0.19               # this much voice pauses the reply; shorter blips are often our own echo
LEAK, CLEAR = 0.15, 0.6      # share of mic sound left after echo removal: below LEAK it is our own
                             # voice, above CLEAR it is surely someone else's
EARLY = 1.2                  # speech this soon into a reply is the user finishing their sentence
PREROLL = 16                 # blocks (~0.5 s) kept from before speech was detected
SYSTEM = ("তুমি একজন বন্ধুসুলভ বাংলা ভয়েস সহকারী। সবসময় সহজ, কথ্য বাংলায় উত্তর দাও। "
          "উত্তর খুব ছোট রাখো, এক বা দুই বাক্য। সংখ্যা কথায় লেখো। "
          "তালিকা, ইমোজি, মার্কডাউন বা ইংরেজি অক্ষর ব্যবহার করবে না। "
          "ব্যবহারকারীর কথা স্পিচ রিকগনিশন থেকে আসে, তাই ভুল বানান থাকলে অর্থ অনুমান করে নাও।")
GREETING = "হ্যালো! আমি শুনছি, বলুন কী জানতে চান।"
CALL_SYSTEM = ("\nতুমি এখন ফোনের মালিকের হয়ে একটি ফোন কলে কথা বলছ। তুমি এআই, এটা কখনো লুকাবে না। "
               "ফোনের মালিককে 'উনি' বলবে, 'আপনার মালিক' বলবে না। "
               "যা জানো না তা বানিয়ে বলবে না, আর মালিকের হয়ে কোনো কথা দেবে না বা টাকা, পাসওয়ার্ড বা ওটিপি নিয়ে কিছু করবে না। "
               "দরকার হলে নাম আর বার্তা জেনে নাও এবং বলো যে মালিককে জানানো হবে।")
# WhatsApp plays the caller into one virtual cable and hears us from the other.
CALL_IN, CALL_OUT = "BlackHole 16ch", "BlackHole 2ch"
BACKCHANNEL = {"হুম", "হুঁ", "হ্যাঁ", "হ্যা", "আচ্ছা", "ও", "জি", "ঠিক", "আছে"}
STOP = {"থামুন", "থামো", "থাম", "থামেন", "থামাও", "থামান", "চুপ", "স্টপ", "বন্ধ"}
STOP_FILLER = {"করো", "করুন", "কর", "করেন", "প্লিজ", "এবার", "এখন", "একটু", "থাকো", "থাকুন"}
END = re.compile(r"[।?!\n]")
SOFT = re.compile(r"[।?!\n,;—]")

DEFAULTS = {"asr": "vosk", "model": "gemma4:e4b", "tts": "piper:bn_IN-rasa_female-medium",
            "speed": 1.0, "pause": 0.5, "echo": "cancel", "call_notes": "", "call_monitor": True, "call_via": "air",
            "call_greeting": "হ্যালো! আমি একজন এআই সহকারী, ফোনের মালিকের হয়ে কথা বলছি। বলুন, কীভাবে সাহায্য করতে পারি?"}
# echo: cancel | headphones | mute


def clean(s):
    """Keep Bangla, basic Latin and punctuation; drop markdown, emoji and stray foreign scripts."""
    s = re.sub(r"[*_#`~]|[^\u0964\u0965\u0980-\u09FF\u200c\u200d -~\n—–…‘’“”]", "", s)
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------- voices
class Piper:
    def __init__(self, name, speaker=None):
        from piper_tts import PiperVoice
        self.v, self.speaker = PiperVoice.load(f"models/tts/{name}.onnx"), speaker

    def stream(self, text, speed):
        from piper_tts import SynthesisConfig
        for c in self.v.synthesize(text, SynthesisConfig(speaker_id=self.speaker, length_scale=1 / speed)):
            x = np.frombuffer(c.audio_int16_bytes, np.int16).astype(np.float32) / 32768
            yield soxr.resample(x, c.sample_rate, OUT_SR).astype(np.float32)

    def close(self):
        pass


class Zonos:
    def __init__(self, voice):
        import mlx.core as mx
        from mlx_audio.tts import load
        mx.set_cache_limit(64 << 20)
        self.mx, self.m, self.voice = mx, load("mlx-community/ZONOS3-Mini"), voice

    def stream(self, text, speed):
        rs = None
        for r in self.m.generate(text=text, voice=self.voice, speed=speed, lang_code="bn",
                                 stream=True, streaming_interval=0.4):
            rs = rs or soxr.ResampleStream(r.sample_rate, OUT_SR, 1, dtype="float32")
            yield rs.resample_chunk(np.array(r.audio, dtype=np.float32).reshape(-1))
        if rs:
            yield rs.resample_chunk(np.zeros(0, np.float32), last=True)

    def close(self):
        self.m = None
        gc.collect()
        self.mx.clear_cache()


def load_tts(spec):
    kind, name, *speaker = spec.split(":")
    return Zonos(name) if kind == "zonos" else Piper(name, int(speaker[0]) if speaker else None)


# ---------------------------------------------------------------- engine
class Assistant:
    def __init__(self, settings=None, ollama="http://localhost:11434", on_event=lambda kind, **d: None):
        self.s = {**DEFAULTS, **(settings or {})}
        self.ollama, self.emit = ollama, on_event
        self.http = httpx.Client(timeout=120)
        self.lock = threading.RLock()        # playback state and turn bookkeeping
        self.ear = threading.RLock()         # recogniser state
        self.voice_thread = ThreadPoolExecutor(1)   # MLX models must stay on the thread that loaded them
        self.streaming = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens="models/asr/tokens.txt", encoder="models/asr/encoder.onnx",
            decoder="models/asr/decoder.onnx", joiner="models/asr/joiner.onnx",
            num_threads=1, decoding_method="modified_beam_search")
        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = "models/vad/silero_vad.onnx"
        c.silero_vad.min_silence_duration = 0.1
        c.silero_vad.min_speech_duration = 0.1
        c.sample_rate = SR
        self.vad = sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=30)
        # WebRTC echo canceller: subtracts what we play from what the mic hears.
        self.aec = rtc.AudioProcessingModule(echo_cancellation=True, noise_suppression=True, high_pass_filter=True)
        self.history, self.turn, self.rec, self.carry = [], 0, None, ""
        self.buf = np.zeros(0, np.float32)
        self.mic = np.zeros(0, np.float32)
        self.pos_in = self.pos_out = 0       # samples queued / played in this turn
        self.generating = self.paused = self.hold = self.greeting = False
        self.last_audio = self.voice_end = 0.0
        self.second = self.tts = None
        self.call = ""      # talking to a caller: "air" (speakers and mic) or "cable" (BlackHole)
        self.pre = collections.deque(maxlen=PREROLL)
        self.levels = collections.deque(maxlen=30)   # (before, after) echo removal, last 0.3 s
        self.log = collections.deque(maxlen=200)     # why replies were cut; numbers only, no speech
        self.new_utterance()
        self.set_asr(self.s["asr"])
        self.set_tts(self.s["tts"])
        self.set_model(self.s["model"])

    # ---- switching parts while running; each old part is released first or right after
    def set_asr(self, name):
        second = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model="models/asr-fastconformer/model.int8.onnx", tokens="models/asr-fastconformer/tokens.txt",
            num_threads=2) if name == "fastconformer" else None
        with self.ear:
            self.second = second
            self.s["asr"] = name
        gc.collect()

    def set_tts(self, spec):
        self.interrupt()

        def swap():
            old = self.tts
            if isinstance(old, Zonos) and spec.startswith("zonos:"):
                old.voice = spec.split(":")[1]
            else:
                new = load_tts(spec)
                for _ in new.stream("হ্যালো।", 1.0):     # warm up
                    pass
                self.tts = new
                if old:
                    old.close()
            self.s["tts"] = spec
        self.voice_thread.submit(swap).result()
        gc.collect()

    def set_model(self, name):
        self.interrupt()
        # Warming with the real system prompt also fills the prompt cache for the first turn.
        r = self.http.post(f"{self.ollama}/api/chat", json={**self.body(
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": "হ্যালো"}], False), "model": name})
        if r.status_code != 200:
            raise RuntimeError(r.json().get("error", r.text))
        old, self.s["model"] = self.s["model"], name
        if old != name:
            self.unload(old)

    def unload(self, name=None):
        try:
            self.http.post(f"{self.ollama}/api/generate", json={"model": name or self.s["model"], "keep_alive": 0})
        except httpx.HTTPError:
            pass

    def body(self, messages, stream):
        return {"model": self.s["model"], "messages": messages, "stream": stream, "think": False,
                "keep_alive": "15m", "options": {"temperature": 0.6, "num_predict": 160, "num_ctx": 2048}}

    # ---- speaker side
    def pull(self, n):
        """Next n samples (a multiple of 10 ms) for the speaker."""
        with self.lock:
            k = 0 if self.paused or self.hold else n
            out, self.buf = self.buf[:k], self.buf[k:]
            if len(out):
                self.last_audio = time.time()
                if self.rec and not self.pos_out:
                    self.emit("latency", seconds=round(self.last_audio - self.rec["t0"], 2))
                self.pos_out += len(out)
        out = np.pad(out, (0, n - len(out)))
        if self.echo_possible:
            for i in range(0, n, OUT_SR // 100):
                self.aec.process_reverse_stream(self.frame(out[i:i + OUT_SR // 100], OUT_SR))
        return out

    @property
    def echo_possible(self):
        cancel = self.call == "air" or (self.s["echo"] == "cancel" and not self.call)
        return cancel and time.time() - self.last_audio < 1

    @property
    def speaking(self):
        # The tail covers room echo and output latency after the last sample.
        return not self.hold and (self.generating or len(self.buf) > 0 or time.time() - self.last_audio < 0.3)

    @staticmethod
    def frame(x, sr):
        pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
        return rtc.AudioFrame(bytearray(pcm.tobytes()), sr, 1, len(pcm))

    def play(self, x, turn):
        with self.lock:
            if turn != self.turn:
                return False
            self.buf = np.concatenate([self.buf, x])
            self.pos_in += len(x)
            return True

    def system(self):
        if not self.call:
            return SYSTEM
        notes = self.s["call_notes"].strip()
        return SYSTEM + CALL_SYSTEM + (f"\nমালিকের দেওয়া তথ্য: {notes}" if notes else "")

    def greet(self):
        """Not just polite: the echo canceller needs a few seconds of our voice to adapt."""
        self.interrupt()
        turn = self.turn
        self.greeting = self.generating = True

        def job():
            for x in self.tts.stream(self.s["call_greeting"] if self.call else GREETING, self.s["speed"]):
                self.play(x, turn)
            self.generating = False
        self.voice_thread.submit(job)

    def interrupt(self):
        """Drop the current reply, remembering only the part the user actually heard."""
        with self.lock:
            rec, self.rec = self.rec, None
            if rec and self.pos_out:
                heard = " ".join(p for start, p in rec["phrases"] if start < self.pos_out)
                self.history += [{"role": "user", "content": rec["text"]}, {"role": "assistant", "content": heard}]
                self.history = self.history[-12:]
            elif rec and not self.hold:
                self.carry = rec["text"]     # cut off before we said anything: they are still asking
            self.turn += 1
            self.buf = self.buf[:0]
            self.pos_in = self.pos_out = 0
            self.generating = self.paused = self.hold = self.greeting = False
            self.last_audio = min(self.last_audio, time.time() - 0.3)

    # ---- mic side
    def capture(self, x):
        """Take mic audio (a multiple of 10 ms), remove our own echo, return full blocks for feed()."""
        if self.echo_possible:
            out = []
            for i in range(0, len(x), SR // 100):
                f = self.frame(x[i:i + SR // 100], SR)
                self.aec.process_stream(f)
                out.append(np.frombuffer(f.data, np.int16).astype(np.float32) / 32768)
                self.levels.append((float(np.square(x[i:i + SR // 100]).sum()), float(np.square(out[-1]).sum())))
            x = np.concatenate(out)
        else:
            self.levels.clear()
        self.mic = np.concatenate([self.mic, x])
        blocks = []
        while len(self.mic) >= BLOCK:
            blocks.append(self.mic[:BLOCK])
            self.mic = self.mic[BLOCK:]
        return blocks

    def not_echo(self):
        """How much of the recent mic sound survived echo removal: near 0 for our own voice, near 1 for the user's."""
        before = sum(a for a, _ in self.levels)
        return min(1.0, (sum(b for _, b in self.levels) / before) ** 0.5) if before else 1.0

    def new_utterance(self):
        self.stream, self.audio, self.text = None, [], ""
        self.silence = self.voiced = 0.0
        self.overlap = False     # did this utterance start over our voice?
        self.early = False       # ... just as we began, so probably the rest of their sentence?
        self.share = 1.0         # not_echo() when we paused
        self.after = 0.0         # seconds of voice after we went quiet; long means a real person
        self.draft = None        # transcript a reply is already being prepared for

    def transcript(self):
        """Final transcript of the whole utterance; padding flushes the recogniser's lookahead."""
        x = np.concatenate(self.audio)
        r = self.second or self.streaming
        s = r.create_stream()
        if self.second:
            s.accept_waveform(SR, x)
            r.decode_stream(s)
            return s.result.text.strip()
        s.accept_waveform(SR, np.concatenate([x, np.zeros(SR // 2, np.float32)]))
        s.input_finished()
        while r.is_ready(s):
            r.decode_stream(s)
        return r.get_result(s).strip()

    def feed(self, block):
        with self.ear:
            self._feed(block)

    def _feed(self, block):
        busy = self.speaking
        self.greeting &= busy
        if self.greeting or (busy and self.s["echo"] == "mute" and self.call != "cable"):
            if self.stream:
                self.new_utterance()
            self.pre.clear()
            return
        self.vad.accept_waveform(block)
        while not self.vad.empty():
            self.vad.pop()
        voiced = self.vad.is_speech_detected()
        if not self.stream:
            self.pre.append(block)
            if not voiced:
                return               # silence costs only the tiny voice detector
            self.stream = self.streaming.create_stream()
            new = list(self.pre)
            self.pre.clear()
        else:
            new = [block]
        self.audio += new
        self.stream.accept_waveform(SR, np.concatenate(new))
        while self.streaming.is_ready(self.stream):
            self.streaming.decode_stream(self.stream)
        text = self.streaming.get_result(self.stream).strip()
        if text != self.text:
            self.text = text
            self.emit("partial", text=text)

        if voiced:
            self.silence, self.voice_end = 0.0, time.time()
            self.voiced += BLOCK / SR
            self.after += BLOCK / SR if self.paused else 0
            if self.draft is not None:   # they carried on: bin the prepared reply
                self.draft = None
                if self.hold:
                    self.interrupt()
        else:
            self.silence += BLOCK / SR
            self.voiced = 0.0
        if busy and not self.paused and self.voiced >= TRIGGER and (share := self.not_echo()) >= LEAK:
            # Go quiet on the voice alone: words spoken over our own voice are often misheard.
            with self.lock:
                if len(self.buf):
                    self.overlap = self.paused = True
                    self.share, self.early = share, self.pos_out < EARLY * OUT_SR and bool(self.rec)
                    self.emit("paused")
                else:
                    self.interrupt()
        if self.silence >= SPECULATE and self.draft is None and not self.overlap:
            self.draft = self.transcript()
            if self.draft and not self.is_stop(self.draft):
                self.reply(self.draft)
        if self.silence >= self.s["pause"] or (self.overlap and not self.text and self.silence >= 0.25):
            self.finish()

    @staticmethod
    def is_stop(text):
        words = set(text.split())
        return bool(words & STOP) and words <= STOP | STOP_FILLER

    def finish(self):
        text = self.draft if self.draft is not None else self.transcript()
        words, said = text.split(), ""
        if self.overlap and self.rec:
            said = " ".join(p for _, p in self.rec["phrases"])
        # A noise without words (cough, bump, trace of echo), or our own words coming back: not a reason to stop.
        echo = self.overlap and (not words or self.share < CLEAR and all(w in said for w in words))
        if self.overlap:
            self.log.append({"at": time.strftime("%H:%M:%S"), "played": round(self.pos_out / OUT_SR, 2),
                             "share": round(self.share, 2), "words": len(words), "after": round(self.after, 2), "carried_on": echo, "early": self.early})
            self.emit("cut", **self.log[-1])
        if echo or (self.overlap and words and set(words) <= BACKCHANNEL):
            if not echo:
                self.emit("user", text=text, note="carrying on")
            self.paused = False
        elif self.is_stop(text) or (self.overlap and len(words) <= 2 and not (self.early and words)):
            self.interrupt()
            self.carry = ""
            self.emit("user", text=text, note="stopped")
        elif text:
            if not self.hold:
                if self.early and self.rec:
                    asked = self.rec["text"]
                    self.pos_out = 0         # they barely heard us: answer the whole sentence instead
                    self.interrupt()
                    self.carry = asked
                self.reply(text)
            with self.lock:              # let the prepared reply out
                self.carry = ""
                self.hold = False
                self.emit("user", text=text)
                for _, p in self.rec["phrases"]:
                    self.emit("bot", text=p, turn=self.turn)
        self.new_utterance()

    # ---- thinking
    def reply(self, text):
        """Start preparing a reply. It stays silent until finish() clears `hold`."""
        self.interrupt()
        with self.lock:
            if self.carry and not set(text.split()) & STOP:
                text = f"{self.carry} {text}"
            self.hold = self.generating = True
            self.rec = {"text": text, "phrases": [], "t0": self.voice_end}
            msgs = [{"role": "system", "content": self.system()}, *self.history, {"role": "user", "content": text}]
            phrases = queue.Queue()
            self.voice_thread.submit(self._speak, phrases, self.rec, self.turn)
            threading.Thread(target=self._think, args=(msgs, phrases, self.turn), daemon=True).start()

    def _think(self, msgs, phrases, turn):
        pending, started = "", False
        try:
            with self.http.stream("POST", f"{self.ollama}/api/chat", json=self.body(msgs, True)) as r:
                if r.status_code != 200:
                    raise RuntimeError(json.loads(r.read()).get("error", "unknown error"))
                for line in r.iter_lines():
                    if turn != self.turn:
                        break
                    pending += json.loads(line).get("message", {}).get("content", "")
                    # Start talking at the first comma; afterwards use whole sentences.
                    while m := (END if started else SOFT).search(pending, 8):
                        p, pending = clean(pending[:m.end()]), pending[m.end():]
                        if p:
                            started = True
                            phrases.put(p)
            if clean(pending):
                phrases.put(clean(pending))
        except httpx.ConnectError:
            self.emit("error", text="Can't reach Ollama. Open the Ollama app and try again.")
        except Exception as e:
            self.emit("error", text=f"AI model error: {e}")
        phrases.put(None)

    def _speak(self, phrases, rec, turn):
        try:
            while turn == self.turn:
                try:
                    p = phrases.get(timeout=0.05)
                except queue.Empty:
                    continue
                if p is None:
                    break
                with self.lock:
                    if turn != self.turn:
                        break
                    rec["phrases"].append((self.pos_in, p))
                    if not self.hold:
                        self.emit("bot", text=p, turn=turn)
                for x in self.tts.stream(p, self.s["speed"]):
                    if not self.play(x, turn):
                        break
        except Exception as e:
            self.emit("error", text=f"Voice error: {e}")
        with self.lock:
            if turn == self.turn:
                self.generating = False


def find_device(name, kind):
    import sounddevice as sd
    return next((i for i, d in enumerate(sd.query_devices())
                 if name in d["name"] and d[f"max_{kind}_channels"]), None)


def real_speaker():
    """The normal speaker or headphones, even while the Mac's default output is a virtual cable."""
    import sounddevice as sd
    devs, default = sd.query_devices(), sd.default.device[1]
    real = [i for i, d in enumerate(devs) if d["max_output_channels"] and "BlackHole" not in d["name"]]
    return default if default in real else next(iter(real), None)


class Mic:
    """Live microphone and speaker around an Assistant. `call` is "air" to hold a call through the
    room (we hear the caller from the speakers, WhatsApp hears us with the real mic) or "cable" to use
    virtual audio cables, where the "microphone" is the caller and the "speaker" is what they hear."""
    def __init__(self, bot, call=""):
        import sounddevice as sd
        sd._terminate(); sd._initialize()     # notice headphones plugged in since last time
        self.bot, self.q, self.monitor = bot, queue.Queue(), None
        source = sink = None
        self.last_sound = time.time()
        if call == "cable":
            source, sink = find_device(CALL_IN, "input"), find_device(CALL_OUT, "output")
            if source is None or sink is None:
                raise RuntimeError("The BlackHole audio driver isn't installed yet.")
            if bot.s["call_monitor"] and (real := real_speaker()) is not None:
                self.heard = {k: collections.deque() for k in ("caller", "bot")}
                self.monitor = sd.OutputStream(OUT_SR, OUT_SR // 50, device=real, channels=1, dtype="float32",
                                               callback=self.on_monitor)
        self.out = sd.OutputStream(OUT_SR, OUT_SR // 50, device=sink, channels=2 if call == "cable" else 1,
                                   dtype="float32", callback=self.on_speaker)
        self.mic = sd.InputStream(SR, SR // 50, device=source, channels=1, dtype="float32", callback=self.on_mic)
        bot.call = call
        # Never let a caller hear about the owner's own chat, or the other way round.
        bot.interrupt(); bot.history.clear(); bot.carry = ""
        self.lag = [None, None]
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.out.start(); self.mic.start(); self.thread.start()
        if self.monitor:
            self.monitor.start()
        bot.greet()

    def measure(self, i, seconds):
        # The stream's nominal latency can be far off (279 ms against a real 49 ms here); this is the true one.
        if self.lag[i] is None and 0 < seconds < 0.5:
            self.lag[i] = seconds
            if None not in self.lag:
                self.bot.aec.set_stream_delay_ms(int(sum(self.lag) * 1000))

    def on_mic(self, d, n, t, _):
        self.measure(0, t.currentTime - t.inputBufferAdcTime)
        if d.any():
            self.last_sound = time.time()    # a cable with nothing playing into it is exactly zero
        if self.monitor:
            self.hear("caller", np.repeat(d[:, 0], OUT_SR // SR))
        for b in self.bot.capture(d[:, 0].copy()):
            self.q.put(b)

    def on_speaker(self, o, n, t, _):
        self.measure(1, t.outputBufferDacTime - t.currentTime)
        x = self.bot.pull(n)
        o[:] = x[:, None]
        if self.monitor:
            self.hear("bot", x)

    def hear(self, who, x):
        q = self.heard[who]
        q.append(x)
        while len(q) > 5:                    # separate clocks drift: drop audio rather than fall behind
            q.popleft()

    def on_monitor(self, o, n, *_):
        o[:] = 0
        for q in self.heard.values():
            if q and len(q[0]) == n:
                o[:, 0] += q.popleft()
        np.clip(o, -1, 1, out=o)

    def loop(self):
        while (b := self.q.get()) is not None:
            self.bot.feed(b)

    def close(self):
        self.mic.close(); self.out.close()
        if self.monitor:
            self.monitor.close()
        self.q.put(None)
        self.thread.join(2)
        self.bot.interrupt()
        if self.bot.call:
            self.bot.history.clear()
            self.bot.call = ""
        with self.bot.ear:
            self.bot.new_utterance()


def run_files(bot, paths, gap, echo):
    """Play recordings in as if they were the mic, in real time. With `gap`, each recording after
    the first starts that many seconds into the reply; 0 waits for the reply to finish.
    `echo` mixes the bot's own voice back into the mic, as laptop speakers do."""
    import soundfile as sf
    n, said_at, clock, rng = SR // 100, 0, time.time(), np.random.default_rng(0)
    # Fake room: 60 ms delay, then a decaying tail of reflections.
    room = np.zeros(int(SR * 0.2), np.float32)
    room[int(SR * 0.06)] = 1
    tail = np.arange(len(room) - int(SR * 0.06))
    room[int(SR * 0.06):] += 0.15 * rng.standard_normal(len(tail)) * np.exp(-tail / (SR * 0.03))
    played = np.zeros(len(room) + n - 1, np.float32)

    def tick(x):
        nonlocal clock, played, said_at
        out = bot.pull(OUT_SR // 100)
        played = np.concatenate([played[n:], out.reshape(n, -1).mean(1)])
        mic = x + echo * np.convolve(played, room, "valid") + 0.001 * rng.standard_normal(n)
        for b in bot.capture(mic.astype(np.float32)):
            bot.feed(b)
        if said_at and (bot.paused or not len(bot.buf)):
            print(f"   (quiet {time.time() - said_at:.2f}s after user started)")
            said_at = 0
        clock += 0.01
        time.sleep(max(0, clock - time.time()))

    silent = np.zeros(n, np.float32)

    def wait(cond, limit=25):
        end = time.time() + limit
        while cond() and time.time() < end:
            tick(silent)

    bot.greet()
    wait(lambda: bot.speaking)
    for k, p in enumerate(paths):
        if k and gap:
            wait(lambda: not (bot.rec and bot.pos_out))
            start = time.time()
            wait(lambda: time.time() - start < gap)
            print(f"   (user starts talking; bot is {'talking' if len(bot.buf) else 'SILENT'})")
            said_at = time.time()
        x, sr = sf.read(p, dtype="float32")
        x = soxr.resample(x, sr, SR)
        for i in range(0, len(x) - n, n):
            tick(x[i:i + n])
        start = time.time()
        if not gap or k == len(paths) - 1:
            wait(lambda: time.time() - start < bot.s["pause"] + 1 or bot.speaking)
            start = time.time()
            wait(lambda: time.time() - start < 0.5)


def print_event(kind, text="", note="", seconds=0, **_):
    if kind == "partial":
        print(f"\r\033[K🎤 {text}", end="", flush=True)
    elif kind == "user":
        print(f"\r\033[K🎤 {text}" + (f"   [{note}]" if note else ""), flush=True)
    elif kind == "paused":
        print("  ✋", end="", flush=True)
    elif kind == "bot":
        print(f"🤖 {text}", flush=True)
    elif kind == "latency":
        print(f"   [replied {seconds:.2f}s after you stopped]", flush=True)
    elif kind == "error":
        print(f"\n[{text}]", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--asr", choices=["vosk", "fastconformer"], default=DEFAULTS["asr"])
    p.add_argument("--model", default=DEFAULTS["model"])
    p.add_argument("--tts", default=DEFAULTS["tts"], help="e.g. zonos:arjun or piper:bn_BD-google-medium:5")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--pause", type=float, default=0.5, help="seconds of silence that end your turn")
    p.add_argument("--echo", choices=["cancel", "headphones", "mute"], default="cancel",
                   help="cancel: for speakers; headphones: no processing; mute: don't listen while talking")
    p.add_argument("--ollama", default="http://localhost:11434")
    p.add_argument("--files", nargs="+", help="use recordings instead of the mic (testing)")
    p.add_argument("--gap", type=float, default=0, help="(testing)")
    p.add_argument("--sim-echo", type=float, default=0, help="(testing)")
    a = p.parse_args()
    print("Loading…")
    bot = Assistant({k: getattr(a, k) for k in DEFAULTS if hasattr(a, k)}, a.ollama, print_event)
    try:
        if a.files:
            run_files(bot, a.files, a.gap, a.sim_echo)
        else:
            mic = Mic(bot)
            print("কথা বলুন… (Ctrl+C to quit)")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        print()
