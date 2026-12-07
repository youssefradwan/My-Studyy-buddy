#!/usr/bin/env python3
"""Slice, clean, and nearest-neighbor scale character sprites from image_1.png.

Removes the light blue / white checkerboard background using border flood-fill
plus enclosed sky-blue pocket removal so interior white pixels (shirt, coffee
mug, steam puffs, and the "GET TO WORK!" speech bubble) stay completely intact.
"""

from collections import deque
from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image

PROJECT_DIR = Path(__file__).resolve().parent
SOURCE_IMAGE = PROJECT_DIR / "image_1.png"
OUTPUT_DIR = PROJECT_DIR / "sprites"

# Consistent scale factor for 1080p desktop (~150px tall character, crisp pixel art)
SCALE_FACTOR = 0.65

# Bounding boxes (x0, y0, x1, y1) in 1024x764 image_1.png with margin for border flood-fill
SPRITE_BOXES = {
    "walk_0": (102, 122, 250, 372),
    "walk_1": (292, 122, 424, 372),
    "study_0": (622, 136, 882, 372),
    "break_0": (48, 422, 224, 720),   # Arms up + purple notes
    "break_1": (222, 412, 408, 720),  # Mid-air jump + sparkles
    "break_2": (428, 444, 608, 720),  # Sipping coffee + music notes
    "angry_0": (704, 408, 1004, 720), # Red-faced stomp + steam + ! + speech bubble
}


def _is_outer_bg(r: int, g: int, b: int) -> bool:
    """True for checkerboard white, pale sky-blue backdrop, and faint blue grid lines."""
    # Pure white / near-white tiles in the outer checkerboard
    if r >= 230 and g >= 235 and b >= 240:
        return True
    # Pale ice-blue checkerboard tiles and panel backdrops (approx RGB 185-235, 215-250, 235-255)
    if r >= 165 and g >= 205 and b >= 225 and (b - r) >= 8 and (g - r) >= 4:
        return True
    # Faint light-blue grid lines (slightly cooler/darker cyan-blue around 155-210, 195-235, 225-255)
    if r >= 148 and g >= 188 and b >= 218 and (b - r) >= 24 and (g - r) >= 14:
        return True
    return False


def _is_enclosed_sky_bg(r: int, g: int, b: int) -> bool:
    """Strict sky-blue backdrop detector for enclosed holes (under desk, between arms/legs).

    Never matches neutral white shirt/mug/bubble/steam pixels, and never matches
    the darker saturated royal-blue office chair (which has R < 110, G < 165).
    """
    return (
        r >= 165
        and g >= 208
        and b >= 232
        and (b - r) >= 24
        and (g - r) >= 15
    )


def _is_sky_halo(r: int, g: int, b: int) -> bool:
    """Detect 1px JPEG anti-aliased light-blue fringe adjacent to transparency."""
    # Light bluish fringe next to outlines (never dark outlines, never warm skin, never white)
    return (
        r >= 115
        and g >= 155
        and b >= 185
        and (b - r) >= 18
        and (g - r) >= 10
    )


