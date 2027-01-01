#!/bin/zsh
# Builds dist/Alapia.app: a native app with its own private Python, so it depends on nothing in this folder.
set -e; setopt nullglob
cd "$(dirname "$0")"
work=build final=dist/Alapia.app app=build/Alapia.app res=build/Alapia.app/Contents/Resources
mkdir -p $work dist
if [[ ! -d $work/python || requirements.txt -nt $work/python ]]; then
  rm -rf $work/python $work/py; UV_PYTHON_INSTALL_DIR=$work/py uv python install -q --no-bin 3.13
  mv $work/py/cpython-3.13*(/[1]) $work/python; rm -rf $work/py
  rm -f $work/python/lib/python3.13/EXTERNALLY-MANAGED
  uv pip install -q --python $work/python/bin/python3 --only-binary :all: -r requirements.txt
  # Parts of Python this app never uses.
  (cd $work/python; rm -rf include share lib/tcl* lib/tk* lib/itcl* lib/thread* lib/libtcl* lib/libtk* lib/pkgconfig \
     lib/python3.13/{test,idlelib,tkinter,turtledemo,pydoc_data,config-3.13-darwin} lib/python3.13/lib-dynload/_tkinter*)
  find $work/python -name __pycache__ -prune -exec rm -rf {} +
  $work/python/bin/python3 -m compileall -q $work/python/lib/python3.13 || true
  touch $work/python
fi
if [[ ! -e $work/AppIcon.icns || mac/icon.swift -nt $work/AppIcon.icns ]]; then
  swift mac/icon.swift $work/icon.png; mkdir -p $work/i.iconset
  for s in 16 32 128 256 512; do sips -z $s $s $work/icon.png --out $work/i.iconset/icon_${s}x$s.png >/dev/null
    sips -z $((s*2)) $((s*2)) $work/icon.png --out $work/i.iconset/icon_${s}x$s@2x.png >/dev/null; done
  iconutil -c icns $work/i.iconset -o $work/AppIcon.icns
fi
rm -rf $app; mkdir -p $app/Contents/MacOS $res/engine
swiftc -O -swift-version 5 -target arm64-apple-macos14.4 -parse-as-library mac/{App,Audio,Calls,CallsScreen,Knowledge,MyVoice,Driver,Engine,Ribbon,Ringer,Talk,Welcome,Settings}.swift -o $app/Contents/MacOS/Alapia
strip -x $app/Contents/MacOS/Alapia
cp mac/Info.plist $app/Contents/; cp $work/AppIcon.icns $res/
cp -Rc $work/python $res/python
cp engine/{main,voice,ear,store,languages,knowledge,brain}.py engine/catalog.json $res/engine/; cp -R engine/vad $res/engine/
cp -Rc vendor/llama $res/llama
driver/build.sh; cp -R $work/AlapiaAudio.driver $res/
$res/python/bin/python3 -m compileall -q $res/engine
# With the certificate from signing.sh, macOS keeps the app's permissions from one build to the next.
sign=~/.alapia-signing
if [[ -e $sign/identity ]]; then
  security unlock-keychain -p "$(<$sign/password)" $sign/alapia.keychain-db
  had=(${(Q)${(z)"$(security list-keychains -d user)"}})        # codesign only looks in listed keychains: list ours just for this
  trap 'security list-keychains -d user -s $had' EXIT
  security list-keychains -d user -s $had $sign/alapia.keychain-db
  codesign --force --deep --sign "$(<$sign/identity)" $app 2>/dev/null
  security list-keychains -d user -s $had; trap - EXIT
else codesign --force --deep --sign - $app 2>/dev/null; fi
codesign --verify --deep $app
rm -rf $final; mv $app $final; du -sh $final
