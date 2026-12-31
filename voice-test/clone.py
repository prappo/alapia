"""Voice copy test. Makes samples in the voice of a recording and measures speed and likeness. All on this Mac."""
import os, sys, time, warnings
warnings.filterwarnings("ignore"); os.environ.update(HF_HUB_OFFLINE="1", ALAPIA_HOME=os.path.expanduser("~/Library/Application Support/Alapia"))
sys.dont_write_bytecode = True; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../engine"))
import numpy as np, soundfile as sf, soxr
LINES = {"bn": ["হ্যালো! আমি একজন এআই সহকারী, ওনার হয়ে কথা বলছি।", "উনি এখন মিটিংয়ে আছেন। আপনার নাম আর বার্তাটা বলবেন?", "ঠিক আছে, আমি ওনাকে জানিয়ে দেব। ধন্যবাদ!"],
         "en": ["Hello! I'm an AI assistant, answering for the owner of this phone.", "They're in a meeting right now. Could I take your name and a message?", "All right, I'll let them know. Thank you for calling!"]}

def load():
    import mlx.core as mx
    from mlx_audio.tts import load
    mx.set_cache_limit(64 << 20)
    return load("mlx-community/ZONOS3-Mini")

def say(m, text, lang, voice):
    t, first, out = time.time(), None, []
    for r in m.generate(text=text, speaker_embedding=voice, lang_code=lang, stream=True, streaming_interval=0.4):
        a = np.array(r.audio, dtype=np.float32).reshape(-1); first = first or time.time() - t; out.append(a)
    x = np.concatenate(out)
    return x, first, (time.time() - t) / (len(x) / m.sample_rate)

def like(a, b):
    a, b = np.asarray(a).reshape(-1), np.asarray(b).reshape(-1)
    return float(a @ b / np.linalg.norm(a) / np.linalg.norm(b))

def run(ref, out, m=None):
    m = m or load(); say(m, "Hello.", "en", np.array(m.extract_speaker_embedding(ref)))      # first run is slow; get it over with
    t = time.time(); voice = np.array(m.extract_speaker_embedding(ref)); took = time.time() - t
    os.makedirs(out, exist_ok=True); res = {}
    for lang, lines in LINES.items():
        got = [say(m, x, lang, voice) for x in lines]
        gap = np.zeros(m.sample_rate // 2, np.float32)
        f = f"{out}/{ {'bn': 'bangla', 'en': 'english'}[lang] }.wav"
        sf.write(f, np.concatenate([y for g in got for y in (g[0], gap)]), m.sample_rate)
        res[lang] = dict(file=f, first=max(g[1] for g in got), speed=np.mean([g[2] for g in got]), like=like(voice, m.extract_speaker_embedding(f)))
    return m, voice, took, res
