"""The AI model, run by llama.cpp's own server as a helper process. It listens on a private file, not a network port."""
import json, os, shutil, subprocess, tempfile, threading, time
import httpx
import store

SERVER = next((p for p in (f"{store.HERE}/../llama/llama-server", f"{store.HERE}/../vendor/llama/llama-server") if os.path.exists(p)), "llama-server")
ROOM = 8192                    # tokens each conversation can hold: instructions, what the owner taught us, recent talk
SLOTS = 3                      # conversations kept ready at once: the owner's and two calls
IDLE = 900                     # seconds unused before the model leaves memory; it's back in about a second
SOURCE = "https://registry.ollama.ai/v2/library/gemma4/blobs/sha256:"

# "draft" is a small helper that guesses ahead, which doubles the speed.
FILES = {
    "gemma4:e4b": [
        ("model.gguf", 5493439296, "370c2879f17648d337b0ab4e208fdce348e24d1060064e93d7645daafd56d39c"),
        ("draft.gguf", 98653280, "05612e54110f8f68bade01dfcc546cdc6914d11dde0b650a65f263f0f87bbbd2"),
    ],
    "gemma4:e2b": [
        ("model.gguf", 3502493472, "6dd7ac24fe13a238898e16e253ebc7a72fa27fb83f2658c2f6c241df3af5937d"),
        ("draft.gguf", 97817696, "dd57b3b7308f65058f87be2e546c0aed07c84731426980f5aff28160fe1df9fb"),
    ]}
MODELS = {"gemma4:e4b": ("Gemma 4 E4B", "Smartest, for 16 GB or more"), "gemma4:e2b": ("Gemma 4 E2B", "Lighter and faster, fits 8 GB Macs")}


def folder(model):
    return model.replace(":", "-")


store.CATALOG["llm"] = {folder(m): {"label": MODELS[m][0], "files": [{"name": n, "size": s, "sha256": d, "url": SOURCE + d} for n, s, d in fs]}
                        for m, fs in FILES.items()}


def installed(model):
    return model in FILES and store.installed("llm", folder(model))


def adopt():
    """Models already on this Mac from Ollama: the same files, so share them. A clone takes no extra space."""
    blobs = os.path.expanduser("~/.ollama/models/blobs")
    for m, fs in FILES.items():
        have = [(f"{blobs}/sha256-{d}", n, s) for n, s, d in fs]
        if installed(m) or not all(os.path.isfile(p) and os.path.getsize(p) == s for p, _, s in have):
            continue
        d = store.path("llm", folder(m))
        os.makedirs(d, exist_ok=True)
        for p, n, _ in have:
            if subprocess.run(["cp", "-c", p, f"{d}/{n}"], capture_output=True).returncode:      # another disk: leave it, download when needed
                shutil.rmtree(d, ignore_errors=True)
                break


class Brain:
    def __init__(self):
        self.model = self.process = None
        self.lock = threading.RLock()
        self.dir = tempfile.mkdtemp(prefix="alapia-")          # only this user can open it
        self.socket = f"{self.dir}/ai.sock"
        self.http = httpx.Client(transport=httpx.HTTPTransport(uds=self.socket), base_url="http://ai", timeout=120)

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    def start(self, model):
        """Have this model running. Only one is ever in memory."""
        with self.lock:
            if self.running and self.model == model:
                return
            if not installed(model):
                raise RuntimeError("The AI model isn't downloaded yet.")
            self.stop()
            d = store.path("llm", folder(model))
            args = [SERVER, "-m", f"{d}/model.gguf", "-md", f"{d}/draft.gguf", "--spec-type", "draft-mtp", "--host", self.socket,
                    "-c", str(ROOM * SLOTS), "-np", str(SLOTS), "-ngl", "99", "--sleep-idle-seconds", str(IDLE), "-lv", "1"]
            # The shell ends the server as soon as we're gone, however we went: it waits on a pipe only we hold.
            self.process = subprocess.Popen(["/bin/sh", "-c", 'exec 3<&0; "$@" </dev/null 3<&- & p=$!; (cat <&3 >/dev/null; kill $p) & wait $p; e=$?; kill $! 2>/dev/null; exit $e', "ai", *args],
                                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
            self.model = model
            end = time.time() + 60
            while time.time() < end and self.running:
                try:
                    if self.http.get("/health").status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
            self.stop()
            raise RuntimeError("The AI model couldn't start. There may not be enough free memory; try a smaller model.")

    def stop(self):
        with self.lock:
            p, self.process = self.process, None
            if p:
                try:
                    p.stdin.close()
                    p.wait(5)
                except (OSError, subprocess.TimeoutExpired):
                    p.kill()
            if os.path.exists(self.socket):
                os.remove(self.socket)

    def close(self):
        self.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def chat(self, messages, slot=-1, limit=160):
        """The answer, piece by piece. Each conversation keeps its own slot, so nothing is read twice."""
        body = {"messages": messages, "stream": True, "temperature": 0.6, "max_tokens": limit, "id_slot": slot, "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False}}
        for attempt in (0, 1):
            try:
                with self.http.stream("POST", "/v1/chat/completions", json=body) as r:
                    if r.status_code != 200:
                        raise RuntimeError(json.loads(r.read()).get("error", {}).get("message", "unknown error"))
                    for line in r.iter_lines():
                        if line.startswith("data: {"):
                            attempt = 1              # it has begun: too late to start over
                            d = json.loads(line[6:])
                            if "error" in d:
                                raise RuntimeError(d["error"].get("message", "unknown error"))
                            for c in d.get("choices", []):
                                yield c["delta"].get("content") or ""
                return
            except httpx.TransportError:
                if attempt or not self.model:
                    raise
                self.start(self.model)               # it had stopped: bring it back, once

    def processes(self):
        """For showing how much memory the model uses."""
        import psutil
        return [p for p in psutil.Process(self.process.pid).children() if p.name() == "llama-server"] if self.running else []
