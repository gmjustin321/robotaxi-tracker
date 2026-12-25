#!/bin/sh
# Downloads the two public model files the collector needs (too big for GitHub) and checks they're the exact files used.
#   YOLO11s (car detector):  Ultralytics release v8.3.0, AGPL-3.0
#   CLIP ViT-B/32 LAION-2B:  laion/CLIP-ViT-B-32-laion2B-s34B-b79K on Hugging Face, MIT
# Run from the project folder: sh docker/download_models.sh
set -e
mkdir -p weights
get() {  # url, file, sha256
  [ -f "$2" ] && echo "$3  $2" | sha256sum -c --status && { echo "ok  $2 (already here)"; return; }
  echo "downloading $2 ..."; curl -fL --retry 3 -o "$2.part" "$1" && mv "$2.part" "$2"
  echo "$3  $2" | sha256sum -c
}
get https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11s.pt yolo11s.pt 85a76fe86dd8afe384648546b56a7a78580c7cb7b404fc595f97969322d502d5
get https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K/resolve/main/open_clip_pytorch_model.bin weights/clip_vitb32_laion2b.bin 1bd3c7172de5b207ceac554f5ab5266166f3b9baccc9af5989bc801016d080ad
