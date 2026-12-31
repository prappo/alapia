# Alapia

A Mac app you talk to, in 41 languages. Speech recognition, the AI model (llama.cpp) and voice all run on this Mac.

- `dist/Alapia.app` is the finished app. It contains its own Python and needs nothing else in this folder.
- `./build.sh` rebuilds it (needs Xcode and `uv`). macOS asks for the microphone again after each rebuild.
- `mac/` is the SwiftUI interface, `engine/` the voice engine. They exchange lines of JSON over stdin/stdout.
- Two screens run side by side: Assistant (your own conversation) and Calls. In the engine each call is its own `Assistant` that borrows the loaded models; messages carry a `line` id (none = yours).
- My Voice: Settings, Voice & AI, copies the owner's voice from 25 seconds of reading (`copy_me` in `engine/main.py`, ZONOS3-Mini). The first sentence must agree to it and is checked with speech recognition. Only 192 numbers are kept, in `my-voice/<language>.npy`; the recording never reaches the disk. In this voice a call always opens by saying it's an AI, even with a custom greeting.
- Driver: `driver/AlapiaAudio.c`, a Core Audio server plug-in, installed from Settings, Calls (`mac/Driver.swift`). Microphone n plays channel n of the "Alapia Voice" output. One microphone can't give each app different sound: macOS mixes them (measured). `driver/test.c` runs it without installing: `clang -fsanitize=address -framework CoreFoundation -framework CoreAudio driver/test.c`. Raise CFBundleVersion in `driver/Info.plist` when it changes, so the app offers the update.
- Calls: `mac/Calls.swift` spots any app that uses the mic and plays sound at once. Each call gets its own virtual mic (from our own driver, or BlackHole for apps set to it; the AI takes two at once); a free one is kept as the Mac's default mic, fed with your voice until the AI takes over (browsers ignore a mic change once a call has started). Two calls inside one app can't be told apart.
- Finished calls are text files in `calls/` under the folder below; the Calls screen reads them back.
- AI model: `engine/brain.py` runs `vendor/llama/llama-server`, llama.cpp's own server (1.2.0-dev, commit 868803eb5, MIT; the arm64 half of the copy inside Ollama.app 0.40). It listens on a private socket file and keeps one slot per conversation. Models are Gemma 4 files pinned by SHA-256; ones already downloaded by Ollama are cloned, not fetched again.
- Knowledge: `engine/knowledge.py`. Each item is for the owner only unless marked for callers; calls are never given the rest. Up to 12,000 characters go straight into the AI's instructions; longer documents are searched per question by matching word pieces, so a question in one language won't find passages in another.
- To add a language: a row in `engine/languages.py`, then `python engine/make_catalog.py` to pin its downloads.
- The app was first called Duplex; this project folder still is. Models, settings and call transcripts are in `~/Library/Application Support/Alapia`.
- `old-web/` is the earlier browser version; `old-web/start.command` still runs it.

Run `./signing.sh` once before building: it makes a free local certificate, so macOS keeps Alapia's microphone and system audio permissions from one build to the next.