def remove_background(
    crop: Image.Image,
    enclosed_sky_min_y_ratio: float = 0.0,
    clean_under_desk: bool = False,
) -> Image.Image:
    """Remove outer checkerboard and optional enclosed background pockets, returning RGBA."""
    rgba = np.array(crop.convert("RGBA"), dtype=np.uint8)
    h, w, _ = rgba.shape
    bg_mask = np.zeros((h, w), dtype=bool)
    visited = np.zeros((h, w), dtype=bool)

    q: deque[Tuple[int, int]] = deque()

    def try_seed(y: int, x: int) -> None:
        if visited[y, x]:
            return
        r, g, b = int(rgba[y, x, 0]), int(rgba[y, x, 1]), int(rgba[y, x, 2])
        if _is_outer_bg(r, g, b):
            visited[y, x] = True
            bg_mask[y, x] = True
            q.append((y, x))

    # Seed all 4 edges
    for x in range(w):
        try_seed(0, x)
        try_seed(h - 1, x)
    for y in range(h):
        try_seed(y, 0)
        try_seed(y, w - 1)

    # 4-connected BFS flood-fill from border
    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx]:
                r, g, b = int(rgba[ny, nx, 0]), int(rgba[ny, nx, 1]), int(rgba[ny, nx, 2])
                if _is_outer_bg(r, g, b):
                    visited[ny, nx] = True
                    bg_mask[ny, nx] = True
                    q.append((ny, nx))

    # Remove enclosed sky-blue pockets (e.g., under desk legs, arm loops, between shoes)
    # Starting at enclosed_sky_min_y_ratio protects pale-blue shading inside top steam puffs.
    sky_y_start = int(h * enclosed_sky_min_y_ratio)
    for y in range(sky_y_start, h):
        for x in range(w):
            if bg_mask[y, x]:
                continue
            r, g, b = int(rgba[y, x, 0]), int(rgba[y, x, 1]), int(rgba[y, x, 2])
            if _is_enclosed_sky_bg(r, g, b):
                pocket_q: deque[Tuple[int, int]] = deque([(y, x)])
                bg_mask[y, x] = True
                while pocket_q:
                    py, px = pocket_q.popleft()
                    for ny, nx in ((py - 1, px), (py + 1, px), (py, px - 1), (py, px + 1)):
                        if sky_y_start <= ny < h and 0 <= nx < w and not bg_mask[ny, nx]:
                            nr, ng, nb = (
                                int(rgba[ny, nx, 0]),
                                int(rgba[ny, nx, 1]),
                                int(rgba[ny, nx, 2]),
                            )
                            if _is_enclosed_sky_bg(nr, ng, nb):
                                bg_mask[ny, nx] = True
                                pocket_q.append((ny, nx))

    # For study_0: also clear enclosed white checkerboard tiles underneath the desk & chair
    # (strictly in y >= 62% of crop, well below his white shirt, stopping before dark shoes/legs)
    if clean_under_desk:
        y_start = int(h * 0.62)
        for y in range(y_start, h):
            for x in range(w):
                if bg_mask[y, x]:
                    continue
                r, g, b = int(rgba[y, x, 0]), int(rgba[y, x, 1]), int(rgba[y, x, 2])
                if _is_outer_bg(r, g, b):
                    # Keep only tiny white shoe soles (left of x < 55%, near very bottom)
                    # Desk leg void is right of x >= 35% and above shoe soles or large white patch
                    if x >= int(w * 0.56) or (y < int(h * 0.87)):
                        bg_mask[y, x] = True

    # Clean 1-pixel JPEG sky-blue fringe directly touching transparent pixels (2 gentle passes)
    for _ in range(2):
        # Find pixels adjacent to bg_mask
        padded = np.pad(bg_mask, 1, mode="constant", constant_values=True)
        adj = (
            padded[:-2, 1:-1]
            | padded[2:, 1:-1]
            | padded[1:-1, :-2]
            | padded[1:-1, 2:]
        )
        candidates = np.argwhere(adj & (~bg_mask))
        removed_any = False
        for cy, cx in candidates:
            r, g, b = int(rgba[cy, cx, 0]), int(rgba[cy, cx, 1]), int(rgba[cy, cx, 2])
            if _is_sky_halo(r, g, b) or (r >= 225 and g >= 232 and b >= 242 and (b - r) >= 8):
                bg_mask[cy, cx] = True
                removed_any = True
        if not removed_any:
            break

    # Remove tiny isolated 1-4px stray noise specks far from main body (e.g., JPEG dust)
    fg = ~bg_mask
    rgba[bg_mask, 3] = 0
    # Zero RGB on transparent pixels for clean compositing
    rgba[bg_mask, :3] = 0

    # Trim transparent bounding box with 2px safety padding
    ys, xs = np.where(fg)
    if len(ys) == 0:
        return Image.fromarray(rgba, mode="RGBA")
    y0 = max(0, int(ys.min()) - 2)
    y1 = min(h, int(ys.max()) + 3)
    x0 = max(0, int(xs.min()) - 2)
    x1 = min(w, int(xs.max()) + 3)
    return Image.fromarray(rgba[y0:y1, x0:x1], mode="RGBA")


