#!/bin/zsh
# Takes Alapia's virtual microphone out again.
[[ -e /Library/Audio/Plug-Ins/HAL/AlapiaAudio.driver ]] || { echo "It isn't installed."; exit; }
echo "This removes the Alapia microphone. macOS will ask for your password, and sound stops for a second or two.\n"
osascript -e 'tell application id "local.alapia.voice" to quit' >/dev/null 2>&1; sleep 2
osascript -e 'do shell script "/bin/rm -rf /Library/Audio/Plug-Ins/HAL/AlapiaAudio.driver && /usr/bin/killall coreaudiod" with prompt "Alapia wants to remove its microphone." with administrator privileges' && echo "Removed."
