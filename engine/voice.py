"""The voice engine, fully local: mic -> streaming ASR -> LLM -> TTS -> speaker. main.py drives it for the app."""
import collections, gc, json, os, queue, re, threading, time
from concurrent.futures import ThreadPoolExecutor
import httpx, numpy as np, sherpa_onnx, soxr
from livekit import rtc
import store
from ear import Ear
from languages import Language
from knowledge import Facts

HERE = os.path.dirname(os.path.abspath(__file__))
SR, BLOCK = 16000, 512       # 32 ms, the window Silero VAD expects
OUT_SR = 48000
SPECULATE = 0.2              # start preparing a reply after this much silence
TRIGGER = 0.19               # this much voice pauses the reply; shorter blips are often our own echo
LEAK, CLEAR = 0.15, 0.6      # share of mic sound left after echo removal: below LEAK it is our own
                             # voice, above CLEAR it is surely someone else's
EARLY = 1.2                  # speech this soon into a reply is the user finishing their sentence
PREROLL = 16                 # blocks (~0.5 s) kept from before speech was detected
# Virtual microphones, one per call: where to play so it comes out of each, and on which channel (None: all of them).
CABLES = {"Alapia": ("Alapia Voice", 0), "Alapia 2": ("Alapia Voice", 1), "Alapia 3": ("Alapia Voice", 2),
          "BlackHole 2ch": ("BlackHole 2ch", None), "BlackHole 16ch": ("BlackHole 16ch", None)}
# "3.5" and "1,000" are not pauses, so those marks only count before a space.
END = re.compile(r"[।॥?!\n。！？؟۔]|[.](?=\s)")
SOFT = re.compile(r"[।॥?!\n。！？؟۔،，、；؛;—]|[.,:](?=\s)")

DEFAULTS = {"model": "gemma4:e4b", "speed": 1.0, "pause": 0.5, "echo": "cancel", "call_notes": "",
            "call_aloud": False, "call_greeting": ""}
# echo: cancel | headphones | mute


# ---------------------------------------------------------------- voices
class Piper:
    def __init__(self, name, speaker=None):
        from piper_tts import PiperVoice
        self.v, self.speaker = PiperVoice.load(f"{store.path('voices', name)}/{name}.onnx"), speaker

    def stream(self, text, speed):
        from piper_tts import SynthesisConfig
        for c in self.v.synthesize(text, SynthesisConfig(speaker_id=self.speaker, length_scale=1 / speed)):
            x = np.frombuffer(c.audio_int16_bytes, np.int16).astype(np.float32) / 32768
            yield soxr.resample(x, c.sample_rate, OUT_SR).astype(np.float32)

    def close(self):
        pass


class Zonos:
    def __init__(self, voice, lang):
        os.environ["HF_HUB_OFFLINE"] = "1"       # it's already here: don't ask the internet about it
        import mlx.core as mx
        from mlx_audio.tts import load
        mx.set_cache_limit(64 << 20)
        self.mx, self.m = mx, load("mlx-community/ZONOS3-Mini")
        self.pick(voice, lang)

    def pick(self, voice, lang):
        """One of its own voices, or "me": the copy of the owner's."""
        me = np.load(store.my_voice(lang), allow_pickle=False) if voice == "me" else None
        self.voice, self.lang, self.me = None if voice == "me" else voice, lang, me

    def stream(self, text, speed):
        rs = None
        for r in self.m.generate(text=text, voice=self.voice, speaker_embedding=self.me, speed=speed, lang_code=self.lang,
                                 stream=True, streaming_interval=0.4):
            rs = rs or soxr.ResampleStream(r.sample_rate, OUT_SR, 1, dtype="float32")
            yield rs.resample_chunk(np.array(r.audio, dtype=np.float32).reshape(-1))
        if rs:
            yield rs.resample_chunk(np.zeros(0, np.float32), last=True)

    def copy(self, x):
        """What makes a voice sound like itself, from 44.1 kHz speech."""
        try:
            return np.array(self.m.extract_speaker_embedding(x), np.float32)
        finally:
            self.m._speaker_encoder = None       # only needed for this
            self.mx.clear_cache()

    def close(self):
        self.m = None
        gc.collect()
        self.mx.clear_cache()


