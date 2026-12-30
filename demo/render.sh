#!/bin/sh
# Renders the demo film both ways and gathers the page. Usage: sh demo/render.sh <out dir>
# The voice-overs come from demo/voice.py; the rest of the media is in demo/media.
set -e
out=${1:-site}
font=demo/fonts/Sora-SemiBold.ttf
mkdir -p "$out/frames"
assemble demo/storyboard.json -o "$out/demo.mp4" --font $font --chapters "$out/chapters.txt" --report "$out/report.json" &
wide=$!
assemble demo/storyboard.json -o "$out/vertical.mp4" --font $font --size 720x1280 --fit blur
wait $wide
assemble demo/storyboard.json -o demo.mp4 --font $font --dry-run | sed "s#$PWD/##g" > "$out/command.txt"
still() { ffmpeg -hide_banner -loglevel error -y -ss "$2" -i "$1" -frames:v 1 -vf "scale=$3" "$4" < /dev/null; }
still "$out/demo.mp4" 4.6 1280:-1 "$out/poster.jpg"
still "$out/vertical.mp4" 4.6 540:-1 "$out/vertical.jpg"
# One frame from the middle of each scene, for the timeline.
python3 -c "import json,sys; [print(s['index'], s['start'] + s['duration'] * 0.45) for s in json.load(open(sys.argv[1]))['scenes']]" "$out/report.json" |
  while read -r i t; do still "$out/demo.mp4" "$t" 220:-1 "$out/frames/$i.jpg"; done
cp -r demo/index.html demo/app.js demo/studio.css demo/storyboard.json "$out/"
mkdir -p "$out/fonts" && cp demo/fonts/*.woff2 "$out/fonts/"
