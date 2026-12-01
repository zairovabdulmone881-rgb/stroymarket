#!/bin/bash
# mux.sh frames_dir out.mp4
ffmpeg -loglevel error -y -framerate 30 -i "$1/f%04d.png" -i zvuk/mix.wav -map 0:v -map 1:a -c:v libx264 -crf 17 -preset medium -pix_fmt yuv420p -c:a aac -b:a 192k -ar 48000 -ac 2 -movflags +faststart -shortest "$2"