def scale_nearest(img: Image.Image, factor: float = SCALE_FACTOR) -> Image.Image:
    """Scale sprite using crisp nearest-neighbor interpolation (Image.NEAREST)."""
    new_w = max(1, int(round(img.width * factor)))
    new_h = max(1, int(round(img.height * factor)))
    return img.resize((new_w, new_h), Image.NEAREST)


def make_blink_frame(walk_img: Image.Image) -> Image.Image:
    """Create a subtle closed-eye blink variant from the unscaled walk_0 sprite.

    Locates the white sclera / dark pupil pixels inside the glasses lens area
    and replaces them with warm skin + a horizontal dark-brown blink line.
    """
    arr = np.array(walk_img.copy(), dtype=np.uint8)
    h, w, _ = arr.shape
    # Glasses lenses lie roughly at y in [22%..32%], x in [38%..88%]
    y0, y1 = int(h * 0.22), int(h * 0.31)
    x0, x1 = int(w * 0.40), int(w * 0.88)
    region = arr[y0:y1, x0:x1]
    # Sample skin tone right below glasses
    skin_patch = arr[int(h * 0.32):int(h * 0.38), int(w * 0.45):int(w * 0.75)]
    skin_pixels = skin_patch[
        (skin_patch[:, :, 3] > 200)
        & (skin_patch[:, :, 0] > 160)
        & (skin_patch[:, :, 1] > 100)
        & (skin_patch[:, :, 2] < 130)
    ]
    if len(skin_pixels) == 0:
        return walk_img.copy()
    skin_rgb = np.median(skin_pixels[:, :3], axis=0).astype(np.uint8)

    # Identify bright eye-white (sclera) and teal/dark iris pixels inside lens region
    # while preserving the black glasses frame!
    r = region[:, :, 0].astype(np.int16)
    g = region[:, :, 1].astype(np.int16)
    b = region[:, :, 2].astype(np.int16)
    a = region[:, :, 3]
    eye_white = (a > 200) & (r > 185) & (g > 185) & (b > 185)
    # Also teal/greenish-gray iris pixels inside lenses
    eye_iris = (a > 200) & (g > r + 5) & (b > r) & (r < 170) & (g > 70)
    eye_mask = eye_white | eye_iris

    if eye_mask.any():
        ey, ex = np.where(eye_mask)
        mid_y = int(np.median(ey))
        region[eye_mask, :3] = skin_rgb
        # Draw crisp 3px-thick closed eyelid line across the eye pixels
        for dy in (-1, 0, 1):
            row = mid_y + dy
            if 0 <= row < region.shape[0]:
                cols = ex[np.abs(ey - mid_y) <= 4]
                for cx in np.unique(cols):
                    region[row, cx, :3] = (45, 28, 32)
        arr[y0:y1, x0:x1] = region
    return Image.fromarray(arr, mode="RGBA")


def make_study_typing_frame(study_img: Image.Image) -> Image.Image:
    """Create a subtle second studying frame with shifted thought/typing dots."""
    arr = np.array(study_img.copy(), dtype=np.uint8)
    h, w, _ = arr.shape
    # Thought dots sit in upper-right area above laptop: y in [10%..38%], x in [55%..95%]
    y0, y1 = int(h * 0.10), int(h * 0.42)
    x0, x1 = int(w * 0.54), int(w * 0.94)
    sub = arr[y0:y1, x0:x1].copy()
    # Shift dots up by 3px for subtle bobbing animation
    shifted = np.zeros_like(sub)
    shifted[:-3, :] = sub[3:, :]
    arr[y0:y1, x0:x1] = shifted
    return Image.fromarray(arr, mode="RGBA")


