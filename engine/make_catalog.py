"""Developer tool: pin every downloadable file (address, size, SHA-256) into catalog.json."""
import json, os
from concurrent.futures import ThreadPoolExecutor
import httpx
from languages import LANGS, regions

os.chdir(os.path.dirname(os.path.abspath(__file__)))
A = "sherpa-onnx-streaming-zipformer-"
KROKO = ["encoder.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt"]
ASR = {  # id: (kind, repo, files, label)
    **{f"kroko-{l}": ("transducer", f"csukuangfj/{A}{l}-kroko-2025-08-06", KROKO, "Kroko streaming") for l in ("en", "fr", "de", "es")},
    "vosk-bn": ("transducer", f"csukuangfj2/{A}bn-vosk-2026-02-09", KROKO, "Vosk streaming"),
    "vosk-ru": ("transducer", f"csukuangfj/{A}small-ru-vosk-int8-2025-08-16",
                ["encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx", "tokens.txt"], "Vosk streaming"),
    "zipformer-zh": ("ctc", f"csukuangfj/{A}ctc-zh-int8-2025-06-30", ["model.int8.onnx", "tokens.txt"], "Zipformer streaming"),
    "nemotron": ("nemotron", "csukuangfj2/sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-160ms-int8-2026-06-11",
                 ["encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt"], "Nemotron 3.5 streaming"),
    "omnilingual": ("omnilingual", "csukuangfj2/sherpa-onnx-omnilingual-asr-1600-languages-300M-ctc-int8-2025-11-12",
                    ["model.int8.onnx", "tokens.txt"], "Omnilingual"),
}
http = httpx.Client(timeout=60, follow_redirects=True)


def tree(repo, rev, path=""):
    r = http.get(f"https://huggingface.co/api/models/{repo}/tree/{rev}/{path}", params={"recursive": "true"})
    r.raise_for_status()
    return {x["path"]: x for x in r.json() if x["type"] == "file"}


def entry(repo, rev, x, name):
    url = f"https://huggingface.co/{repo}/resolve/{rev}/{x['path']}"
    if "lfs" in x:
        sha = x["lfs"]["oid"]
    else:
        import hashlib
        sha = hashlib.sha256(http.get(url).content).hexdigest()
    return {"name": name, "url": url, "size": x["size"], "sha256": sha}


def asr(item):
    key, (kind, repo, files, label) = item
    rev = http.get(f"https://huggingface.co/api/models/{repo}").json()["sha"]
    t = tree(repo, rev)
    return key, {"kind": kind, "label": label, "files": [entry(repo, rev, t[f], f) for f in files]}


def voice(item):
    lang, key, v, rev = item
    fs = [f for f in v["files"] if f.endswith((".onnx", ".onnx.json"))]
    folder = os.path.dirname(fs[0])
    t = tree("rhasspy/piper-voices", rev, folder)
    return key, {"lang": lang, "name": v["name"].replace("_", " "), "region": v["language"]["code"],
                 "country": v["language"]["country_english"], "quality": v["quality"], "speakers": v["num_speakers"],
                 "files": [entry("rhasspy/piper-voices", rev, t[f], os.path.basename(f)) for f in sorted(fs)]}


rev = http.get("https://huggingface.co/api/models/rhasspy/piper-voices").json()["sha"]
voices = http.get(f"https://huggingface.co/rhasspy/piper-voices/resolve/{rev}/voices.json").json()
todo = [(l, k, v, rev) for l in LANGS for r in regions(l) for k, v in voices.items()
        if v["language"]["code"] == r and v["quality"] in ("medium", "high") and l != "zh"]
with ThreadPoolExecutor(6) as ex:
    out = {"asr": dict(ex.map(asr, ASR.items())), "voices": dict(ex.map(voice, todo))}
# The current Chinese voices need a 1 GB pronunciation model; this earlier edition of Huayan doesn't.
repo = "csukuangfj/vits-piper-zh_CN-huayan-medium"
sha = http.get(f"https://huggingface.co/api/models/{repo}").json()["sha"]
t = tree(repo, sha)
out["voices"]["zh_CN-huayan-medium"] = {
    "lang": "zh", "name": "huayan", "region": "zh_CN", "country": "China", "quality": "medium", "speakers": 1,
    "files": [entry(repo, sha, t[f], f) for f in ("zh_CN-huayan-medium.onnx", "zh_CN-huayan-medium.onnx.json")]}
with open("catalog.json", "w") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(len(out["asr"]), "recognisers,", len(out["voices"]), "voices;", sorted(set(LANGS) - {v["lang"] for v in out["voices"].values()}), "without a voice")
