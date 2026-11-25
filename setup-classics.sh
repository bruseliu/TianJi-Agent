#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
dest=vendor/pi-classics-kb
if (cd "$dest" && sha256sum --status -c ../../classics.sha256) 2>/dev/null; then
    exit 0
fi
mkdir -p "$dest"
stage=$(mktemp -d "$dest/.fetch-XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
git -C "$stage" init -q
git -C "$stage" fetch -q --depth=1 https://github.com/Zefyr1120/pi-classics-kb.git 7b0f5bb354c903a6de65b27fd8156de120a7ab2b
git -C "$stage" checkout -q FETCH_HEAD -- LICENSE '古籍/子平/子平真诠/[0-9][0-9]-*.md'
manifest="$PWD/classics.sha256"
(cd "$stage" && sha256sum --status -c "$manifest")
mkdir -p "$dest/古籍/子平/子平真诠"
cp -n "$stage/LICENSE" "$dest/"
cp -n "$stage/古籍/子平/子平真诠/"*.md "$dest/古籍/子平/子平真诠/"
(cd "$dest" && sha256sum -c "$manifest")
