#!/bin/zsh
# Builds build/AlapiaAudio.driver, Alapia's own virtual microphone.
set -e; cd "$(dirname "$0")/.."; d=build/AlapiaAudio.driver; rm -rf $d; mkdir -p $d/Contents/MacOS
clang -O2 -Wall -Wextra -Wno-unused-parameter -Wno-four-char-constants -Wno-multichar -Wno-missing-field-initializers -Wno-switch -fvisibility=hidden -arch arm64 -mmacosx-version-min=14.4 -bundle -framework CoreFoundation -framework CoreAudio \
  driver/AlapiaAudio.c -o $d/Contents/MacOS/AlapiaAudio
cp driver/Info.plist $d/Contents/; codesign --force --sign "${SIGN:--}" $d; codesign --verify --strict $d; echo "built $d"
