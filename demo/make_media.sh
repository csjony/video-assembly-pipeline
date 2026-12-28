#!/bin/sh
# Makes the demo's source media with FFmpeg (and espeak-ng for the voice-overs, if installed),
# so the demo needs no downloaded footage. Usage: sh demo/make_media.sh demo/media
set -e
out=${1:-demo/media}
mkdir -p "$out"
q="-hide_banner -loglevel error -y"
# Moving light over a dark grid as "footage", 12 seconds, in the demo's colours.
ffmpeg $q -f lavfi -i "gradients=s=1280x720:r=30:d=12:c0=0x0f2a22:c1=0x2f6f5e:c2=0xe8b04a:c3=0x1e3a5f:n=4:speed=0.02,drawgrid=w=80:h=80:t=1:c=white@0.08" -c:v libx264 -pix_fmt yuv420p "$out/footage.mp4"
# A second clip: Conway's game of life in two colours, 8 seconds, 4:3 so the fit shows.
ffmpeg $q -f lavfi -i "life=s=320x240:mold=10:r=30:ratio=0.12:death_color=#1f3b2d:life_color=#e8b04a,scale=960:720:flags=neighbor" -t 8 -c:v libx264 -pix_fmt yuv420p "$out/cells.mp4"
# A still image: a soft gradient with a grid, to show the slow zoom.
ffmpeg $q -f lavfi -i "gradients=size=1600x900:c0=0x1f3b2d:c1=0xe8b04a:x0=0:y0=0:x1=1600:y1=900:duration=1,drawgrid=w=100:h=100:t=2:c=white@0.25" -frames:v 1 "$out/still.png"
# Background music: two soft chords that alternate, 30 seconds.
ffmpeg $q -f lavfi -i "aevalsrc='0.08*sin(2*PI*220*t)+0.06*sin(2*PI*277*t)+0.05*sin(2*PI*330*t)*(1+sin(2*PI*0.25*t))/2':s=44100:d=30" -c:a libmp3lame "$out/music.mp3"
say() { # text file
  if command -v espeak-ng >/dev/null 2>&1; then espeak-ng -v en-gb -s 150 -w "$2" "$1"
  else ffmpeg $q -f lavfi -i "sine=frequency=440:duration=3" "$2"; fi
}
say "Every scene is scaled, padded and joined in one FFmpeg run." "$out/vo-01.wav"
say "Stills get a slow zoom, so they never look frozen." "$out/vo-02.wav"
say "The music dips under the voice, and the mix is normalised for loudness." "$out/vo-03.wav"
