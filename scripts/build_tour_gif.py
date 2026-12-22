"""Builds docs/images/tour.gif, a short tour of the report pages for the README.

It uses the page captures in docs/images/ (one PNG per page, named after the page id) in the
report's page order, and shows each page for a few seconds. Refresh the captures first, so the
tour always matches the screenshots:

    powershell -ExecutionPolicy Bypass -File scripts/capture_pages.ps1
    pip install pillow
    python scripts/build_tour_gif.py

All frames share one palette, so the colors stay the same from page to page. The pages change
with a cut: a cross-fade (--steps 2 or more) looks smoother in motion, but the blended frames
mix the text of two pages and make the file several times larger (about 2 MB against 0.4 MB).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "powerbi/portugal-real-estate.Report/definition/pages/pages.json"
IMAGES = ROOT / "docs/images"


def page_order() -> list[str]:
    return json.loads(PAGES.read_text(encoding="utf-8-sig"))["pageOrder"]


def build(width: int, hold_ms: int, fade_ms: int, fade_steps: int, output: Path) -> Path:
    pages = []
    for page in page_order():
        path = IMAGES / f"{page}.png"
        if not path.exists():
            raise SystemExit(f"Missing {path}: run scripts/capture_pages.ps1 first.")
        image = Image.open(path).convert("RGB")
        height = round(image.height * width / image.width)
        pages.append(image.resize((width, height), Image.Resampling.LANCZOS))

    # Hold each page; with fade steps, blend into the next one (the last back to the first)
    frames, durations = [], []
    for i, page in enumerate(pages):
        frames.append(page)
        durations.append(hold_ms)
        following = pages[(i + 1) % len(pages)]
        for step in range(1, fade_steps + 1):
            frames.append(Image.blend(page, following, step / (fade_steps + 1)))
            durations.append(fade_ms // fade_steps)

    # One palette for every frame, taken from the pages themselves (not the blends)
    sheet = Image.new("RGB", (width, sum(p.height for p in pages)))
    top = 0
    for page in pages:
        sheet.paste(page, (0, top))
        top += page.height
    palette = sheet.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
    indexed = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]

    indexed[0].save(
        output,
        save_all=True,
        append_images=indexed[1:],
        duration=durations,
        loop=0,
        optimize=True,
        disposal=1,
    )
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--width", type=int, default=960, help="width in pixels")
    parser.add_argument("--hold", type=int, default=3000, help="ms on each page")
    parser.add_argument("--fade", type=int, default=400, help="ms of each cross-fade")
    parser.add_argument("--steps", type=int, default=0, help="frames in each cross-fade")
    parser.add_argument("--output", type=Path, default=IMAGES / "tour.gif")
    args = parser.parse_args()
    path = build(args.width, args.hold, args.fade, args.steps, args.output)
    print(f"{path}: {path.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
