"""What the owner has told us: notes and documents, each marked for the owner alone or for callers too.
Short ones are always in the AI's instructions, which costs nothing once loaded. Long ones are searched for each question."""
import collections, json, math, os, re, unicodedata, uuid
import store

FILE = f"{store.HOME}/knowledge.json"
SHORT = 1500                   # characters: a note this long is always known in full
WHOLE = 12000                  # ... and so is everything together, up to this
MOST = 400_000                 # characters kept from one document


def plain(s):
    return " ".join("".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in s.lower()).split())


def grams(s):
    """Word pieces of three letters: finds inflected words, in any script, without knowing the language."""
    return {w[i:i + 3] for w in plain(s).split() for i in range(max(1, len(w) - 2))}


def pieces(text, size=500):
    out = [""]
    for p in re.split(r"(?<=[.!?।。\n])\s*", text):
        while len(p) > size:
            cut = p.rfind(" ", 1, size) + 1 or size
            out.append(p[:cut]); p = p[cut:]
        if len(out[-1]) + len(p) > size:
            out.append("")
        out[-1] += p + " "
    return [p.strip() for p in out if p.strip()]


class Facts:
    """What one kind of listener may know."""
    def __init__(self, items):
        fits = sum(len(i["text"]) for i in items) <= WHOLE
        always, room = [], WHOLE
        self.pieces = []
        for i in items:
            if (fits or len(i["text"]) <= SHORT) and len(i["text"]) <= room:
                always.append(f"{i['title']}: {i['text']}"); room -= len(i["text"])
            else:
                self.pieces += [(i["title"], p, grams(i["title"] + " " + p)) for p in pieces(i["text"])]
        self.always = "\n".join(always)
        n = collections.Counter(g for *_, gs in self.pieces for g in gs)
        self.rare = {g: math.log(1 + len(self.pieces) / k) for g, k in n.items()}

    def find(self, question, before=""):
        """The passages of long documents most likely to answer this."""
        if not self.pieces:
            return ""
        q, b = grams(question), grams(before)
        def score(gs):
            return (sum(self.rare.get(g, 0) for g in q & gs) + 0.3 * sum(self.rare.get(g, 0) for g in (b - q) & gs)) / (len(gs) + 60) ** 0.5
        best = sorted(self.pieces, key=lambda p: -score(p[2]))[:4]
        return "\n".join(f"{t}: {p}" for t, p, gs in best if q & gs)


class Knowledge:
    def __init__(self):
        try:
            self.items = [i for i in json.load(open(FILE, encoding="utf-8")) if {"id", "title", "text", "callers"} <= i.keys()]
        except (OSError, ValueError, AttributeError):
            self.items = []
        self.sort()

    def sort(self):
        self.me, self.callers = Facts(self.items), Facts([i for i in self.items if i["callers"] is True])

    def put(self, key, title, text, callers):
        item = {"id": key or uuid.uuid4().hex, "title": " ".join(title.split())[:80] or "Note",
                "text": text.strip()[:MOST], "callers": callers is True}     # private unless clearly said otherwise
        at = next((n for n, i in enumerate(self.items) if i["id"] == item["id"]), None)
        if at is None:
            self.items.insert(0, item)
        else:
            self.items[at] = item
        self.save()

    def drop(self, key):
        self.items = [i for i in self.items if i["id"] != key]
        self.save()

    def save(self):
        os.makedirs(store.HOME, exist_ok=True)
        with open(os.open(FILE + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(FILE + ".new", FILE)
        self.sort()
