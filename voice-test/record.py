"""Records your voice for about 25 seconds, copies it, and plays the result."""
import os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, sounddevice as sd, soundfile as sf
HERE = os.path.dirname(os.path.abspath(__file__)); OUT = f"{HERE}/my-voice"; REF = f"{OUT}/recording.wav"; SECONDS = 25
TEXT = """
    এটা আমার নিজের কণ্ঠ, আর আমি চাই অ্যাপটা এটা নকল করুক।
    আজ সকালে আবহাওয়া খুব সুন্দর ছিল, তাই আমি হেঁটে বাজারে গিয়েছিলাম।
    মাছ, চাল আর কিছু সবজি কিনলাম। পথে এক পুরোনো বন্ধুর সঙ্গে দেখা হলো।
    আমরা অনেকক্ষণ কাজ আর পরিবার নিয়ে কথা বললাম।
    তুমি কেমন আছো? অনেকদিন পর দেখা হয়ে সত্যিই ভালো লাগলো!
"""

def record():
    d = next((i for i, x in enumerate(sd.query_devices()) if x["max_input_channels"] and "BlackHole" not in x["name"]), None)
    print(f"\nUse only your own voice. Sit somewhere quiet and talk the way you do on the phone.\n\nRead this aloud:\n{TEXT}")
    input("Press Return when you're ready... ")
    for n in (3, 2, 1):
        print(f"  {n}", end="\r", flush=True); time.sleep(1)
    x = sd.rec(int(SECONDS * 44100), samplerate=44100, channels=1, dtype="float32", device=d)
    for n in range(SECONDS, 0, -1):
        print(f"  Recording, {n:2} seconds left ", end="\r", flush=True); time.sleep(1)
    sd.wait(); print("  Done.                          ")
    return x[:, 0]

def main():
    os.makedirs(OUT, exist_ok=True)
    while not os.environ.get("REF"):
        x = record(); loud = float(np.abs(x).max()); talk = np.mean([np.abs(x[i:i + 4410]).max() > max(.01, loud * .08) for i in range(0, len(x), 4410)])
        if loud < .02 or talk < .3:
            print("I could hardly hear you. Check that Terminal may use the microphone, move closer, and let's try again."); continue
        if loud > .99: print("That was a little too loud, so it may sound rough. You can run this again from further away.")
        sf.write(REF, x / loud * .8, 44100); break
    print("\nCopying your voice. This takes about 20 seconds...")
    import clone
    _, _, _, res = clone.run(os.environ.get("REF") or REF, OUT)
    for lang, name in (("bn", "Bangla"), ("en", "English")):
        r = res[lang]; print(f"\n{name}: likeness {r['like']:.2f} (over 0.7 is a close match), starts speaking in {r['first']:.2f} s. Playing...")
        if not os.environ.get("QUIET"): subprocess.run(["afplay", r["file"]])
    print(f"\nTo hear them again, open {OUT}\nTo delete your recording and the copies, put that folder in the Trash.\n")

main()
