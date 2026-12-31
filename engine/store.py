"""Where models live, and downloading them: resumable, checksummed, with overall progress."""
import hashlib, json, os, shutil, threading
import httpx
from languages import LANGS

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.environ.get("ALAPIA_HOME") or os.path.expanduser("~/Library/Application Support/Alapia")
MINE = f"{HOME}/my-voice"                       # what makes the owner's voice theirs, as 192 numbers; one per language read
CATALOG = json.load(open(f"{HERE}/catalog.json"))


def path(kind, key):
    return f"{HOME}/models/{kind}/{key}"          # kind: asr | voices


def my_voice(lang):
    """The copy made while reading this language, which speaks it best, or else any other."""
    have = sorted(os.listdir(MINE)) if os.path.isdir(MINE) else []
    have = [f for f in have if f.endswith(".npy")]
    own = f"{lang.split('-')[0]}.npy"
    return f"{MINE}/{own if own in have else have[0]}" if have else None


def installed(kind, key):
    d = path(kind, key)
    return all(os.path.isfile(f"{d}/{f['name']}") and os.path.getsize(f"{d}/{f['name']}") == f["size"]
               for f in CATALOG[kind][key]["files"])


def size(kind, key):
    return sum(f["size"] for f in CATALOG[kind][key]["files"])


def title(kind, key):
    c = CATALOG[kind][key]
    if kind == "llm":
        return f"AI model · {c['label']}"
    if kind == "voices":
        return f"{LANGS[c['lang']][0]} · {c['name'].title()}"
    langs = [r[0] for r in LANGS.values() if r[2] == key]
    return f"{langs[0]} · {c['label']}" if len(langs) == 1 else f"{len(langs)} languages · {c['label']}"


def used():
    """Everything downloaded, for the storage list."""
    out = []
    for kind in ("llm", "asr", "voices"):
        root = f"{HOME}/models/{kind}"
        for key in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if key in CATALOG[kind]:
                out.append({"kind": kind, "id": key, "title": title(kind, key), "bytes": sum(e.stat().st_size for e in os.scandir(f"{root}/{key}"))})
    return out


def remove(kind, key):
    if key in CATALOG.get(kind, {}):              # only ever our own, known folders
        shutil.rmtree(path(kind, key), ignore_errors=True)


class Cancelled(Exception):
    pass


def download(items, progress, cancel: threading.Event):
    """items: [(kind, key)]. Calls progress(done_bytes, total_bytes)."""
    files = [(path(k, key), f) for k, key in items for f in CATALOG[k][key]["files"]]
    total, done = sum(f["size"] for _, f in files), 0
    missing = sum(f["size"] for d, f in files if not os.path.exists(f"{d}/{f['name']}"))
    progress(0, total)
    os.makedirs(HOME, exist_ok=True)
    if shutil.disk_usage(HOME).free < missing + (1 << 30):
        raise RuntimeError(f"Not enough free disk space: {missing / 1e9:.1f} GB plus some headroom is needed.")
    with httpx.Client(timeout=30, follow_redirects=True) as http:
        for d, f in files:
            dest, part = f"{d}/{f['name']}", f"{d}/{f['name']}.part"
            if os.path.isfile(dest) and os.path.getsize(dest) == f["size"]:
                done += f["size"]
                progress(done, total)
                continue
            os.makedirs(d, exist_ok=True)
            for attempt in range(4):
                have, sha = 0, hashlib.sha256()
                if os.path.exists(part):
                    with open(part, "rb") as p:
                        while b := p.read(1 << 20):
                            sha.update(b)
                            have += len(b)
                try:
                    if have < f["size"]:
                        with http.stream("GET", f["url"], headers={"Range": f"bytes={have}-"} if have else {}) as r:
                            r.raise_for_status()
                            if have and r.status_code != 206:
                                have, sha = 0, hashlib.sha256()
                            with open(part, "ab" if have else "wb") as p:
                                for b in r.iter_bytes(1 << 18):
                                    if cancel.is_set():
                                        raise Cancelled
                                    p.write(b)
                                    sha.update(b)
                                    have += len(b)
                                    progress(done + have, total)
                    if have == f["size"] and sha.hexdigest() == f["sha256"]:
                        break
                    os.remove(part)               # damaged: start this file again
                    if attempt == 3:
                        raise RuntimeError(f"{f['name']} arrived damaged. Try again.")
                except httpx.HTTPError as e:
                    if attempt == 3:
                        raise RuntimeError("The download was interrupted. Check your internet connection and try again.") from e
                    if cancel.wait(1 + attempt):
                        raise Cancelled
            os.replace(part, dest)
            done += f["size"]
