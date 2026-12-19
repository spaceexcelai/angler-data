#!/bin/bash
# Candidate photos for the home screen, all under the Unsplash License (free for commercial use).
set -u
mkdir -p out
while read -r id name; do
  [ -z "$id" ] && continue
  curl -sSL --max-time 90 -o "raw.jpg" "https://unsplash.com/photos/$id/download?force=true" || { echo "fail $id"; continue; }
  file raw.jpg | grep -qi image || { echo "notimg $id"; continue; }
  convert raw.jpg -auto-orient -resize '1400x>' -strip -quality 80 "out/$name.jpg"
  convert raw.jpg -auto-orient -resize '360x>' -strip -quality 70 "out/thumb-$name.jpg"
  echo "ok $id $name $(identify -format '%wx%h' raw.jpg)"
done < tools/hero/ids.txt
ls -la out
