"""Real AI moving-character Image-to-Video integration via fal.ai Queue REST API.

Modes (env `AI_VIDEO_MODE`):
- `hybrid` (default, smart low-cost!): Animates Scene 1 (Hook) + Climax scene (~2nd-to-last/peak)
  with real moving characters via fal.ai; remaining scenes use locked 3D art + 2.5D Live-VFX.
- `full`: Animates ALL scenes into real moving character clips via fal.ai.
- `off`: Disables paid I2V API and uses 100% free 2.5D Live-VFX engine only.

Graceful fallback: If `FAL_KEY` is missing, credits run out, or any request fails,
automatically falls back to the 2.5D Live-VFX engine so daily Reels never break!

Recommended models (env `FAL_VIDEO_MODEL`):
- `fal-ai/ltx-2.3/image-to-video/fast` (default — crisp 9:16 portrait motion, low cost)
- `fal-ai/ltx-video/image-to-video` (ultra-budget ~$0.02 / 5s clip)
- `bytedance/seedance-2.0/fast/image-to-video` (high-motion stylized animation)
- `fal-ai/veo3.1/fast/image-to-video` (premium cinematic)
"""

from __future__ import annotations

import base64
import subprocess
import time
from pathlib import Path

import requests

from src.vfx_engine import THEMES

DEFAULT_MODEL = "fal-ai/ltx-2.3/image-to-video/fast"


def choose_ai_video_scenes(total_scenes: int, mode: str, has_key: bool) -> set[int]:
    """Return 0-based scene indices that should be animated with fal.ai Image-to-Video."""
    norm = (mode or "hybrid").strip().lower()
    if not has_key or norm == "off" or total_scenes <= 0:
        return set()
    if norm == "full":
        return set(range(total_scenes))
    # Default `hybrid`: Opening Hook (scene 0) + Climax (penultimate scene, or last if short)
    picked = {0}
    if total_scenes >= 4:
        picked.add(total_scenes - 2)
    elif total_scenes >= 2:
        picked.add(total_scenes - 1)
    return picked


def _image_to_data_uri(image_path: Path) -> str:
    ext = image_path.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext or 'png'}"
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _extract_video_url(data: dict) -> str | None:
    if isinstance(data.get("video"), dict) and data["video"].get("url"):
        return str(data["video"]["url"])
    if isinstance(data.get("videos"), list) and data["videos"] and isinstance(data["videos"][0], dict):
        if data["videos"][0].get("url"):
            return str(data["videos"][0]["url"])
    if isinstance(data.get("output"), dict) and data["output"].get("url"):
        return str(data["output"]["url"])
    return None


def _run_fal_i2v(
    *,
    image_path: Path,
    prompt: str,
    fal_key: str,
    model_id: str,
    raw_mp4: Path,
    max_wait_s: int = 240,
) -> bool:
    """Submit an image-to-video job to queue.fal.run, poll until done, and download MP4."""
    headers = {
        "Authorization": f"Key {fal_key}",
        "Content-Type": "application/json",
    }
    motion_prompt = (
        f"{prompt}. Natural subtle 3D animated character movement: expressive blinking eyes, "
        "gentle breathing, flowing hair and silk robes in wind, glowing ambient embers and volumetric light, "
        "smooth cinematic camera push, consistent character face and anatomy, no warping, no text."
    )
    payload: dict = {
        "image_url": _image_to_data_uri(image_path),
        "prompt": motion_prompt,
    }
    if "ltx-2.3" in model_id or "seedance" in model_id or "veo" in model_id:
        payload["aspect_ratio"] = "9:16"
    if "ltx-2.3" in model_id or "seedance" in model_id:
        payload["generate_audio"] = False

    submit_url = f"https://queue.fal.run/{model_id}"
    try:
        sub = requests.post(submit_url, headers=headers, json=payload, timeout=60)
        if not sub.ok:
            print(f"[ai_video] fal submit failed ({sub.status_code}) on {model_id}: {sub.text[:220]}")
            return False
        sub_data = sub.json()
        request_id = sub_data.get("request_id")
        status_url = sub_data.get("status_url") or f"https://queue.fal.run/{model_id}/requests/{request_id}/status"
        response_url = sub_data.get("response_url") or f"https://queue.fal.run/{model_id}/requests/{request_id}"
        if not request_id:
            # Handle rare synchronous response
            vid_url = _extract_video_url(sub_data)
            if vid_url:
                return _download_file(vid_url, raw_mp4)
            return False

        deadline = time.time() + max_wait_s
        while time.time() < deadline:
            st_resp = requests.get(status_url, headers=headers, timeout=30)
            if st_resp.ok:
                status = st_resp.json().get("status")
                if status == "COMPLETED":
                    break
                if status in {"FAILED", "CANCELLED"}:
                    print(f"[ai_video] fal job {request_id} ended with {status}")
                    return False
            time.sleep(5)
        else:
            print(f"[ai_video] fal job {request_id} timed out after {max_wait_s}s")
            return False

        res_resp = requests.get(response_url, headers=headers, timeout=60)
        res_resp.raise_for_status()
        vid_url = _extract_video_url(res_resp.json())
        if not vid_url:
            print(f"[ai_video] No video URL in fal response: {res_resp.text[:200]}")
            return False
        return _download_file(vid_url, raw_mp4)
    except Exception as exc:
        print(f"[ai_video] fal error on {model_id}: {exc}")
        return False


