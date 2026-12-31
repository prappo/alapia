"""Speech recognisers behind one small interface: start(), hear(new audio) -> words so far, final(all audio) -> transcript."""
import copy, re, threading
import numpy as np, sherpa_onnx
import store

SR = 16000


class Ear:
    def __init__(self, key, locale):
        d, self.kind = store.path("asr", key), store.CATALOG["asr"][key]["kind"]
        f = {n["name"].split(".")[0]: f"{d}/{n['name']}" for n in store.CATALOG["asr"][key]["files"]}
        self.key, self.locale, self.s = key, locale, None
        self.lock = threading.RLock()            # one loaded model can serve several conversations, in turn
        if self.kind == "transducer":
            self.r = sherpa_onnx.OnlineRecognizer.from_transducer(**f, num_threads=1, decoding_method="modified_beam_search")
        elif self.kind == "nemotron":            # already slow enough: greedy, on two threads
            self.r = sherpa_onnx.OnlineRecognizer.from_transducer(**f, num_threads=2)
        elif self.kind == "ctc":
            self.r = sherpa_onnx.OnlineRecognizer.from_zipformer2_ctc(**f, num_threads=1)
        else:
            self.r = sherpa_onnx.OfflineRecognizer.from_omnilingual_asr_ctc(**f, num_threads=4)
        # Silence added after the last word so it comes out: these models think in steps of this size.
        self.pad = int(SR * (1.6 if key.startswith("kroko") else 0.5))
        self.live = self.kind != "omnilingual"
        # Nemotron is as accurate live as in a second pass, and big enough that a second pass would be felt.
        self.once = self.kind == "nemotron"
        self.final(np.zeros(SR // 2, np.float32))        # the first run is slow; get it over with

    def another(self):
        """A second listener on the same loaded model."""
        e = copy.copy(self)
        e.s, e.heard, e.new, e.text = None, [], 0, ""
        return e

    def stream(self):
        s = self.r.create_stream()
        if self.kind == "nemotron":
            s.set_option("language", self.locale)
        return s

    @staticmethod
    def tidy(text):
        return re.sub(r"<[^>]*>", "", text).strip()

    def start(self):
        self.s, self.heard, self.new, self.text = self.stream() if self.live else None, [], 0, ""

    def hear(self, x):
        with self.lock:
            return self._hear(x)

    def _hear(self, x):
        if self.live:
            self.s.accept_waveform(SR, x)
            while self.r.is_ready(self.s):
                self.r.decode_stream(self.s)
            self.text = self.tidy(self.r.get_result(self.s))
            return self.text
        # This model only reads whole recordings, so re-read the last few seconds every so often.
        self.heard.append(x)
        self.new += len(x)
        if self.new >= 0.6 * SR:
            self.new = 0
            self.text = self.whole(self.r, np.concatenate(self.heard)[-5 * SR:])
        return self.text

    def whole(self, r, x):
        s = r.create_stream()
        s.accept_waveform(SR, x)
        r.decode_stream(s)
        return self.tidy(s.result.text)

    def final(self, x):
        if self.once and self.s and self.text:
            return self.text
        with self.lock:
            if not self.live:
                return self.whole(self.r, x)
            s = self.stream()
            s.accept_waveform(SR, np.concatenate([x, np.zeros(self.pad, np.float32)]))
            s.input_finished()
            while self.r.is_ready(s):
                self.r.decode_stream(s)
            return self.tidy(self.r.get_result(s))
