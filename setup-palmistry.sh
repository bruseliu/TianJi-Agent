#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
dest=vendor/kanxiang
if (cd "$dest" && sha256sum --status -c ../../palmistry.sha256) 2>/dev/null; then
    exit 0
fi
mkdir -p "$dest"
stage=$(mktemp -d "$dest/.fetch-XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
git -C "$stage" init -q
git -C "$stage" fetch -q --depth=1 https://github.com/tenpai-ai/kanxiang.git 2a4973d4ca76db2e8669e710cdf779ac383b2b5c
git -C "$stage" checkout -q FETCH_HEAD -- LICENSE skills/tenpai-kanxiang/references/shouxiang.md skills/tenpai-kanxiang/references/mianxiang.md
manifest="$PWD/palmistry.sha256"
(cd "$stage" && sha256sum --status -c "$manifest")
mkdir -p "$dest/skills/tenpai-kanxiang/references"
cp -n "$stage/LICENSE" "$dest/"
cp -n "$stage/skills/tenpai-kanxiang/references/shouxiang.md" "$dest/skills/tenpai-kanxiang/references/"
cp -n "$stage/skills/tenpai-kanxiang/references/mianxiang.md" "$dest/skills/tenpai-kanxiang/references/"
(cd "$dest" && sha256sum -c "$manifest")
