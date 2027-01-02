"""Trendy 2.5D Live-VFX animation engine with 4 distinct story-matched styles.

Each video uses a unique visual signature tailored to the story mood:
- cosmic_nebula (cosmic): Cyan-gold aurora rays, diagonal shooting stars, orbiting shimmer & smooth float camera
- sacred_fire (ramayan/mahabharat): Fiery amber-gold sparks surging diagonally, expanding shockwave ring, flame flicker & energetic punch camera
- mystic_horror (garud_puran/vikram_betal): Drifting crimson/teal mist bands, atmospheric lightning pulses, eerie floating ash motes & tense creep camera
- divine_radiance (gods): Warm golden-violet light-leak sweeps, diamond radiance flares, rising golden lotus dust & majestic upward pan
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
    default_style: str
    # ASS BGR hex for active karaoke word highlight (&H00BBGGRR&)
    karaoke_bgr: str
    badge_bgr: str


THEMES: dict[str, Theme] = {
    "cosmic": Theme(
        dark=(6, 8, 28),
        mid=(36, 22, 92),
        accent=(56, 200, 255),
        gold=(125, 225, 255),
        ember=(180, 236, 255),
        badge_label="BRAHMAND RAHASYA",
        default_style="cosmic_nebula",
        karaoke_bgr="&H00FFE659&",
        badge_bgr="&H00FFE066&",
    ),
    "gods": Theme(
        dark=(14, 8, 30),
        mid=(96, 36, 56),
        accent=(255, 168, 56),
        gold=(255, 220, 96),
        ember=(255, 190, 92),
        badge_label="DIVINE LEGENDS",
        default_style="divine_radiance",
        karaoke_bgr="&H0054DDFF&",
        badge_bgr="&H006CE2FF&",
    ),
    "garud_puran": Theme(
        dark=(10, 4, 16),
        mid=(86, 14, 30),
        accent=(235, 76, 42),
        gold=(255, 182, 68),
        ember=(255, 114, 48),
        badge_label="GARUD PURAN",
        default_style="mystic_horror",
        karaoke_bgr="&H0048A6FF&",
        badge_bgr="&H00529EFF&",
    ),
    "ramayan": Theme(
        dark=(16, 8, 18),
        mid=(124, 44, 16),
        accent=(255, 142, 32),
        gold=(255, 218, 92),
        ember=(255, 160, 46),
        badge_label="RAMAYAN",
        default_style="sacred_fire",
        karaoke_bgr="&H0038D8FF&",
        badge_bgr="&H004CD8FF&",
    ),
    "mahabharat": Theme(
        dark=(10, 8, 22),
        mid=(112, 24, 24),
        accent=(255, 110, 28),
        gold=(255, 200, 68),
        ember=(255, 128, 36),
        badge_label="MAHABHARAT",
        default_style="sacred_fire",
        karaoke_bgr="&H0035C8FF&",
        badge_bgr="&H0045CCFF&",
    ),
    "vikram_betal": Theme(
        dark=(4, 10, 20),
        mid=(18, 56, 78),
        accent=(78, 218, 202),
        gold=(242, 206, 112),
        ember=(132, 236, 218),
        badge_label="VIKRAM BETAL",
        default_style="mystic_horror",
        karaoke_bgr="&H00D4F25A&",
        badge_bgr="&H00D8F070&",
    ),
}

VALID_STYLES = {"cosmic_nebula", "sacred_fire", "mystic_horror", "divine_radiance"}


def pick_animation_style(category: str, requested: str = "") -> str:
    if requested and requested.strip().lower() in VALID_STYLES:
        return requested.strip().lower()
    return THEMES.get(category, THEMES["cosmic"]).default_style


def _make_glow_sprite(radius: int, color: tuple[int, int, int], core_alpha: int = 255) -> np.ndarray:
    size = radius * 2 + 1
    yy, xx = np.mgrid[0:size, 0:size] - radius
    dist = np.sqrt(xx * xx + yy * yy) / max(1.0, float(radius))
    falloff = np.clip(1.0 - dist, 0.0, 1.0)
    alpha = (falloff**2.1) * (core_alpha / 255.0)
    core = np.clip(1.0 - dist * 2.4, 0.0, 1.0)
    rgb = np.zeros((size, size, 3), dtype=np.float32)
    for c in range(3):
        rgb[:, :, c] = np.clip(color[c] * (1.0 - 0.65 * core) + 255.0 * (0.65 * core), 0, 255)
    out = np.zeros((size, size, 4), dtype=np.float32)
    out[:, :, :3] = rgb
    out[:, :, 3] = alpha
    return out


def _blend_sprite(canvas: np.ndarray, sprite: np.ndarray, cx: float, cy: float, opacity: float) -> None:
    if opacity <= 0.01:
        return
    h, w = canvas.shape[:2]
    sh, sw = sprite.shape[:2]
    x0 = int(round(cx - sw / 2))
    y0 = int(round(cy - sh / 2))
    x1, y1 = x0 + sw, y0 + sh
    if x1 <= 0 or y1 <= 0 or x0 >= w or y0 >= h:
        return
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w, x1), min(h, y1)
    sx0, sy0 = cx0 - x0, cy0 - y0
    sx1, sy1 = sx0 + (cx1 - cx0), sy0 + (cy1 - cy0)
    a = sprite[sy0:sy1, sx0:sx1, 3:4] * opacity
    s_rgb = sprite[sy0:sy1, sx0:sx1, :3]
    dst = canvas[cy0:cy1, cx0:cx1]
    np.clip(dst + s_rgb * a, 0.0, 255.0, out=dst)


def _blend_rgba_patch(canvas: np.ndarray, patch_rgba: Image.Image, cx: int, cy: int, opacity: float) -> None:
    if opacity <= 0.01:
        return
    arr = np.asarray(patch_rgba, dtype=np.float32)
    h, w = canvas.shape[:2]
    ph, pw = arr.shape[:2]
    x0, y0 = cx - pw // 2, cy - ph // 2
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
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    c = size // 2
    if outer:
        for r, w_px, a in [(int(size * 0.44), 3, 210), (int(size * 0.39), 2, 165), (int(size * 0.34), 4, 235)]:
            d.ellipse((c - r, c - r, c + r, c + r), outline=(*gold, a), width=w_px)
        petals = 16
        r_in, r_mid, r_out = size * 0.34, size * 0.415, size * 0.475
        for i in range(petals):
            ang = (2 * math.pi * i) / petals
            ang_l = ang - math.pi / (petals * 1.4)
            ang_r = ang + math.pi / (petals * 1.4)
            d.polygon(
                [
                    (c + math.cos(ang_l) * r_in, c + math.sin(ang_l) * r_in),
                    (c + math.cos(ang) * r_out, c + math.sin(ang) * r_out),
                    (c + math.cos(ang_r) * r_in, c + math.sin(ang_r) * r_in),
                ],
                outline=(*gold, 195),
                width=2,
            )
            bx = c + math.cos(ang + math.pi / petals) * r_mid
            by = c + math.sin(ang + math.pi / petals) * r_mid
            br = 5 if i % 2 == 0 else 3
            d.ellipse((bx - br, by - br, bx + br, by + br), fill=(*accent, 230))
    else:
        r_ring = int(size * 0.28)
        d.ellipse((c - r_ring, c - r_ring, c + r_ring, c + r_ring), outline=(*gold, 225), width=3)
        for offset in (0.0, math.pi / 6.0):
            d.polygon(
                [(c + math.cos(offset + (2 * math.pi * k) / 3.0) * size * 0.27,
                  c + math.sin(offset + (2 * math.pi * k) / 3.0) * size * 0.27) for k in range(3)],
                outline=(*gold, 235),
                width=3,
            )
        r_small = int(size * 0.16)
        d.ellipse((c - r_small, c - r_small, c + r_small, c + r_small), outline=(*accent, 220), width=3)
    return Image.alpha_composite(img.filter(ImageFilter.GaussianBlur(radius=7)), img)


def _create_god_rays(size: int, gold: tuple[int, int, int], accent: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    c = size // 2
    for i in range(14):
        ang = (2 * math.pi * i) / 14
        half = math.radians(4.8 if i % 2 == 0 else 2.6)
        col = (*gold, 42) if i % 2 == 0 else (*accent, 28)
        r = size * 0.56
        d.polygon(
            [(c, c), (c + math.cos(ang - half) * r, c + math.sin(ang - half) * r), (c + math.cos(ang + half) * r, c + math.sin(ang + half) * r)],
            fill=col,
        )
    return img.filter(ImageFilter.GaussianBlur(radius=20))


def _create_core_orb(size: int, gold: tuple[int, int, int], accent: tuple[int, int, int]) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    c = size // 2
    for r, col in [(size * 0.44, (*accent, 42)), (size * 0.30, (*gold, 78)), (size * 0.17, (*gold, 145)), (size * 0.085, (255, 250, 224, 235))]:
        d.ellipse((c - r, c - r, c + r, c + r), fill=col)
    return img.filter(ImageFilter.GaussianBlur(radius=16))


def _create_mist_band(width: int, height: int, tint: tuple[int, int, int], seed: int) -> np.ndarray:
    """Create a soft seamless horizontal mist/fog band for mystic_horror."""
    rng = random.Random(seed)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for _ in range(14):
        cx = rng.randint(0, width)
        cy = rng.randint(int(height * 0.25), int(height * 0.85))
        rx = rng.randint(80, 190)
        ry = rng.randint(24, 60)
        d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(tint[0], tint[1], tint[2], rng.randint(24, 48)))
    img = img.filter(ImageFilter.GaussianBlur(radius=30))
    return np.asarray(img, dtype=np.float32)


def _create_vignette_mask(width: int, height: int, extra_dark: bool = False) -> np.ndarray:
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    top = np.clip((0.18 - yy) / 0.18, 0.0, 1.0) ** 1.5 * (0.48 if extra_dark else 0.40)
    bot = np.clip((yy - 0.52) / 0.48, 0.0, 1.0) ** 1.35 * (0.76 if extra_dark else 0.68)
    xx = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    radial = np.clip((np.abs(xx) - 0.42) / 0.58, 0.0, 1.0) ** 1.55 * (0.34 if extra_dark else 0.22)
    return np.clip(1.0 - np.maximum(top, bot) - radial, 0.18, 1.0)[:, :, None]


def _create_rich_backdrop(
    base_image_path: Path | None, width: int, height: int, theme: Theme, seed: int, is_procedural: bool
) -> np.ndarray:
    ov_w, ov_h = int(width * 1.16), int(height * 1.16)
    if base_image_path and base_image_path.exists() and not is_procedural:
        img = Image.open(base_image_path).convert("RGB")
        scale = max(ov_w / img.width, ov_h / img.height)
        nw, nh = int(round(img.width * scale)), int(round(img.height * scale))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left, top = (nw - ov_w) // 2, (nh - ov_h) // 2
        return np.asarray(img.crop((left, top, left + ov_w, top + ov_h)), dtype=np.float32)

    rng = random.Random(seed)
    yy = np.linspace(0.0, 1.0, ov_h, dtype=np.float32)[:, None]
    curve = np.clip(np.sin(yy * math.pi), 0.0, 1.0) ** 1.15
    bg = np.zeros((ov_h, ov_w, 3), dtype=np.float32)
    for c in range(3):
        bg[:, :, c] = theme.dark[c] + (theme.mid[c] - theme.dark[c]) * curve

    img = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    neb = Image.new("RGBA", (ov_w, ov_h), (0, 0, 0, 0))
    nd = ImageDraw.Draw(neb)
    cx, cy = ov_w // 2 + rng.randint(-120, 120), int(ov_h * 0.39) + rng.randint(-80, 80)
    for _ in range(5):
        ox, oy = cx + rng.randint(-200, 200), cy + rng.randint(-160, 200)
        rx, ry = rng.randint(150, 320), rng.randint(130, 280)
        col = rng.choice([theme.mid, theme.accent, theme.gold])
        nd.ellipse((ox - rx, oy - ry, ox + rx, oy + ry), fill=(col[0], col[1], col[2], rng.randint(36, 72)))
    img = Image.alpha_composite(img, neb.filter(ImageFilter.GaussianBlur(radius=65)))

    sd = ImageDraw.Draw(img, "RGBA")
    for _ in range(280):
        x, y = rng.randint(0, ov_w - 1), rng.randint(0, ov_h - 1)
        r = rng.choice([1, 1, 2])
        sd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 248, 225, rng.randint(75, 225)))
    return np.asarray(img.convert("RGB"), dtype=np.float32)


def _init_particles(count: int, width: int, height: int, seed: int, style: str) -> list[dict]:
    rng = random.Random(seed)
    particles: list[dict] = []
    for _ in range(count):
        if style == "sacred_fire":
            kind = rng.choices(["ember", "gold_dust", "bokeh"], weights=[0.55, 0.35, 0.10])[0]
            vy = rng.uniform(-160, -55)
            vx_drift = rng.uniform(18, 52)
        elif style == "mystic_horror":
            kind = rng.choices(["star", "ember", "bokeh"], weights=[0.42, 0.38, 0.20])[0]
            vy = rng.uniform(-34, -8)
            vx_drift = rng.uniform(-18, 18)
        elif style == "divine_radiance":
            kind = rng.choices(["gold_dust", "star", "bokeh"], weights=[0.48, 0.32, 0.20])[0]
            vy = rng.uniform(-75, -20)
            vx_drift = rng.uniform(-10, 10)
        else:  # cosmic_nebula
            kind = rng.choices(["star", "gold_dust", "bokeh"], weights=[0.52, 0.36, 0.12])[0]
            vy = rng.uniform(-45, -10)
            vx_drift = rng.uniform(6, 26)
        particles.append(
            {
                "kind": kind,
                "x": rng.uniform(0, width),
                "y": rng.uniform(0, height),
                "vy": vy,
                "vx_drift": vx_drift,
                "vx_amp": rng.uniform(8, 28),
                "freq": rng.uniform(0.7, 2.5),
                "phase": rng.uniform(0, math.pi * 2),
                "twinkle_freq": rng.uniform(2.0, 5.8),
                "base_alpha": rng.uniform(0.42, 0.96) if kind != "bokeh" else rng.uniform(0.14, 0.30),
            }
        )
    return particles


def _draw_shockwave_ring(frame: np.ndarray, cx: int, cy: int, t: float, color: tuple[int, int, int]) -> None:
    """Expanding radial shockwave glow ring during scene opening (0.0 -> 0.55s)."""
    if t >= 0.55:
        return
    p = t / 0.55
    max_r = min(frame.shape[0], frame.shape[1]) * 0.62
    r = max(8, int(max_r * (p**0.62)))
    strength = ((1.0 - p) ** 1.8) * 0.72
    if strength <= 0.02:
        return
    patch_r = r + 14
    size = patch_r * 2 + 1
    yy, xx = np.mgrid[0:size, 0:size] - patch_r
    dist = np.sqrt(xx * xx + yy * yy)
    ring = np.exp(-((dist - r) ** 2) / 28.0) * strength
    h, w = frame.shape[:2]
    x0, y0 = cx - patch_r, cy - patch_r
    x1, y1 = x0 + size, y0 + size
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    sub = ring[cy0 - y0 : cy1 - y0, cx0 - x0 : cx1 - x0, None]
    dst = frame[cy0:cy1, cx0:cx1]
    for c in range(3):
        dst[:, :, c] = np.clip(dst[:, :, c] + sub[:, :, 0] * color[c], 0.0, 255.0)


def _draw_shooting_star(frame: np.ndarray, t: float, seed: int, color: tuple[int, int, int]) -> None:
    """Occasional fast diagonal shooting star / energy streak (cosmic_nebula & sacred_fire)."""
    h, w = frame.shape[:2]
    period = 2.6
    local_t = (t + (seed % 7) * 0.43) % period
    if local_t > 0.48:
        return
    p = local_t / 0.48
    sx = w * (0.95 - 0.92 * p)
    sy = h * (0.10 + 0.34 * p)
    tail = 58
    steps = 16
    for k in range(steps):
        f = k / steps
        px = int(round(sx + tail * f))
        py = int(round(sy - tail * 0.52 * f))
        if 1 <= px < w - 1 and 1 <= py < h - 1:
            a = ((1.0 - f) ** 1.6) * math.sin(p * math.pi) * 0.92
            for c in range(3):
                frame[py - 1 : py + 2, px - 1 : px + 2, c] = np.clip(
                    frame[py - 1 : py + 2, px - 1 : px + 2, c] + color[c] * a, 0.0, 255.0
                )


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
    animation_style: str = "",
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    seed: int = 42,
) -> Path:
    """Stream trendy story-matched 2.5D animated 30fps frames into FFmpeg H.264 encoder."""
    out_clip.parent.mkdir(parents=True, exist_ok=True)
    theme = THEMES.get(category, THEMES["cosmic"])
    style = pick_animation_style(category, animation_style)
    frames = max(15, int(round(duration * fps)))

    rw, rh = max(360, (width // 2) & ~1), max(640, (height // 2) & ~1)
    backdrop = _create_rich_backdrop(image_path, rw, rh, theme, seed, is_procedural)
    ov_h, ov_w = backdrop.shape[:2]
    vignette = _create_vignette_mask(rw, rh, extra_dark=(style == "mystic_horror"))

    mandala_outer = _create_mandala_ring(int(rw * 0.72), theme.gold, theme.accent, outer=True)
    mandala_inner = _create_mandala_ring(int(rw * 0.72), theme.gold, theme.accent, outer=False)
    god_rays = _create_god_rays(int(rw * 0.96), theme.gold, theme.accent)
    core_orb = _create_core_orb(int(rw * 0.42), theme.gold, theme.accent)
    mist_band = _create_mist_band(rw, rh, theme.accent, seed + 5) if style == "mystic_horror" else None

    sprites = {
        "star": _make_glow_sprite(2, (255, 250, 232), 255),
        "gold_dust": _make_glow_sprite(4, theme.gold, 240),
        "ember": _make_glow_sprite(5 if style != "sacred_fire" else 6, theme.ember, 255),
        "bokeh": _make_glow_sprite(15, theme.gold, 150),
    }
    count = 96 if style == "sacred_fire" else (72 if style == "mystic_horror" else 84)
    particles = _init_particles(count, rw, rh, seed + 91, style)

    # Keep AI character faces crystal clear (no mandala lines over faces); full mandala on procedural scenes
    mandala_alpha = 0.86 if is_procedural else 0.0
    rays_alpha = 0.85 if is_procedural else (0.38 if style == "divine_radiance" else 0.28)
    orb_alpha = 0.92 if is_procedural else (0.30 if style == "divine_radiance" else 0.18)
    center_y, center_x = int(rh * 0.385), rw // 2

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{rw}x{rh}", "-r", str(fps), "-i", "-",
        "-vf", f"scale={width}:{height}:flags=bicubic",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-an",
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

            # 1. Story-matched keyframe curve: punchy battle edit for sacred_fire, silky explainer bob/zoom for calm/cosmic/divine
            is_action = style == "sacred_fire"
            ease = 0.5 - 0.5 * math.cos(p * math.pi)
            snap_in = 1.0 - (1.0 - min(1.0, t / (0.40 if is_action else 0.72))) ** 3.0
            exit_p = max(0.0, (t - (duration - 0.34)) / 0.34)
            whip_out = exit_p**2.4
            beat_pulse = (0.022 if is_action else 0.008) * (max(0.0, math.sin(t * math.pi * (1.25 if is_action else 0.55))) ** 4)
            impact = math.exp(-t * 7.0) * (18.0 if is_action else 0.0)

            if motion == "zoom_out":
                scale_shift = (1.0 - ease) * (0.88 if is_action else 0.72) + (0.12 if is_action else 0.0) * (1.0 - snap_in)
                dx = math.sin(t * 0.55 + seed) * max_dx * (0.32 if is_action else 0.22)
                dy = (0.5 - ease) * max_dy * (0.36 if is_action else 0.28)
                roll_deg = ((1.0 - snap_in) * (-2.4 if seed % 2 == 0 else 2.4) if is_action else 0.0) + math.sin(t * 0.7 + seed) * (0.8 if is_action else 0.35)
            elif motion == "pan_up":
                scale_shift = 0.40 + (0.16 if is_action else 0.04) * whip_out
                dx = math.sin(t * 0.48 + seed) * max_dx * 0.26
                dy = (1.0 - ease) * max_dy * 0.74 - max_dy * 0.37
                roll_deg = math.sin(t * 0.65 + seed) * (0.9 if is_action else 0.35)
            elif motion == "pan_down":
                scale_shift = 0.40 + (0.16 if is_action else 0.04) * whip_out
                dx = math.cos(t * 0.48 + seed) * max_dx * 0.26
                dy = (ease - 0.5) * max_dy * 0.74
                roll_deg = math.cos(t * 0.65 + seed) * (0.9 if is_action else 0.35)
            else:
                scale_shift = ease * (0.85 if is_action else 0.70) + (0.18 if is_action else 0.03) * whip_out
                dx = math.sin(t * 0.52 + seed) * max_dx * 0.24
                dy = (ease - 0.5) * max_dy * 0.30
                roll_deg = ((1.0 - snap_in) * (2.2 if seed % 2 == 0 else -2.2) if is_action else 0.0) + math.sin(t * 0.7 + seed) * (0.75 if is_action else 0.30)

            crop_boost = (0.060 if is_action else 0.015) * math.exp(-t * 5.2)
            crop_scale = max(0.76, 0.98 - 0.11 * scale_shift - crop_boost - beat_pulse - (0.05 if is_action else 0.01) * whip_out)
            cw = int(min(ov_w, max(rw, round(ov_w * crop_scale))))
            ch = int(min(ov_h, max(rh, round(ov_h * crop_scale))))
            if ch * rw > cw * rh:
                ch = int(round(cw * rh / rw))
            else:
                cw = int(round(ch * rw / rh))
            shake_x = impact * math.sin(t * 42.0) * 0.45
            shake_y = impact * math.cos(t * 35.0) * 0.36
            x0 = int(np.clip((ov_w - cw) / 2 + dx + shake_x, 0, ov_w - cw))
            y0 = int(np.clip((ov_h - ch) / 2 + dy + shake_y, 0, ov_h - ch))

            crop_img = Image.fromarray(backdrop[y0 : y0 + ch, x0 : x0 + cw].astype(np.uint8), "RGB")
            if abs(roll_deg) > 0.12:
                rot_img = crop_img.rotate(roll_deg, resample=Image.Resampling.BILINEAR)
                pad_x = int(round(rot_img.width * 0.032))
                pad_y = int(round(rot_img.height * 0.032))
                if rot_img.width > pad_x * 2 + 16 and rot_img.height > pad_y * 2 + 16:
                    crop_img = rot_img.crop((pad_x, pad_y, rot_img.width - pad_x, rot_img.height - pad_y))
            frame = np.asarray(crop_img.resize((rw, rh), Image.Resampling.BILINEAR), dtype=np.float32)

            # RGB chromatic split ONLY on energetic sacred_fire action cuts (keeps cosmic/divine explainer clean & serene!)
            if is_action and t < 0.24:
                split_px = int(round(((1.0 - t / 0.24) ** 2.0) * 9))
                if split_px >= 1:
                    r_ch = np.roll(frame[:, :, 0], split_px, axis=1)
                    b_ch = np.roll(frame[:, :, 2], -split_px, axis=1)
                    frame[:, :, 0] = frame[:, :, 0] * 0.45 + r_ch * 0.55
                    frame[:, :, 2] = frame[:, :, 2] * 0.45 + b_ch * 0.55

            # 2. Style-specific atmosphere tint / flicker / lightning
            if style == "sacred_fire":
                flicker = 1.0 + 0.055 * math.sin(t * 11.5) * math.cos(t * 4.7)
                frame[:, :, 0] = np.clip(frame[:, :, 0] * flicker + 6.0, 0, 255)
                frame[:, :, 1] = np.clip(frame[:, :, 1] * (0.98 + 0.04 * math.sin(t * 11.5)), 0, 255)
            elif style == "mystic_horror" and mist_band is not None:
                shift = int((t * 34.0) % rw)
                rolled = np.roll(mist_band, shift, axis=1)
                a = rolled[:, :, 3:4] / 255.0 * 0.55
                np.clip(frame + rolled[:, :, :3] * a, 0.0, 255.0, out=frame)
                lt = (t + (seed % 5) * 0.7) % 4.5
                if lt < 0.16:
                    bolt = ((1.0 - lt / 0.16) ** 2.4) * 0.42
                    np.clip(frame + np.array([180.0, 215.0, 255.0], dtype=np.float32) * bolt, 0, 255, out=frame)

            # 3. Rotating god-rays & optional mandala
            ray_speed = 9.0 if style == "divine_radiance" else 6.2
            ray_rot = god_rays.rotate((t * ray_speed + seed * 1.7) % 360.0, resample=Image.Resampling.BILINEAR)
            _blend_rgba_patch(frame, ray_rot, center_x, center_y, rays_alpha * (0.78 + 0.22 * math.sin(t * 1.6)))

            if mandala_alpha > 0.01:
                outer_rot = mandala_outer.rotate((t * 9.0 + seed) % 360.0, resample=Image.Resampling.BILINEAR)
                inner_rot = mandala_inner.rotate((-t * 14.5 + seed * 2) % 360.0, resample=Image.Resampling.BILINEAR)
                m_pulse = mandala_alpha * (0.86 + 0.14 * math.sin(t * 2.2))
                _blend_rgba_patch(frame, outer_rot, center_x, center_y, m_pulse)
                _blend_rgba_patch(frame, inner_rot, center_x, center_y, min(1.0, m_pulse * 1.08))

            orb_scale = 0.94 + 0.08 * math.sin(t * 2.5)
            osize = int(round(core_orb.width * orb_scale))
            _blend_rgba_patch(frame, core_orb.resize((osize, osize), Image.Resampling.BILINEAR), center_x, center_y, orb_alpha)

            # 4. Shooting stars / spark streaks
            if style in {"cosmic_nebula", "sacred_fire"}:
                _draw_shooting_star(frame, t, seed, theme.gold)

            # 5. Live floating glowing orbs / embers
            for pt in particles:
                px = (pt["x"] + pt["vx_drift"] * 0.45 * t + math.sin(t * pt["freq"] + pt["phase"]) * (pt["vx_amp"] * 0.45)) % rw
                py = (pt["y"] + (pt["vy"] * 0.45) * t) % rh
                twinkle = 0.60 + 0.40 * math.sin(t * pt["twinkle_freq"] + pt["phase"])
                _blend_sprite(frame, sprites[pt["kind"]], px, py, pt["base_alpha"] * twinkle)

            # 6. Expanding shockwave ring on scene transition (subtle on calm explainer scenes)
            if is_action:
                _draw_shockwave_ring(frame, center_x, center_y, t, theme.gold)

            # 7. Subtle warm light-leak sweep passing across frame
            sweep_pos = ((t * 0.28 + (seed % 5) * 0.21) % 2.6) - 0.5
            if -0.2 < sweep_pos < 1.2:
                yy_s = np.linspace(0.0, 1.0, rh, dtype=np.float32)[:, None]
                xx_s = np.linspace(0.0, 1.0, rw, dtype=np.float32)[None, :]
                band = np.exp(-(((xx_s * 0.8 + yy_s * 0.45 - sweep_pos) / 0.16) ** 2)) * 0.11
                for c in range(3):
                    frame[:, :, c] = np.clip(frame[:, :, c] + band * theme.gold[c], 0.0, 255.0)

            # 8. Contrast vignette
            frame *= vignette

            # 9. Smooth cross-dissolve fade-in / fade-out (+ golden flare on sacred_fire action cuts)
            fade_in_dur = 0.24 if is_action else 0.40
            fade_out_dur = 0.20 if is_action else 0.36
            if t < fade_in_dur:
                if is_action:
                    flash = ((1.0 - t / fade_in_dur) ** 2.2) * 0.55
                    tint = np.array(theme.gold, dtype=np.float32)
                    np.clip(frame + tint * flash, 0, 255, out=frame)
                else:
                    frame *= max(0.08, t / fade_in_dur)
            if is_action and whip_out > 0.02:
                tint = np.array(theme.gold, dtype=np.float32)
                np.clip(frame + tint * (whip_out * 0.24), 0, 255, out=frame)
            rem = duration - t
            if rem < fade_out_dur:
                frame *= max(0.0, rem / fade_out_dur)

            # 10. Mood-matched sleek top retention progress bar
            bar_y0, bar_y1, bar_x0, bar_x1 = 38, 43, 36, rw - 36
            frame[bar_y0:bar_y1, bar_x0:bar_x1] = frame[bar_y0:bar_y1, bar_x0:bar_x1] * 0.35 + 40.0
            fill_x1 = bar_x0 + int(round((bar_x1 - bar_x0) * global_p))
            if fill_x1 > bar_x0:
                frame[bar_y0:bar_y1, bar_x0:fill_x1] = theme.gold

            proc.stdin.write(frame.astype(np.uint8).tobytes())

        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg VFX pipe failed: {stderr[-1200:]}")
    except Exception:
        proc.kill()
        proc.wait()
        raise

    return out_clip
