# Synthetic media fixtures

These files contain no research data. `image.png` is an orange 16×16 raster.
`animation.gif` contains orange/blue/green 16×16 frames with durations
80/120/160 ms and infinite looping, saved with Pillow. `rollout.mp4` is three
orange 16×16 frames, generated with:

```sh
ffmpeg -f lavfi -i color=c=orange:s=16x16:r=3 -frames:v 3 \
  -c:v libx264 -pix_fmt yuv420p -movflags +faststart rollout.mp4
```

Ingestion probes append a valid MP4 `free` box to exercise streaming files
larger than the old 5 MiB image limit. The original bytes, frame durations,
container and codec are preserved; the receiver does not transcode.
