#!/usr/bin/env bash
cd -- "$(dirname "$0")" || exit 1

# Run tshark -D to find the interface number, then edit and save the settings below.
exec python data_collection.py \
  --website YouTube \
  --browser edge \
  --interface 1 \
  --res_select false \
  --resolutions 720p \
  --store_dir "./new_captures" \
  --no_limit
