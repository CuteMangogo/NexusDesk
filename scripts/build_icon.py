"""Convert the 3D rendered squircle icon PNG into a clean transparent PNG + multi-size Windows .ico."""

from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

from PIL import Image, ImageFilter

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "desktop" / "assets"


def remove_outer_white_bg(img: Image.Image, threshold: int = 242) -> Image.Image:
    """Flood-fill outer near-white pixels from corners to transparent with smooth anti-aliased edge."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    px = rgba.load()

    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()

    def is_bg(r: int, g: int, b: int) -> bool:
        return r >= threshold and g >= threshold and b >= threshold and max(r, g, b) - min(r, g, b) < 18

    for x in range(w):
        for y in (0, h - 1):
            r, g, b, _ = px[x, y]
            if is_bg(r, g, b):
                visited[y * w + x] = 1
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            r, g, b, _ = px[x, y]
            if not visited[y * w + x] and is_bg(r, g, b):
                visited[y * w + x] = 1
                q.append((x, y))

    while q:
        x, y = q.popleft()
        px[x, y] = (255, 255, 255, 0)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not visited[idx]:
                    r, g, b, _ = px[nx, ny]
                    if is_bg(r, g, b):
                        visited[idx] = 1
                        q.append((nx, ny))

    # Trim tightly around non-transparent squircle & center with slight 6% breathing margin
    bbox = rgba.getbbox()
    if bbox:
        cropped = rgba.crop(bbox)
        cw, ch = cropped.size
        side = int(max(cw, ch) * 1.08)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(cropped, ((side - cw) // 2, (side - ch) // 2), cropped)
        rgba = canvas

    # Soften alpha edge 0.5px for crisp rendering at small taskbar sizes
    r, g, b, a = rgba.split()
    a = a.filter(ImageFilter.GaussianBlur(radius=0.6))
    return Image.merge("RGBA", (r, g, b, a))


def build_icons(source_png: Path) -> tuple[Path, Path]:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    src = Image.open(source_png)
    clean = remove_outer_white_bg(src)

    out_png = ASSETS_DIR / "nexus_desk_icon.png"
    out_ico = ASSETS_DIR / "nexus_desk.ico"

    clean.resize((512, 512), Image.Resampling.LANCZOS).save(out_png, format="PNG")
    clean.save(
        out_ico,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return out_png, out_ico


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/build_icon.py <source_png>")
        raise SystemExit(2)
    png_path, ico_path = build_icons(Path(sys.argv[1]))
    print(f"[OK] Saved PNG -> {png_path}")
    print(f"[OK] Saved ICO -> {ico_path}")
