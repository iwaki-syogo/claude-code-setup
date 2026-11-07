#!/usr/bin/env bash
# new_project.sh - start a new make-anime film project from this kit.
#
#   new_project.sh <slug>
#
# Creates ~/videos/<slug>/ with the standard folders and a copy of the kit code
# (lib/ tools/ shots/ audio/scripts/ - *.py only). Refuses if the folder already exists.
# It does NOT create a virtualenv and does NOT run pip: check the packages yourself first,
# then run the printed commands as a separate, visible step.
# No network access.
#
# Optional environment:
#   MAKE_ANIME_VIDEOS_DIR   parent folder of new projects (default: ~/videos, created if missing)
set -euo pipefail

usage() {
    echo "usage: $(basename "$0") <slug>    (letters, digits, '-' and '_', e.g. moss-robot-2)" >&2
}

if [ "$#" -ne 1 ]; then
    usage
    exit 64
fi
slug="$1"
if [ "$slug" = "-h" ] || [ "$slug" = "--help" ]; then
    usage
    exit 0
fi
if ! [[ "$slug" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]]; then
    echo "error: slug '$slug' is not allowed" >&2
    usage
    exit 64
fi

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE="${MAKE_ANIME_VIDEOS_DIR:-$HOME/videos}"
DEST="$BASE/$slug"
PINS="numpy==2.5.4 scipy==1.18.1 pillow==13.0.0 opencv-python-headless==5.0.0.93"

mkdir -p "$BASE"
if [ -e "$DEST" ] || [ -L "$DEST" ]; then
    echo "error: already exists, nothing was changed: $DEST" >&2
    exit 1
fi
for d in lib lib/sets tools shots audio/scripts; do
    if [ ! -d "$KIT/$d" ]; then
        echo "error: the kit is incomplete ($KIT/$d is missing)" >&2
        exit 1
    fi
done

# --- folders (mkdir without -p first: fails if the folder appeared in the meantime)
mkdir "$DEST"
for d in lib tools shots audio/scripts audio/sfx audio/amb cache/bg renders review research assets out tmp; do
    mkdir -p "$DEST/$d"
done

# --- code (same relative layout, so the imports keep working)
n=0
while IFS= read -r -d '' f; do
    mkdir -p "$DEST/$(dirname "$f")"
    cp -p "$KIT/$f" "$DEST/$f"
    n=$((n + 1))
done < <(cd "$KIT" && find lib tools shots audio/scripts -type f -name '*.py' -not -path '*/__pycache__/*' -print0)

# (every variable is written ${...}: bash 3.2 reads the first byte of a following multibyte character as part of the name)
echo "作りました: ${DEST}（コード ${n} 個。venv は作っていません・pip も実行していません）"
echo
echo "Python の環境（Python 3.12 で確かめた版）"
echo "  パッケージの出どころ・依存・インストール時のスクリプトを確かめてから、別のコマンドとして実行する:"
echo "       cd \"${DEST}\""
echo "       python3.12 -m venv .venv"
echo "       ./.venv/bin/python -m pip install ${PINS}"
echo "  前の作品の .venv を使い回してもよい。ffmpeg（9 で確認）が PATH にあること。"
echo
echo "次にやること（この順で）"
echo "  1. BIBLE.md（作品の正本: 物語・絵の基準・色の台本・ショット表・技術）を書く"
echo "  2. キャラクター: lib/robot.py を作品のキャラに描き替え、tools/robot_sheet.py で設定画を見て直す"
echo "  3. 背景: lib/sets/<舞台>.py と tools/bg_<舞台>.py を書き、cache/bg/<舞台>/ に描きためる"
echo "  4. 試作ショットを 1 本、本番の質で通す（shots/<ID>.py -> renders/<ID>.mp4・review/<ID>_sheet.png）"
echo "  5. 残りのショット"
echo "  6. 音: tools/sfx_synth.py・audio/scripts/make_library.py（audio/sfx/index.json を作る）・music_edit.py・tools/mix_audio.py"
echo "  7. つなぎ: tools/assemble.py --draft で仮つなぎ -> tools/assemble.py（書き出しは out/${slug}.mp4）"
echo
echo "shots/・lib/sets/・tools/bg_*.py と、tools/assemble.py・tools/mix_audio.py の表（SHOTS など）は元の作品の例です。"
echo "説明: ${KIT}/README.md"
