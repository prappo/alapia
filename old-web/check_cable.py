"""Check that sound really passes through both BlackHole cables. Run: .venv/bin/python check_cable.py
Nothing is played on your speakers. Don't run it during a call."""
import sys, numpy as np, sounddevice as sd
from talk import CALL_IN, CALL_OUT
SR = 48000


def check(name, what):
    d = next((i for i, x in enumerate(sd.query_devices()) if name in x["name"]), None)
    if d is None:
        print(f"MISSING  {name}: macOS hasn't loaded it. Restart the Mac.")
        return False
    n = SR * 2
    t = np.arange(n) / SR
    sent = (.3 * np.sin(2 * np.pi * (300 * t + 700 * t * t))).astype(np.float32)   # a rising tone, 300 Hz to 3.1 kHz
    sent[: SR // 4] = sent[-SR // 2 :] = 0
    got = sd.playrec(np.stack([sent, sent], 1), SR, channels=2, device=(d, d), blocking=True)[:, 0]
    size = 2 * n
    c = np.fft.irfft(np.fft.rfft(got, size) * np.conj(np.fft.rfft(sent, size)))[: SR // 2]
    lag = int(c.argmax())
    a, b = sent[: n - lag], got[lag:]
    match = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    level = float(np.linalg.norm(b) / np.linalg.norm(a))
    ok = match > .95 and level > .5
    print(f"{'OK      ' if ok else 'PROBLEM '} {name} ({what}): match {match:.3f}, level {level:.2f}, delay {lag / SR * 1000:.0f} ms")
    return ok


r = [check(CALL_IN, "caller to AI"), check(CALL_OUT, "AI to caller")]
sys.exit(not all(r))
