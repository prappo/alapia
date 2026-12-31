#!/bin/zsh
# Makes a free certificate, once, so every build of Alapia looks like the same app to this Mac and keeps its permissions.
# It lives in its own keychain outside this folder and means nothing on other Macs. To undo: security delete-keychain on it, then delete the folder.
set -e; umask 077; d=~/.alapia-signing; k=$d/alapia.keychain-db
[[ -e $k ]] && { echo "Already set up."; exit; }
mkdir -p $d; t=$(mktemp -d); trap 'rm -rf $t' EXIT
/usr/bin/openssl rand -hex 24 > $d/password; p=$(<$d/password)
printf '[req]\ndistinguished_name=n\nx509_extensions=e\nprompt=no\n[n]\nCN=Alapia Local Signing\n[e]\nbasicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,codeSigning\n' > $t/c
/usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 7300 -config $t/c -keyout $t/key -out $t/cert 2>/dev/null
/usr/bin/openssl pkcs12 -export -inkey $t/key -in $t/cert -out $t/id.p12 -passout pass:$p
security create-keychain -p $p $k; security set-keychain-settings $k; security unlock-keychain -p $p $k
security import $t/id.p12 -f pkcs12 -k $k -P $p -T /usr/bin/codesign >/dev/null
security set-key-partition-list -S apple-tool:,apple: -s -k $p $k >/dev/null
/usr/bin/openssl x509 -in $t/cert -noout -fingerprint -sha1 | sed 's/.*=//; s/://g' > $d/identity
echo "Ready."