def load_tts(spec, lang):
    kind, name, *speaker = spec.split(":")
    return Zonos(name, lang.split("-")[0]) if kind == "zonos" else Piper(name, int(speaker[0]) if speaker else None)


class Mouth:
    """The loaded voice, shared by every conversation. They take turns sentence by sentence, on one thread:
    MLX models must stay on the thread that loaded them."""
    def __init__(self):
        self.tts, self.thread = None, ThreadPoolExecutor(1)

    def run(self, job):
        return self.thread.submit(job).result()

    def stream(self, text, speed):
        out, stop = queue.Queue(), threading.Event()

        def job():
            try:
                for x in self.tts.stream(text, speed):
                    if stop.is_set():
                        break
                    out.put(x)
                out.put(None)
            except Exception as e:
                out.put(e)
        self.thread.submit(job)
        try:
            while (x := out.get()) is not None:
                if isinstance(x, Exception):
                    raise x
                yield x
        finally:
            stop.set()                       # interrupted: let the next sentence in


# ---------------------------------------------------------------- engine
class Assistant:
    """One conversation. `beside` another one, it borrows that one's loaded models but nothing that was said."""
    def __init__(self, settings=None, brain=None, on_event=lambda kind, **d: None, beside=None, slot=0):
        self.s = {**DEFAULTS, **(settings or {})}
        self.brain, self.slot, self.emit = brain, slot, on_event
        self.facts = Facts([])               # what this listener may know
        self.lock = threading.RLock()        # playback state and turn bookkeeping
        self.ear = threading.RLock()         # recogniser state
        self.mouth = beside.mouth if beside else Mouth()
        self.talk = ThreadPoolExecutor(1)    # our own sentences, in order
        self.level = {"me": 0.0, "ai": 0.0}  # loudest since last looked at, for the display
        c = sherpa_onnx.VadModelConfig()
        c.silero_vad.model = f"{HERE}/vad/silero_vad.onnx"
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
        self.listen, self.lang = (beside.listen.another(), beside.lang) if beside else (None, None)
        self.call = ""      # talking to a caller: "app" (one app's sound) or "air" (speakers and mic)
        self.pre = collections.deque(maxlen=PREROLL)
        self.levels = collections.deque(maxlen=30)   # (before, after) echo removal, last 0.3 s
        self.log = collections.deque(maxlen=200)     # why replies were cut; numbers only, no speech
        self.new_utterance()

    @property
    def tts(self):
        return self.mouth.tts

    def end(self):
        self.interrupt()
        self.talk.shutdown(wait=False)

    # ---- switching parts while running; each old part is released first or right after
    def use(self, lang, asr, voice):
        """Switch to a language: its recogniser and its voice load side by side, then swap in together.
        The old ones go first, so memory never holds two languages. The microphone must be off."""
        lang = Language(lang)
        self.interrupt()
        with ThreadPoolExecutor(1) as ex:
            keep = self.listen and (self.listen.key, self.listen.locale) == (asr, lang.locale)
            if not keep:
                self.listen = None
                self.drop_voice()
                gc.collect()
            ears = None if keep else ex.submit(Ear, asr, lang.locale)
            self.set_voice(voice, lang)
            ears = self.listen if keep else ears.result()
        with self.ear:
            if self.lang and self.lang.code != lang.code:
                self.history.clear()
            self.listen, self.lang = ears, lang
            self.new_utterance()
        gc.collect()

    def copy_voice(self, x):
        """The owner's voice from a recording, using the expressive voice if it's loaded."""
        def job():
            z = self.tts if isinstance(self.tts, Zonos) else None
            t = z or Zonos("", self.lang.code)
            try:
                return t.copy(x)
            finally:
                if not z:
                    t.close()
        return self.mouth.run(job)

    @property
    def mine(self):
        return isinstance(self.tts, Zonos) and self.tts.me is not None

    def drop_voice(self):
        def drop():
            if self.tts:
                self.tts.close()
            self.mouth.tts = None
        self.mouth.run(drop)

    def set_voice(self, spec, lang=None):
        lang = lang or self.lang
        self.interrupt()

        def swap():
            old = self.tts
            if isinstance(old, Zonos) and spec.startswith("zonos:"):
                old.pick(spec.split(":")[1], lang.code.split("-")[0])
                return
            new = load_tts(spec, lang.code)
            for _ in new.stream(lang.greeting, 1.0):     # the first run is slow; get it over with
                pass
            self.mouth.tts = new
            if old:
                old.close()
        self.mouth.run(swap)
        gc.collect()

    def warm(self, lang=None):
        """Load the AI model and its instructions, so the first answer isn't slow."""
        lang = lang or self.lang
        for _ in self.brain.chat([{"role": "system", "content": self.system(lang)}, {"role": "user", "content": lang.greeting}], self.slot, 1):
            pass                                  # reading the instructions is the slow part

    def set_model(self, name):
        self.interrupt()
        old = self.s["model"]
        try:
            self.brain.start(name)
            self.s["model"] = name
            self.warm()
        except Exception:
            self.s["model"] = old
            self.brain.start(old)
            raise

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
                self.level["ai"] = max(self.level["ai"], float(np.abs(out).max()))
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

    def system(self, lang=None):
        return (lang or self.lang).system(self.call, self.s["call_notes"], self.facts.always, self.mine)

    def greet(self):
        """Not just polite: the echo canceller needs a few seconds of our voice to adapt."""
        self.interrupt()
        turn = self.turn
        self.greeting = self.generating = True

        text = self.lang.open_call(self.s["call_greeting"], self.mine) if self.call else self.lang.greeting
        self.emit("bot", text=text, turn=turn)

        def job():
            for x in self.mouth.stream(text, self.s["speed"]):
                if not self.play(x, turn):
                    return
            self.generating = False
        self.talk.submit(job)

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
        self.level["me"] = max(self.level["me"], float(np.abs(x).max()))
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
        self.hearing, self.audio, self.text = False, [], ""
        self.silence = self.voiced = self.sound = 0.0
        self.overlap = False     # did this utterance start over our voice?
        self.early = False       # ... just as we began, so probably the rest of their sentence?
        self.share = 1.0         # not_echo() when we paused
        self.after = 0.0         # seconds of voice after we went quiet; long means a real person
        self.draft = None        # transcript a reply is already being prepared for

    def transcript(self):
        return self.listen.final(np.concatenate(self.audio))

    def feed(self, block):
        with self.ear:
            self._feed(block)

    def _feed(self, block):
        busy = self.speaking
        self.greeting &= busy
        if self.greeting or (busy and self.s["echo"] == "mute" and self.call != "app"):
            if self.hearing:
                self.new_utterance()
            self.pre.clear()
            return
        self.vad.accept_waveform(block)
        while not self.vad.empty():
            self.vad.pop()
        voiced = self.vad.is_speech_detected()
        if not self.hearing:
            self.pre.append(block)
            if not voiced:
                return               # silence costs only the tiny voice detector
            self.hearing = True
            self.listen.start()
            new = list(self.pre)
            self.pre.clear()
        else:
            new = [block]
        self.audio += new
        text = self.listen.hear(np.concatenate(new))
        if text != self.text:
            self.text = text
            self.emit("partial", text=text)
            if self.draft is not None and self.listen.once and self.lang.plain(text) != self.lang.plain(self.draft):
                self.draft = None        # a late last word: prepare the reply again with it
                if self.hold:
                    self.interrupt()

        if voiced:
            self.silence, self.voice_end = 0.0, time.time()
            self.voiced += BLOCK / SR
            self.sound += BLOCK / SR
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
            if self.lang.count(self.draft) and not self.lang.is_stop(self.draft):
                self.reply(self.draft)
        if self.silence >= self.s["pause"] or (self.overlap and not self.text and self.silence >= 0.25):
            self.finish()

    def finish(self):
        text = self.draft if self.draft is not None else self.transcript()
        count, said = self.lang.count(text), ""
        if self.overlap and self.rec:
            said = " ".join(p for _, p in self.rec["phrases"])
        # A noise without words (cough, bump, trace of echo), or our own words coming back: not a reason to stop.
        # Nemotron often writes nothing for a lone "stop", so there a clear, word-long voice does count.
        lone = self.listen.once and self.share >= CLEAR and self.sound >= 0.3
        echo = self.overlap and (not count and not lone or self.share < CLEAR and self.lang.is_echo(text, said))
        if self.overlap:
            self.log.append({"at": time.strftime("%H:%M:%S"), "played": round(self.pos_out / OUT_SR, 2),
                             "share": round(self.share, 2), "words": count, "sound": round(self.sound, 2), "after": round(self.after, 2), "carried_on": echo, "early": self.early})
            self.emit("cut", **self.log[-1])
        if echo or (self.overlap and self.lang.is_backchannel(text)):
            if not echo:
                self.emit("user", text=text, note="carrying on")
            self.paused = False
        elif self.lang.is_stop(text) or (self.overlap and count <= 2 and not (self.early and count)):
            self.interrupt()
            self.carry = ""
            if count:
                self.emit("user", text=text, note="stopped")
        elif count:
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
            if self.carry and not self.lang.has_stop(text):
                text = f"{self.carry} {text}"
            self.hold = self.generating = True
            self.rec = {"text": text, "phrases": [], "t0": self.voice_end}
            before = next((h["content"] for h in reversed(self.history) if h["role"] == "user"), "")
            found = self.facts.find(text, before)       # goes with the question, so the instructions stay loaded
            asked = f"{self.lang.about(self.call)}\n{found}\n\n{text}" if found else text
            msgs = [{"role": "system", "content": self.system()}, *self.history, {"role": "user", "content": asked}]
            phrases = queue.Queue()
            self.talk.submit(self._speak, phrases, self.rec, self.turn)
            threading.Thread(target=self._think, args=(msgs, phrases, self.turn), daemon=True).start()

    def _think(self, msgs, phrases, turn):
        pending, started = "", False
        try:
            for word in self.brain.chat(msgs, self.slot):
                if turn != self.turn:
                    break
                pending += word
                # Start talking at the first comma; afterwards use whole sentences.
                while m := (END if started else SOFT).search(pending, 8 if self.lang.spaced else 3):
                    p, pending = self.lang.clean(pending[:m.end()]), pending[m.end():]
                    if p:
                        started = True
                        phrases.put(p)
            if self.lang.clean(pending):
                phrases.put(self.lang.clean(pending))
        except httpx.TransportError:
            if turn == self.turn:
                self.emit("error", text="The AI model stopped. Quit Alapia and open it again.")
        except Exception as e:
            if turn == self.turn:            # not when the call simply ended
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
                for x in self.mouth.stream(p, self.s["speed"]):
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


