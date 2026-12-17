"""Re-render the landing-page scene videos and posters (needs: pip install playwright && playwright install chromium; ffmpeg on PATH).
Usage: python tools/cinematic/render.py [hero icp discover agents evidence outreach]
Output: tools/cinematic/out/*.mp4 and frame-*.jpg / first-*.jpg. Copy them to static/video and static/img/frames."""
import os, shutil, subprocess, sys
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
FPS = 24
DUR = {"hero": 8, "icp": 6, "discover": 6, "agents": 7, "evidence": 6, "outreach": 6}
POSTER = {"hero": 40, "icp": 125, "discover": 110, "agents": 125, "evidence": 91, "outreach": 130}
out = HERE / "out"; out.mkdir(exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(args=["--allow-file-access-from-files"])
    for n in (sys.argv[1:] or list(DUR)):
        w, h = (1600, 900) if n == "hero" else (1280, 720)
        pg = b.new_page(viewport={"width": w, "height": h}); pg.goto((HERE / "scenes.html").as_uri() + f"?scene={n}"); pg.wait_for_timeout(600)
        tmp = HERE / f"_frames_{n}"; shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
        for i in range(DUR[n] * FPS):
            pg.evaluate(f"setT({i / FPS})"); pg.screenshot(path=str(tmp / f"{i:04d}.jpg"), type="jpeg", quality=92)
        pg.evaluate(f"setT({POSTER[n] / FPS})"); pg.screenshot(path=str(out / f"frame-{n}.jpg"), type="jpeg", quality=84)
        pg.evaluate("setT(0)"); pg.screenshot(path=str(out / f"first-{n}.jpg"), type="jpeg", quality=84)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "%04d.jpg"), "-c:v", "libx264", "-preset", "slow",
                        "-crf", "27", "-g", "6", "-keyint_min", "6", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(out / f"{n}.mp4")], check=True)
        shutil.rmtree(tmp); print("rendered", n); pg.close()
    b.close()
