"""2.5D Live-VFX animation engine for cosmic & Hindu mythology 9:16 Reels.

Renders true animated layers per frame (no flat Ken Burns slideshow):
- Organic drifting/zooming camera with smooth easing & scene-entry impact punch
- Counter-rotating glowing sacred mandala / cosmic chakra geometry (with soft bloom)
- Sweeping volumetric god-rays & pulsing divine core aura
- Multi-layer drifting stars, rising fire embers, golden stardust & bokeh orbs
- Category-tailored color palettes (cosmic, gods, garud_puran, ramayan, mahabharat, vikram_betal)
- Scene-transition golden light flare & live animated retention progress bar
"""

from __future__ import annotations

import math
import random
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


@dataclass(frozen=True)
class Theme:
    dark: tuple[int, int, int]
    mid: tuple[int, int, int]
    accent: tuple[int, int, int]
    gold: tuple[int, int, int]
    ember: tuple[int, int, int]
    badge_label: str


THEMES: dict[str, Theme] = {
    "cosmic": Theme(
        dark=(6, 8, 28),
        mid=(42, 20, 92),
        accent=(56, 178, 255),
        gold=(255, 204, 86),
        ember=(120, 210, 255),
        badge_label="BRAHMAND RAHASYA",
    ),
    "gods": Theme(
        dark=(12, 8, 30),
        mid=(96, 32, 24),
        accent=(255, 136, 44),
        gold=(255, 214, 92),
        ember=(255, 164, 62),
        badge_label="DIVINE LEGENDS",
    ),
    "garud_puran": Theme(
        dark=(10, 4, 18),
        mid=(92, 16, 34),
        accent=(230, 82, 34),
        gold=(255, 188, 72),
        ember=(255, 118, 42),
        badge_label="GARUD PURAN",
    ),
    "ramayan": Theme(
        dark=(16, 8, 20),
        mid=(124, 46, 16),
        accent=(255, 148, 32),
        gold=(255, 218, 96),
        ember=(255, 170, 58),
        badge_label="RAMAYAN",
    ),
    "mahabharat": Theme(
        dark=(8, 10, 26),
        mid=(104, 24, 30),
        accent=(240, 108, 36),
        gold=(255, 200, 74),
        ember=(255, 132, 48),
        badge_label="MAHABHARAT",
    ),
    "vikram_betal": Theme(
        dark=(5, 10, 22),
        mid=(20, 56, 84),
        accent=(92, 216, 204),
        gold=(248, 206, 104),
        ember=(146, 232, 214),
        badge_label="VIKRAM BETAL",
    ),
}


def _make_glow_sprite(radius: int, color: tuple[int, int, int], core_alpha: int = 255) -> np.ndarray:
    """Create a soft radial glowing particle sprite as float32 RGBA (0..1 alpha)."""
    size = radius * 2 + 1
    yy, xx = np.mgrid[0:size, 0:size] - radius
    dist = np.sqrt(xx * xx + yy * yy) / max(1.0, float(radius))
    falloff = np.clip(1.0 - dist, 0.0, 1.0)
    alpha = (falloff**2.1) * (core_alpha / 255.0)
    core = np.clip(1.0 - dist * 2.4, 0.0, 1.0)
    rgb = np.zeros((size, size, 3), dtype=np.float32)
    for c in range(3):
        # Hot white core blending into tinted outer glow
        rgb[:, :, c] = np.clip(color[c] * (1.0 - 0.65 * core) + 255.0 * (0.65 * core), 0, 255)
    out = np.zeros((size, size, 4), dtype=np.float32)
    out[:, :, :3] = rgb
    out[:, :, 3] = alpha
    return out