def _download_file(url: str, out_path: Path) -> bool:
    try:
        r = requests.get(url, stream=True, timeout=120)
        r.raise_for_status()
        with out_path.open("wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 64):
                if chunk:
                    f.write(chunk)
        return out_path.exists() and out_path.stat().st_size > 10_000
    except Exception as exc:
        print(f"[ai_video] Video download failed: {exc}")
        return False


def _format_ai_clip_for_reel(
    *,
    raw_mp4: Path,
    out_clip: Path,
    duration: float,
    start_offset: float,
    total_duration: float,
    category: str,
    width: int,
    height: int,
    fps: int,
) -> None:
    """Conform AI video to 1080x1920 30fps matching exact scene narration length + progress bar."""
    theme = THEMES.get(category, THEMES["cosmic"])
    hex_bar = f"0x{theme.gold[0]:02X}{theme.gold[1]:02X}{theme.gold[2]:02X}"

    # Loop smoothly if raw AI clip is shorter than narration duration, fade in/out subtly
    bar_x = 72
    bar_w = width - 144
    p0 = start_offset / max(0.1, total_duration)
    pdur = duration / max(0.1, total_duration)
    fill_expr = f"{bar_w}*min(1\\,{p0:.4f}+{pdur:.4f}*t/{max(0.1, duration):.4f})"
    fade_out_st = max(0.0, duration - 0.22)

    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},"
        f"fps={fps},"
        f"format=yuv420p,"
        # Subtle lower dark band so Hindi karaoke captions always read sharply over moving video
        f"drawbox=x=0:y={int(height * 0.72)}:w={width}:h={int(height * 0.28)}:color=black@0.32:t=fill,"
        # Top retention progress bar matching 2.5D VFX scenes seamlessly
        f"drawbox=x={bar_x}:y=76:w={bar_w}:h=10:color=white@0.28:t=fill,"
        f"drawbox=x={bar_x}:y=76:w='{fill_expr}':h=10:color={hex_bar}@0.95:t=fill,"
        f"fade=t=in:st=0:d=0.18,fade=t=out:st={fade_out_st:.3f}:d=0.22"
    )
    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        "-i", str(raw_mp4),
        "-t", f"{duration:.3f}",
        "-vf", vf,
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        str(out_clip),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg AI clip conform failed: {proc.stderr[-900:]}")


def generate_ai_video_clip(
    *,
    image_path: Path,
    prompt: str,
    fal_key: str,
    model_id: str,
    category: str,
    duration: float,
    start_offset: float,
    total_duration: float,
    out_clip: Path,
    raw_mp4: Path,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> bool:
    """Try generating a real moving AI character clip; return True on success, False to fall back to 2.5D VFX."""
    if not fal_key or not image_path.exists():
        return False

    chosen_model = (model_id or DEFAULT_MODEL).strip()
    models_to_try = [chosen_model]
    if chosen_model != "fal-ai/ltx-video/image-to-video":
        models_to_try.append("fal-ai/ltx-video/image-to-video")

    for mdl in models_to_try:
        print(f"  [ai_video] Animating character via {mdl}...")
        if _run_fal_i2v(image_path=image_path, prompt=prompt, fal_key=fal_key, model_id=mdl, raw_mp4=raw_mp4):
            try:
                _format_ai_clip_for_reel(
                    raw_mp4=raw_mp4,
                    out_clip=out_clip,
                    duration=duration,
                    start_offset=start_offset,
                    total_duration=total_duration,
                    category=category,
                    width=width,
                    height=height,
                    fps=fps,
                )
                return True
            except Exception as exc:
                print(f"[ai_video] Format step failed: {exc}")
                return False
    return False