def virtual(name):
    return "BlackHole" in name or name.startswith("Alapia")


def real_speaker():
    """The normal speaker or headphones, even while the Mac's default output is a virtual cable."""
    import sounddevice as sd
    devs, default = sd.query_devices(), sd.default.device[1]
    real = [i for i, d in enumerate(devs) if d["max_output_channels"] and not virtual(d["name"])]
    return default if default in real else next(iter(real), None)


def real_mic(mic):
    """The microphone asked for. Never a virtual one, even if the Mac's default is: we'd hear only silence."""
    import sounddevice as sd
    source = find_device(mic, "input") if mic else None
    if source is None and virtual(sd.query_devices(kind="input")["name"]):
        source = next((i for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] and not virtual(d["name"])), None)
    return source


def record(mic, seconds, stop, show):
    """The owner reading aloud, at 44.1 kHz, kept in memory only. Calls show(mode, seconds left, loudness)."""
    import sounddevice as sd
    sd._terminate(); sd._initialize()
    source = real_mic(mic)
    got = []
    with sd.InputStream(44100, 4410, device=source, channels=1, dtype="float32", callback=lambda d, *_: got.append(d[:, 0].copy())):
        for n in (3, 2, 1):
            show("wait", n, 0.0)
            if stop.wait(1):
                raise store.Cancelled
        got.clear()
        end = time.time() + seconds + 3          # in case the microphone stalls
        while len(got) < seconds * 10 and time.time() < end:
            show("record", seconds - len(got) // 10, float(np.abs(got[-1]).max()) if got else 0.0)
            if stop.wait(0.1):
                raise store.Cancelled
    return np.concatenate(got) if got else np.zeros(1, np.float32)


class Mic:
    """Live microphone and speaker around an Assistant. `call` is "air" to hold a call through the
    room (we hear the caller from the speakers, the call hears us with the real mic), or "app" when the Mac app
    sends us the calling app's sound through remote() and we answer into `cable`, that app's microphone."""
    def __init__(self, bot, call="", mic="", cable="", alone=True):
        import sounddevice as sd
        if alone:                             # this would cut off any other conversation's sound
            sd._terminate(); sd._initialize()     # notice headphones plugged in since last time
        self.bot, self.q, self.monitor = bot, queue.Queue(), None
        source, sink = None if call == "app" else real_mic(mic), None
        self.channel = None
        if call == "app":
            name, self.channel = CABLES.get(cable, ("", None))
            sink = find_device(name, "output") if name else None
            if sink is None:
                raise RuntimeError("Install the Alapia microphone first, in Settings, Calls, so other apps can hear the AI.")
            if bot.s["call_aloud"] and (real := real_speaker()) is not None:
                self.heard = {"bot": collections.deque()}      # the caller already plays from the app itself
                self.monitor = sd.OutputStream(OUT_SR, OUT_SR // 50, device=real, channels=1, dtype="float32",
                                               callback=self.on_monitor)
        # Every channel of BlackHole carries the voice: some apps listen to the first, others to the average.
        self.out = sd.OutputStream(OUT_SR, OUT_SR // 50, device=sink, channels=sd.query_devices(sink)["max_output_channels"] if call == "app" else 1,
                                   dtype="float32", callback=self.on_speaker)
        self.mic = None if call == "app" else \
            sd.InputStream(SR, SR // 50, device=source, channels=1, dtype="float32", callback=self.on_mic)
        self.rest, self.last_remote = np.zeros(0, np.float32), 0.0
        bot.call = call
        bot.interrupt(); bot.carry = ""
        self.lag = [None, None]
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.out.start(); self.thread.start()
        if self.mic:
            self.mic.start()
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
        for b in self.bot.capture(d[:, 0].copy()):
            self.q.put(b)

    def remote(self, pcm):
        """Sound from the calling app: 16 kHz mono 16-bit."""
        self.last_remote = time.time()
        x = np.concatenate([self.rest, np.frombuffer(pcm, np.int16).astype(np.float32) / 32768])
        n = len(x) // 160 * 160                # capture() wants whole 10 ms steps
        self.rest = x[n:]
        if n:
            for b in self.bot.capture(x[:n]):
                self.q.put(b)

    def on_speaker(self, o, n, t, _):
        if self.bot.call == "app" and time.time() - self.last_remote > 0.2:
            for b in self.bot.capture(np.zeros(n * SR // OUT_SR, np.float32)):     # the app went quiet: silence still has to pass
                self.q.put(b)
        self.measure(1, t.outputBufferDacTime - t.currentTime)
        x = self.bot.pull(n)
        if self.channel is None:
            o[:] = x[:, None]
        else:                                # the other channels belong to other calls
            o[:] = 0
            o[:, self.channel] = x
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
        if self.mic:
            self.mic.close()
        self.out.close()
        if self.monitor:
            self.monitor.close()
        self.q.put(None)
        self.thread.join(2)
        self.bot.interrupt()
        with self.bot.ear:
            self.bot.new_utterance()