def _blend_sprite(canvas: np.ndarray, sprite: np.ndarray, cx: float, cy: float, opacity: float) -> None:
    """Additive-screen glow blend of a small RGBA sprite onto uint8/float32 RGB canvas."""
    if opacity <= 0.01:
        return
    h, w = canvas.shape[:2]
    sh, sw = sprite.shape[:2]
    x0 = int(round(cx - sw / 2))
    y0 = int(round(cy - sh / 2))
    x1 = x0 + sw
    y1 = y0 + sh
    if x1 <= 0 or y1 <= 0 or x0 >= w or y0 >= h:
        return
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w, x1), min(h, y1)
    sx0, sy0 = cx0 - x0, cy0 - y0
    sx1, sy1 = sx0 + (cx1 - cx0), sy0 + (cy1 - cy0)

    a = (sprite[sy0:sy1, sx0:sx1, 3:4] * opacity)
    s_rgb = sprite[sy0:sy1, sx0:sx1, :3]
    dst = canvas[cy0:cy1, cx0:cx1]
    # Additive glow clamped cleanly for fiery/cosmic luminance
    np.clip(dst + s_rgb * a, 0.0, 255.0, out=dst)


def _blend_rgba_patch(canvas: np.ndarray, patch_rgba: Image.Image, cx: int, cy: int, opacity: float) -> None:
    """Screen/additive composite a Pillow RGBA layer centered at (cx, cy)."""
    if opacity <= 0.01:
        return
    arr = np.asarray(patch_rgba, dtype=np.float32)
    h, w = canvas.shape[:2]
    ph, pw = arr.shape[:2]
    x0 = cx - pw // 2
    y0 = cy - ph // 2
    x1, y1 = x0 + pw, y0 + ph
    if x1 <= 0 or y1 <= 0 or x0 >= w or y0 >= h:
        return
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w, x1), min(h, y1)
    px0, py0 = cx0 - x0, cy0 - y0
    px1, py1 = px0 + (cx1 - cx0), py0 + (cy1 - cy0)

    a = (arr[py0:py1, px0:px1, 3:4] / 255.0) * opacity
    s_rgb = arr[py0:py1, px0:px1, :3]
    dst = canvas[cy0:cy1, cx0:cx1]
    np.clip(dst + s_rgb * a, 0.0, 255.0, out=dst)


def _create_mandala_ring(size: int, gold: tuple[int, int, int], accent: tuple[int, int, int], outer: bool) -> Image.Image:
    """Pre-render a crisp glowing sacred geometry / chakra ring (rotatable)."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    c = size // 2
    if outer:
        radii = [(int(size * 0.44), 3, 210), (int(size * 0.39), 2, 165), (int(size * 0.34), 4, 235)]
        for r, w_px, a in radii:
            d.ellipse((c - r, c - r, c + r, c + r), outline=(*gold, a), width=w_px)
        petals = 16
        r_in = size * 0.34
        r_mid = size * 0.415
        r_out = size * 0.475
        for i in range(petals):
            ang = (2 * math.pi * i) / petals
            ang_l = ang - math.pi / (petals * 1.4)
            ang_r = ang + math.pi / (petals * 1.4)
            pts = [
                (c + math.cos(ang_l) * r_in, c + math.sin(ang_l) * r_in),
                (c + math.cos(ang) * r_out, c + math.sin(ang) * r_out),
                (c + math.cos(ang_r) * r_in, c + math.sin(ang_r) * r_in),
            ]
            d.polygon(pts, outline=(*gold, 195), width=2)
            # Orbiting star beads on outer ring
            bx = c + math.cos(ang + math.pi / petals) * r_mid
            by = c + math.sin(ang + math.pi / petals) * r_mid
            br = 6 if i % 2 == 0 else 4
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=(*accent, 230))
    else:
        # Inner counter-rotating Sri-inspired star polygon & lotus ring
        r_ring = int(size * 0.28)
        d.ellipse((c - r_ring, c - r_ring, c + r_ring, c + r_ring), outline=(*gold, 225), width=3)
        for offset in (0.0, math.pi / 6.0):
            pts = []
            for k in range(3):
                ang = offset + (2 * math.pi * k) / 3.0
                pts.append((c + math.cos(ang) * size * 0.27, c + math.sin(ang) * size * 0.27))
            d.polygon(pts, outline=(*gold, 235), width=3)
        # Inner sacred octagon + glowing nodes
        r_small = int(size * 0.16)
        d.ellipse((c - r_small, c - r_small, c + r_small, c + r_small), outline=(*accent, 220), width=3)
        for k in range(12):
            ang = (2 * math.pi * k) / 12.0
            x1, y1 = c + math.cos(ang) * r_small, c + math.sin(ang) * r_small
            x2, y2 = c + math.cos(ang) * (r_ring * 0.96), c + math.sin(ang) * (r_ring * 0.96)
            d.line([(x1, y1), (x2, y2)], fill=(*gold, 175), width=2)

    glow = img.filter(ImageFilter.GaussianBlur(radius=9))
    combined = Image.alpha_composite(glow, img)
    return combined


def _create_god_rays(size: int, gold: tuple[int, int, int], accent: tuple[int, int, int]) -> Image.Image:
    """Pre-render soft radial volumetric god-ray light beams."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    c = size // 2
    num_rays = 14
    for i in range(num_rays):
        ang = (2 * math.pi * i) / num_rays
        half = math.radians(4.5 if i % 2 == 0 else 2.8)
        col = (*gold, 42) if i % 2 == 0 else (*accent, 28)
        r = size * 0.56
        pts = [
            (c, c),
            (c + math.cos(ang - half) * r, c + math.sin(ang - half) * r),
            (c + math.cos(ang + half) * r, c + math.sin(ang + half) * r),
        ]
        d.polygon(pts, fill=col)
    return img.filter(ImageFilter.GaussianBlur(radius=22))