def make_angry_left_frame(angry_img: Image.Image) -> Image.Image:
    """Flip the angry character body to face left while keeping 'GET TO WORK!' readable!"""
    arr = np.array(angry_img.copy(), dtype=np.uint8)
    h, w, _ = arr.shape
    # In angry_0 (width ~278): the speech bubble sits on the right side (x > ~57% of width, y < ~55%)
    # Let's locate the speech bubble precisely via connected components in the upper-right!
    fg = arr[:, :, 3] > 128
    # Find where the speech bubble starts: scan columns from right to left in upper half
    # The speech bubble is a disconnected component on the right (x >= int(w * 0.54), y <= int(h * 0.56))
    bubble_mask = np.zeros((h, w), dtype=bool)
    # Seed from rightmost foreground pixel in upper half
    upper_fg = np.argwhere(fg[: int(h * 0.55), int(w * 0.60) :])
    if len(upper_fg) == 0:
        return angry_img.copy()
    sy, sx = upper_fg[0]
    sx += int(w * 0.60)
    q = deque([(int(sy), int(sx))])
    bubble_mask[sy, sx] = True
    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and fg[ny, nx] and not bubble_mask[ny, nx]:
                bubble_mask[ny, nx] = True
                q.append((ny, nx))

    # Extract bubble and body separately
    bubble_arr = np.zeros_like(arr)
    bubble_arr[bubble_mask] = arr[bubble_mask]
    body_arr = arr.copy()
    body_arr[bubble_mask] = 0

    # Flip body horizontally so he runs left, keep bubble upright on the right (or top-right)!
    body_flipped = Image.fromarray(body_arr, mode="RGBA").transpose(Image.FLIP_LEFT_RIGHT)
    bubble_img = Image.fromarray(bubble_arr, mode="RGBA")

    # Trim body_flipped and bubble_img and compose neatly side by side
    bb_body = body_flipped.getbbox()
    bb_bub = bubble_img.getbbox()
    if not bb_body or not bb_bub:
        return angry_img.copy()

    body_crop = body_flipped.crop(bb_body)
    bub_crop = bubble_img.crop(bb_bub)

    # Place bubble cleanly above-right of the left-facing stomping buddy
    out_w = max(body_crop.width + bub_crop.width - 28, angry_img.width)
    out_h = max(body_crop.height, angry_img.height)
    canvas = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    canvas.paste(body_crop, (0, out_h - body_crop.height), body_crop)
    bub_x = min(out_w - bub_crop.width, body_crop.width - 24)
    bub_y = max(0, int(out_h * 0.18))
    canvas.paste(bub_crop, (max(0, bub_x), bub_y), bub_crop)

    final_bb = canvas.getbbox()
    return canvas.crop(final_bb) if final_bb else canvas


def make_stomp_bounce(img: Image.Image, dy: int = 5) -> Image.Image:
    """Create a 2nd stomping frame shifted slightly upward with transparent pad."""
    canvas = Image.new("RGBA", (img.width, img.height + dy), (0, 0, 0, 0))
    canvas.paste(img, (0, 0), img)
    return canvas


