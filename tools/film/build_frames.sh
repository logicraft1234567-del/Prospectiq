#!/bin/sh
# Rebuilds static/film/*.webp from the clips in tools/film/raw (needs ffmpeg). Run from the project root.
# If the frame count changes, update TOTAL in static/js/film.js.
rm -f static/film/*.webp
ffmpeg -loglevel error -i tools/film/raw/1-meet.mp4 -i tools/film/raw/2-find.mp4 -i tools/film/raw/3-verify.mp4 \
  -filter_complex "[0:v][1:v][2:v]concat=n=3:v=1,scale=1280:720" -c:v libwebp -quality 62 -f image2 static/film/%03d.webp