def _create_core_orb(size: int, gold: tuple[int, int, int], accent: tuple[int, int, int]) -> Image.Image:
    """Pre-render glowing celestial sun/aura core."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    c = size // 2
    layers = [
        (size * 0.44, (*accent, 42)),
        (size * 0.30, (*gold, 78)),
        (size * 0.17, (*gold, 145)),
        (size * 0.085, (255, 250, 224, 235)),
    ]
    for r, col in layers:
        d.ellipse((c - r, c - r, c + r, c + r), fill=col)
    return img.filter(ImageFilter.GaussianBlur(radius=18))


def _create_vignette_mask(width: int, height: int) -> np.ndarray:
    """Return float32 multiplier (H, W, 1) darkening top/bottom for crisp caption contrast."""
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    # Soft top shade + deeper lower third shade where karaoke subtitles sit
    top = np.clip((0.18 - yy) / 0.18, 0.0, 1.0) ** 1.5 * 0.42
    bot = np.clip((yy - 0.52) / 0.48, 0.0, 1.0) ** 1.35 * 0.72
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    radial = np.clip((np.abs(xx) - 0.45) / 0.55, 0.0, 1.0) ** 1.6 * 0.25
    shade = np.clip(1.0 - np.maximum(top, bot) - radial, 0.22, 1.0)
    return shade[:, :, None]


def _create_rich_backdrop(
    base_image_path: Path | None,
    width: int,
    height: int,
    theme: Theme,
    seed: int,
    is_procedural: bool,
) -> np.ndarray:
    """Create slightly oversampled backdrop (1.16x) for smooth organic parallax drift."""
    ov_w = int(width * 1.16)
    ov_h = int(height * 1.16)

    if base_image_path and base_image_path.exists() and not is_procedural:
        img = Image.open(base_image_path).convert("RGB")
        # Aspect-fill resize to oversampled canvas
        scale = max(ov_w / img.width, ov_h / img.height)
        nw, nh = int(round(img.width * scale)), int(round(img.height * scale))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - ov_w) // 2
        top = (nh - ov_h) // 2
        img = img.crop((left, top, left + ov_w, top + ov_h))
        return np.asarray(img, dtype=np.float32)

    rng = random.Random(seed)
    yy = np.linspace(0.0, 1.0, ov_h, dtype=np.float32)[:, None]
    curve = np.clip(np.sin(yy * math.pi), 0.0, 1.0) ** 1.15
    bg = np.zeros((ov_h, ov_w, 3), dtype=np.float32)
    for c in range(3):
        bg[:, :, c] = theme.dark[c] + (theme.mid[c] - theme.dark[c]) * curve

    img = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    neb = Image.new("RGBA", (ov_w, ov_h), (0, 0, 0, 0))
    nd = ImageDraw.Draw(neb)
    cx = ov_w // 2 + rng.randint(-150, 150)
    cy = int(ov_h * 0.39) + rng.randint(-120, 120)
    for _ in range(5):
        ox = cx + rng.randint(-280, 280)
        oy = cy + rng.randint(-220, 280)
        rx = rng.randint(240, 480)
        ry = rng.randint(200, 460)
        col = rng.choice([theme.mid, theme.accent, theme.gold])
        nd.ellipse((ox - rx, oy - ry, ox + rx, oy + ry), fill=(col[0], col[1], col[2], rng.randint(36, 72)))
    neb = neb.filter(ImageFilter.GaussianBlur(radius=95))
    img = Image.alpha_composite(img, neb)

    # Distant static star layer baked into backdrop
    sd = ImageDraw.Draw(img, "RGBA")
    for _ in range(380):
        x = rng.randint(0, ov_w - 1)
        y = rng.randint(0, ov_h - 1)
        r = rng.choice([1, 1, 1, 2, 2])
        a = rng.randint(75, 220)
        sd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 248, 225, a))

    # Mystical temple / mountain horizon silhouette in lower portion for depth
    sil = Image.new("RGBA", (ov_w, ov_h), (0, 0, 0, 0))
    sild = ImageDraw.Draw(sil)
    base_y = int(ov_h * 0.78)
    pts = [(0, ov_h)]
    steps = 16
    for i in range(steps + 1):
        px = int((ov_w * i) / steps)
        # Central valley dipping slightly around hero aura, rising on flanks
        edge_bias = abs((i / steps) - 0.5) * 2.0
        py = base_y - int(edge_bias * rng.randint(90, 210)) + rng.randint(-45, 35)
        pts.append((px, py))
    pts.append((ov_w, ov_h))
    sild.polygon(pts, fill=(theme.dark[0] // 2, theme.dark[1] // 2, theme.dark[2] // 2, 220))
    # Subtle golden rim glow along horizon
    sild.line(pts[1:-1], fill=(*theme.gold, 55), width=3)
    sil = sil.filter(ImageFilter.GaussianBlur(radius=2))
    img = Image.alpha_composite(img, sil)

    return np.asarray(img.convert("RGB"), dtype=np.float32)


def _init_particles(count: int, width: int, height: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    particles: list[dict] = []
    for _ in range(count):
        kind = rng.choices(["star", "ember", "gold_dust", "bokeh"], weights=[0.30, 0.32, 0.28, 0.10])[0]
        particles.append(
            {
                "kind": kind,
                "x": rng.uniform(0, width),
                "y": rng.uniform(0, height),
                "vy": rng.uniform(-110, -28) if kind in {"ember", "gold_dust"} else rng.uniform(-22, -6),
                "vx_amp": rng.uniform(12, 48),
                "freq": rng.uniform(0.7, 2.4),
                "phase": rng.uniform(0, math.pi * 2),
                "twinkle_freq": rng.uniform(1.8, 5.2),
                "base_alpha": rng.uniform(0.35, 0.95) if kind != "bokeh" else rng.uniform(0.14, 0.32),
            }
        )
    return particles


def render_animated_scene_clip(
    *,
    image_path: Path | None,
    is_procedural: bool,
    category: str,
    motion: str,
    duration: float,
    start_offset: float,
    total_duration: float,
    out_clip: Path,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    seed: int = 42,
) -> Path:
    """Stream real 2.5D animated 30fps frames directly into FFmpeg H.264 encoder."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    theme = THEMES.get(category, THEMES["cosmic"])
    frames = max(15, int(round(duration * fps)))

    # Compose animated VFX at half-res (540x960) for ~5x CPU speedup, then upscale cleanly
    # to full 1080x1920 in FFmpeg; Hindi karaoke ASS captions burn in later at native 1080x1920!
    rw, rh = max(360, (width // 2) & ~1), max(640, (height // 2) & ~1)

    # Pre-build reusable high-quality RGBA VFX layers
    backdrop = _create_rich_backdrop(image_path, rw, rh, theme, seed, is_procedural)
    ov_h, ov_w = backdrop.shape[:2]
    vignette = _create_vignette_mask(rw, rh)

    mandala_outer = _create_mandala_ring(int(rw * 0.72), theme.gold, theme.accent, outer=True)
    mandala_inner = _create_mandala_ring(int(rw * 0.72), theme.gold, theme.accent, outer=False)
    god_rays = _create_god_rays(int(rw * 0.96), theme.gold, theme.accent)
    core_orb = _create_core_orb(int(rw * 0.42), theme.gold, theme.accent)

    # Particle glow sprites
    sprites = {
        "star": _make_glow_sprite(2, (255, 250, 232), 255),
        "gold_dust": _make_glow_sprite(4, theme.gold, 240),
        "ember": _make_glow_sprite(5, theme.ember, 255),
        "bokeh": _make_glow_sprite(15, theme.gold, 150),
    }
    particles = _init_particles(82, rw, rh, seed + 91)

    # Layer opacity tuned cleanly over real AI images so character faces stay crisp (no lines over faces)
    mandala_alpha = 0.86 if is_procedural else 0.0
    rays_alpha = 0.85 if is_procedural else 0.30
    orb_alpha = 0.92 if is_procedural else 0.22
    center_y = int(rh * 0.385)
    center_x = rw // 2

    # Open FFmpeg rawvideo pipe (upscales VFX cleanly to target 1080x1920)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{rw}x{rh}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-vf",
        f"scale={width}:{height}:flags=bicubic",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-an",
        str(out_clip),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    max_dx = max(1, (ov_w - rw) // 2)
    max_dy = max(1, (ov_h - rh) // 2)

    try:
        for i in range(frames):
            t = i / fps
            p = i / max(1, frames - 1)
            global_p = min(1.0, (start_offset + t) / max(0.1, total_duration))

            # 1. Smooth eased camera drift + gentle breathing + scene-entry impact punch
            ease = 0.5 - 0.5 * math.cos(p * math.pi)
            impact = math.exp(-t * 6.5) * 9.0
            if motion == "zoom_out":
                scale_shift = (1.0 - ease) * 0.92
                dx = math.sin(t * 0.45 + seed) * max_dx * 0.28
                dy = (0.5 - ease) * max_dy * 0.35
            elif motion == "pan_up":
                scale_shift = 0.45
                dx = math.sin(t * 0.4 + seed) * max_dx * 0.30
                dy = (1.0 - ease) * max_dy * 0.72 - max_dy * 0.36
            elif motion == "pan_down":
                scale_shift = 0.45
                dx = math.cos(t * 0.4 + seed) * max_dx * 0.30
                dy = (ease - 0.5) * max_dy * 0.72
            else:  # zoom_in
                scale_shift = ease * 0.92
                dx = math.sin(t * 0.5 + seed) * max_dx * 0.25
                dy = (ease - 0.5) * max_dy * 0.32

            crop_scale = 1.0 - 0.11 * scale_shift - 0.025 * math.exp(-t * 5.0)
            cw = int(min(ov_w, max(rw, round(ov_w * crop_scale))))
            ch = int(min(ov_h, max(rh, round(ov_h * crop_scale))))
            if ch * rw > cw * rh:
                ch = int(round(cw * rh / rw))
            else:
                cw = int(round(ch * rw / rh))
            x0 = int(np.clip((ov_w - cw) / 2 + dx + impact * math.sin(t * 32.0) * 0.3, 0, ov_w - cw))
            y0 = int(np.clip((ov_h - ch) / 2 + dy + impact * math.cos(t * 28.0) * 0.25, 0, ov_h - ch))

            crop = backdrop[y0 : y0 + ch, x0 : x0 + cw]
            if cw != rw or ch != rh:
                frame = np.asarray(
                    Image.fromarray(crop.astype(np.uint8), "RGB").resize((rw, rh), Image.Resampling.BILINEAR),
                    dtype=np.float32,
                )
            else:
                frame = crop.copy()

            # 2. Rotating sweeping volumetric god-rays
            ray_angle = (t * 6.5 + seed * 1.7) % 360.0
            ray_rot = god_rays.rotate(ray_angle, resample=Image.Resampling.BILINEAR)
            ray_pulse = rays_alpha * (0.78 + 0.22 * math.sin(t * 1.6))
            _blend_rgba_patch(frame, ray_rot, center_x, center_y, ray_pulse)

            # 3. Counter-rotating sacred mandala / chakra rings
            outer_rot = mandala_outer.rotate((t * 9.0 + seed) % 360.0, resample=Image.Resampling.BILINEAR)
            inner_rot = mandala_inner.rotate((-t * 14.5 + seed * 2) % 360.0, resample=Image.Resampling.BILINEAR)
            m_pulse = mandala_alpha * (0.86 + 0.14 * math.sin(t * 2.2))
            _blend_rgba_patch(frame, outer_rot, center_x, center_y, m_pulse)
            _blend_rgba_patch(frame, inner_rot, center_x, center_y, min(1.0, m_pulse * 1.08))

            # 4. Pulsing radiant divine sun core
            orb_scale = 0.94 + 0.08 * math.sin(t * 2.8)
            osize = int(round(core_orb.width * orb_scale))
            orb_scaled = core_orb.resize((osize, osize), Image.Resampling.BILINEAR)
            _blend_rgba_patch(frame, orb_scaled, center_x, center_y, orb_alpha * (0.88 + 0.12 * math.sin(t * 3.1)))

            # 5. Live rising embers, stardust, twinkling stars & golden bokeh
            for pt in particles:
                px = (pt["x"] + math.sin(t * pt["freq"] + pt["phase"]) * (pt["vx_amp"] * 0.5)) % rw
                py = (pt["y"] + (pt["vy"] * 0.5) * t) % rh
                twinkle = 0.62 + 0.38 * math.sin(t * pt["twinkle_freq"] + pt["phase"])
                _blend_sprite(frame, sprites[pt["kind"]], px, py, pt["base_alpha"] * twinkle)

            # 6. Top/bottom contrast vignette so Hindi karaoke captions always pop
            frame *= vignette

            # 7. Scene-entry golden light flash + smooth fade-out at tail
            if t < 0.32:
                flash = ((1.0 - t / 0.32) ** 2.2) * 0.68
                frame[:, :, 0] = np.clip(frame[:, :, 0] + 255.0 * flash, 0, 255)
                frame[:, :, 1] = np.clip(frame[:, :, 1] + 210.0 * flash, 0, 255)
                frame[:, :, 2] = np.clip(frame[:, :, 2] + 125.0 * flash, 0, 255)
            rem = duration - t
            if rem < 0.22:
                fade = max(0.0, rem / 0.22)
                frame *= fade

            # 8. Sleek animated golden retention progress bar (near top safe area)
            bar_y0, bar_y1 = 38, 43
            bar_x0, bar_x1 = 36, rw - 36
            frame[bar_y0:bar_y1, bar_x0:bar_x1] = frame[bar_y0:bar_y1, bar_x0:bar_x1] * 0.35 + 40.0
            fill_x1 = bar_x0 + int(round((bar_x1 - bar_x0) * global_p))
            if fill_x1 > bar_x0:
                frame[bar_y0:bar_y1, bar_x0:fill_x1, 0] = theme.gold[0]
                frame[bar_y0:bar_y1, bar_x0:fill_x1, 1] = theme.gold[1]
                frame[bar_y0:bar_y1, bar_x0:fill_x1, 2] = theme.gold[2]

            proc.stdin.write(frame.astype(np.uint8).tobytes())

        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"FFmpeg VFX pipe failed (code {rc}): {stderr[-1200:]}")
    except Exception:
        proc.kill()
        proc.wait()
        raise

    return out_clip