def build_contact_sheet(sprites: dict[str, Image.Image], out_path: Path) -> None:
    """Render all extracted sprites on a dark magenta/charcoal checkerboard for visual QA."""
    cols = 4
    pad = 24
    cell_w = max(im.width for im in sprites.values()) + pad * 2
    cell_h = max(im.height for im in sprites.values()) + pad * 2 + 24
    rows = (len(sprites) + cols - 1) // cols

    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (35, 30, 45))
    # Draw checkerboard background so any missed light-blue/white background pixels pop out immediately
    arr = np.array(sheet)
    yy, xx = np.indices((sheet.height, sheet.width))
    chk = ((xx // 12) + (yy // 12)) % 2 == 0
    arr[chk] = (55, 42, 68)
    arr[~chk] = (38, 30, 50)
    sheet = Image.fromarray(arr)

    from PIL import ImageDraw
    draw = ImageDraw.Draw(sheet)

    for idx, (name, im) in enumerate(sprites.items()):
        r, c = divmod(idx, cols)
        cx = c * cell_w + (cell_w - im.width) // 2
        cy = r * cell_h + (cell_h - 24 - im.height) // 2
        sheet.paste(im, (cx, cy), im)
        draw.text((c * cell_w + 10, (r + 1) * cell_h - 20), f"{name} ({im.width}x{im.height})", fill=(240, 240, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "PNG")


def main() -> None:
    if not SOURCE_IMAGE.exists():
        raise FileNotFoundError(f"Source sprite sheet not found: {SOURCE_IMAGE}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sheet = Image.open(SOURCE_IMAGE).convert("RGBA")

    raw_sprites: dict[str, Image.Image] = {}
    for name, box in SPRITE_BOXES.items():
        crop = sheet.crop(box)
        cleaned = remove_background(
            crop,
            enclosed_sky_min_y_ratio=0.55 if name == "angry_0" else 0.0,
            clean_under_desk=(name == "study_0"),
        )
        raw_sprites[name] = cleaned

    # Derived animation frames (before nearest-neighbor scaling)
    raw_sprites["idle_0"] = raw_sprites["walk_0"].copy()
    raw_sprites["idle_blink"] = make_blink_frame(raw_sprites["walk_0"])
    raw_sprites["study_1"] = make_study_typing_frame(raw_sprites["study_0"])

    # Angry frames: right-facing (original) + stomp, and left-facing (body flipped, bubble readable!) + stomp
    angry_r0 = raw_sprites["angry_0"]
    angry_r1 = make_stomp_bounce(angry_r0, dy=6)
    angry_l0 = make_angry_left_frame(angry_r0)
    angry_l1 = make_stomp_bounce(angry_l0, dy=6)

    # Pad angry_r0 / angry_l0 at top by 6px so stomp bounce aligns feet at bottom cleanly
    angry_r0_pad = Image.new("RGBA", (angry_r0.width, angry_r0.height + 6), (0, 0, 0, 0))
    angry_r0_pad.paste(angry_r0, (0, 6), angry_r0)
    angry_l0_pad = Image.new("RGBA", (angry_l0.width, angry_l0.height + 6), (0, 0, 0, 0))
    angry_l0_pad.paste(angry_l0, (0, 6), angry_l0)

    final_raw = {
        "walk_0": raw_sprites["walk_0"],
        "walk_1": raw_sprites["walk_1"],
        "idle_0": raw_sprites["idle_0"],
        "idle_blink": raw_sprites["idle_blink"],
        "study_0": raw_sprites["study_0"],
        "study_1": raw_sprites["study_1"],
        "break_0": raw_sprites["break_0"],
        "break_1": raw_sprites["break_1"],
        "break_2": raw_sprites["break_2"],
        "angry_right_0": angry_r0_pad,
        "angry_right_1": angry_r1,
        "angry_left_0": angry_l0_pad,
        "angry_left_1": angry_l1,
    }

    scaled: dict[str, Image.Image] = {}
    for name, im in final_raw.items():
        s_im = scale_nearest(im, SCALE_FACTOR)
        scaled[name] = s_im
        s_im.save(OUTPUT_DIR / f"{name}.png", "PNG")
        print(f"Saved sprites/{name}.png  ({im.width}x{im.height} -> {s_im.width}x{s_im.height})")

    preview_path = Path(
        "/home/youssef/.gemini/antigravity/brain/46589dc1-3b0d-481d-a6cf-7b47e94f8269/scratch/sprite_preview.png"
    )
    build_contact_sheet(scaled, preview_path)
    print(f"Saved preview contact sheet: {preview_path}")


if __name__ == "__main__":
    main()
