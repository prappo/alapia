<div align="center">

<img src="docs/icon.png" width="112" alt="">

# Alapia

**A private AI voice assistant for your Mac that takes your calls for you.**

You answer. The AI talks. You read along. It speaks 41 languages and runs entirely on your Mac.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/hero-dark.png">
  <img src="docs/hero-light.png" width="100%" alt="Three Alapia windows: past calls, the AI on two calls at once, and a conversation in Bangla">
</picture>

<sub>macOS 14.4 or later · Apple silicon · no account, no cloud, no monthly fee</sub>

</div>

## What it does

- **Takes over calls in the apps you already use.** Alapia notices when a call starts in Chrome, Slack, Zoom or another app, and can talk for you. Your side goes silent, and you can take the call back at any moment.
- **Answers WhatsApp for you.** Turn it on, and Alapia picks up WhatsApp voice calls after 5 seconds of ringing.
- **Handles two calls at once.** Each caller hears only their own answers.
- **Saves every call as text**, so you can read and search it later.
- **Talks with you too.** Ask it anything out loud, and interrupt it whenever you like.
- **Stays private.** Listening, thinking and speaking all happen on your Mac. After the first download, it works without the internet.
- **Is honest with callers.** Its standard greeting says it's an AI, and it's told never to hide that.

## A closer look

<table>
<tr>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/knowledge-dark.png">
  <img src="docs/knowledge-light.png" width="100%" alt="Knowledge settings: notes marked Only me or Callers too">
</picture>

**Teach it about you.** Add notes, PDFs or Word files. You choose what callers may hear and what's only for you.

</td>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/callsettings-dark.png">
  <img src="docs/callsettings-light.png" width="100%" alt="Call settings: what happens when a call starts, notes for callers, and the greeting">
</picture>

**Decide how it answers.** It can take over by itself, ask you first, or stay out. Write your own greeting.

</td>
</tr>
<tr>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/languages-dark.png">
  <img src="docs/languages-light.png" width="100%" alt="Language settings with a searchable list of languages">
</picture>

**Speak your language.** English, বাংলা, हिन्दी, Español, العربية, 中文 and 35 more. Each one is a separate download.

</td>
<td width="50%" valign="top">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/voice-dark.png">
  <img src="docs/voice-light.png" width="100%" alt="Voice and AI settings: voice, your own voice, speed and AI model">
</picture>

**Pick a voice, or use your own.** Read aloud for 25 seconds and it can speak like you. The recording isn't kept.

</td>
</tr>
</table>

<sub>These are real screens of the app. The conversations in them are made up.</sub>

## Get started

There's no ready-made download yet, so you build it yourself. You need Xcode and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/prappo/alapia.git
cd alapia
./signing.sh    # once: lets macOS remember the app's permissions between builds
./build.sh
open dist/Alapia.app
```

Then pick a language and an AI model:

| AI model | Download | Your Mac's memory |
|---|---|---|
| Gemma 4 E2B: lighter and faster | 3.6 GB | 8 GB or more |
| Gemma 4 E4B: smartest | 5.6 GB | 16 GB or more |

**To let it take calls:** open Settings, Calls, and install the Alapia microphone. Your Mac asks for your password. Leave the microphone in your call apps on **Default**, then answer calls as usual.

## Good to know

- Only WhatsApp calls can be answered automatically, for now. In other apps you answer, and Alapia takes over from there.
- Automatic answering picks up for everyone who calls. It needs WhatsApp open, your Mac unlocked, and Alapia allowed under Privacy & Security, Accessibility. Calls with a separate video answer button are left ringing.
- It can't tell apart two calls inside the same app, such as two Chrome tabs.
- Tested on a real call in WhatsApp's Mac app, and with practice calls in Chrome. Real Slack, Meet and Zoom calls still need testing.
- 12 of the languages are marked "basic" in the app. It understands speech less accurately in those.
- Calls are saved as text. Many places require you to tell the caller, so check the rules where you live.

## How it works

```
caller's voice → speech recognition → AI model → voice → Alapia microphone → caller
                 sherpa-onnx          llama.cpp   Piper or
                                      (Gemma 4)   ZONOS3-Mini
```

The app is written in SwiftUI, with a Python voice engine inside it. The Alapia microphone is a small audio driver of our own.

<details>
<summary><b>Notes for developers</b></summary>

- `dist/Alapia.app` is the finished app. It contains its own Python and needs nothing else in this folder.
- Without `./signing.sh`, macOS asks for the microphone and system audio again after each build. The certificate it makes is free and only means something on your own Mac.
- `mac/` is the SwiftUI interface, `engine/` the voice engine. They exchange lines of JSON over stdin/stdout.
- Two screens run side by side: Assistant (your own conversation) and Calls. In the engine each call is its own `Assistant` that borrows the loaded models; messages carry a `line` id (none = yours).
- My Voice: Settings, Voice & AI, copies the owner's voice from 25 seconds of reading (`copy_me` in `engine/main.py`, ZONOS3-Mini). The first sentence must agree to it and is checked with speech recognition. Only 192 numbers are kept, in `my-voice/<language>.npy`; the recording never reaches the disk. In this voice a call always opens by saying it's an AI, even with a custom greeting.
- Driver: `driver/AlapiaAudio.c`, a Core Audio server plug-in, installed from Settings, Calls (`mac/Driver.swift`). Microphone n plays channel n of the "Alapia Voice" output. One microphone can't give each app different sound: macOS mixes them (measured). `driver/test.c` runs it without installing: `clang -fsanitize=address -framework CoreFoundation -framework CoreAudio driver/test.c`. Raise CFBundleVersion in `driver/Info.plist` when it changes, so the app offers the update.
- Calls: `mac/Calls.swift` spots any app that uses the mic and plays sound at once. Each call gets its own virtual mic (from our own driver, or BlackHole for apps set to it; the AI takes two at once); a free one is kept as the Mac's default mic, fed with your voice until the AI takes over (browsers ignore a mic change once a call has started). Two calls inside one app can't be told apart.
- Answering: `mac/Ringer.swift` presses WhatsApp's `CallUI_AcceptButton` through Accessibility, reading only the hidden names of controls in windows that have just opened. WhatsApp refuses microphones that report themselves as virtual, so the driver's say they're USB. If it's ever seen on the real microphone, answering stops, so callers don't hear the room.
- Finished calls are text files in `calls/` under the folder below; the Calls screen reads them back.
- AI model: `engine/brain.py` runs `vendor/llama/llama-server`, llama.cpp's own server (1.2.0-dev, commit 868803eb5, MIT; the arm64 half of the copy inside Ollama.app 0.40). It listens on a private socket file and keeps one slot per conversation. Models are Gemma 4 files pinned by SHA-256; ones already downloaded by Ollama are cloned, not fetched again.
- Knowledge: `engine/knowledge.py`. Each item is for the owner only unless marked for callers; calls are never given the rest. Up to 12,000 characters go straight into the AI's instructions; longer documents are searched per question by matching word pieces, so a question in one language won't find passages in another.
- To add a language: a row in `engine/languages.py`, then `python engine/make_catalog.py` to pin its downloads.
- The app was first called Duplex; this project folder still is. Models, settings and call transcripts are in `~/Library/Application Support/Alapia`.
- `old-web/` is the earlier browser version; `old-web/start.command` still runs it.

</details>
