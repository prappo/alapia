#!/bin/zsh
# Puts Alapia's virtual microphone where macOS looks for them, and restarts the sound service (not the Mac).
cd "$(dirname "$0")/.."; new="$PWD/build/AlapiaAudio.driver"; app="$PWD/dist/Alapia.app"
codesign --verify --strict "$new" 2>/dev/null || { echo "The driver isn't built. Run driver/build.sh first."; exit 1; }
echo "This installs the Alapia microphone. macOS will ask for your password.\nAll sound stops for a second or two, so don't do this during a call.\n"
open=0; pgrep -x Alapia >/dev/null && { open=1; osascript -e 'tell application id "local.alapia.voice" to quit' >/dev/null; for i in {1..30}; do pgrep -x Alapia >/dev/null || break; sleep .2; done; }
osascript - "$new" <<'A'
on run argv
  set d to "/Library/Audio/Plug-Ins/HAL/AlapiaAudio.driver"
  do shell script "/bin/mkdir -p /Library/Audio/Plug-Ins/HAL && /bin/rm -rf " & d & " && /bin/cp -R " & quoted form of (item 1 of argv) & " " & d & " && /usr/sbin/chown -R root:wheel " & d & " && /bin/chmod -R go-w " & d & " && /usr/bin/killall coreaudiod" with prompt "Alapia wants to install its microphone." with administrator privileges
end run
A
ok=$?; found=
if [[ $ok == 0 ]]; then for i in {1..20}; do sleep .5; system_profiler SPAudioDataType 2>/dev/null | grep -q "^ *Alapia:" && { found=1; break; }; done; fi
[[ $open == 1 ]] && open "$app"
if [[ $ok != 0 ]]; then echo "Nothing was installed."; elif [[ -n $found ]]; then echo "Done. The Alapia microphone is ready."; else echo "Installed, but macOS isn't showing the microphone. Tell Claude."; fi
