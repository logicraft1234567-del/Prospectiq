"""Turn raw story clips into scroll-scrubbable files for the landing page.

Put your clips in tools/video/raw/ named story-1.mp4 ... story-6.mp4 (any resolution, 16:9 recommended), then run:
    python tools/video/prepare_clips.py
Output: static/video/story-N.mp4 (1280x720, keyframe every 6 frames so scrubbing is smooth, no audio)
        static/img/frames/first-story-N.jpg (the still "frame" shown before it plays) and frame-story-N.jpg (poster).
The landing page shows a story section automatically for every story-N.mp4 that exists. Requires ffmpeg on PATH."""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW, VID, IMG = Path(__file__).parent / "raw", ROOT / "static/video", ROOT / "static/img/frames"
VID.mkdir(parents=True, exist_ok=True); IMG.mkdir(parents=True, exist_ok=True)
clips = sorted(RAW.glob("story-*.*"))
if not clips:
    sys.exit("No clips found in tools/video/raw/. Name them story-1.mp4 ... story-6.mp4")
for src in clips:
    name = src.stem
    out = VID / f"{name}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,fps=24",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-g", "6", "-keyint_min", "6", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out)], check=True)
    for tag, t in (("first", "0.05"), ("frame", "2.5")):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", t, "-i", str(out), "-frames:v", "1", "-q:v", "3", str(IMG / f"{tag}-{name}.jpg")], check=True)
    print("ready:", out.name, f"{out.stat().st_size // 1024} KB")
