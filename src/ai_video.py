"""Real AI moving-character Image-to-Video engine (FREE HF ZeroGPU + optional fal.ai).

Provider priority (always picks the best working moving-character generator):
1. `fal.ai` Queue API (if `FAL_KEY` secret is set — paid, ultra-reliable)
2. FREE Hugging Face ZeroGPU Spaces via `gradio_client` (uses your existing `HF_TOKEN`!):
   - `Lightricks/ltx-video-distilled` (official Lightricks, zero-a10g)
   - `Upsampler/ltx-video` (backup, zero-a10g)
   - `DeepRat/LTX-Video-ZeroGPU-Optimized` (2nd backup, zero-a10g)
3. Automatic graceful fallback to our 2.5D Live-VFX engine if any Space is busy/quota-limited.

Modes (env `AI_VIDEO_MODE`):
- `hybrid` (default, best balance!): Animates Scene 1 (Opening Hook) + Climax scene with real
  moving characters; remaining scenes use locked 3D art + 2.5D Live-VFX.
- `full`: Attempts real moving characters on ALL scenes.
- `off`: Disables I2V and uses 2.5D Live-VFX only.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
import time
from pathlib import Path

import requests

from src.vfx_engine import THEMES

DEFAULT_MODEL = "fal-ai/ltx-2.3/image-to-video/fast"


def choose_ai_video_scenes(total_scenes: int, mode: str, has_provider: bool) -> set[int]:
    """Return 0-based scene indices that should be animated with Image-to-Video."""
    norm = (mode or "hybrid").strip().lower()
    if not has_provider or norm == "off" or total_scenes <= 0:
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


def _extract_gradio_video_path(result: object) -> str | None:
    """Handle both tuple `(video, seed)` and dict `{'video': '/path'}` Gradio outputs."""
    item = result[0] if isinstance(result, (tuple, list)) and result else result
    if isinstance(item, dict):
        return item.get("video") or item.get("path")
    if isinstance(item, str) and item:
        return item
    return None


def _run_hf_zerogpu_i2v(
    *,
    image_path: Path,
    prompt: str,
    hf_token: str,
    raw_mp4: Path,
) -> str | None:
    """Try FREE Hugging Face ZeroGPU Image-to-Video Spaces via gradio_client."""
    from gradio_client import Client, handle_file

    motion_prompt = (
        f"{prompt}. Smooth 2D stylized Indian folk-cartoon storybook animation movement: "
        "expressive blinking eyes, gentle breathing, flowing scarf and silk robes, twinkling sparkles, "
        "soft floating petals and glowing radial god-rays, gentle parallax camera push, "
        "consistent clean dark ink outlines and stylized 2D face, no distortion, no 3D realism."
    )
    neg_prompt = "worst quality, blurry, jittery, photorealistic, 3D render, distorted face, deformed hands, static image, text, watermark"

    spaces = [
        "Lightricks/ltx-video-distilled",
        "Upsampler/ltx-video",
        "DeepRat/LTX-Video-ZeroGPU-Optimized",
    ]
    for space_id in spaces:
        try:
            print(f"  [zerogpu] Calling FREE Space '{space_id}'...")
            client = Client(space_id, token=hf_token or None, verbose=False)
            if space_id == "Lightricks/ltx-video-distilled":
                res = client.predict(
                    prompt=motion_prompt,
                    negative_prompt=neg_prompt,
                    input_image_filepath=handle_file(str(image_path)),
                    input_video_filepath=None,
                    height_ui=704,
                    width_ui=512,
                    mode="image-to-video",
                    duration_ui=4.0,
                    ui_frames_to_use=9,
                    seed_ui=42,
                    randomize_seed=True,
                    ui_guidance_scale=1.0,
                    improve_texture_flag=True,
                    api_name="/image_to_video",
                )
            elif space_id == "Upsampler/ltx-video":
                res = client.predict(
                    input_image=handle_file(str(image_path)),
                    prompt=motion_prompt,
                    duration=4.0,
                    enhance_prompt=False,
                    seed=10,
                    randomize_seed=True,
                    height=1024,
                    width=576,
                    api_name="/generate_video",
                )
            else:  # DeepRat/LTX-Video-ZeroGPU-Optimized
                res = client.predict(
                    prompt=motion_prompt,
                    negative_prompt=neg_prompt,
                    input_image_filepath=handle_file(str(image_path)),
                    input_video_filepath=None,
                    height_ui=704,
                    width_ui=512,
                    mode="image-to-video",
                    duration_ui=4.0,
                    ui_frames_to_use=9,
                    seed_ui=42,
                    randomize_seed=True,
                    ui_guidance_scale=1.0,
                    improve_texture_flag=True,
                    slow_motion_flag=False,
                    api_name="/image_to_video",
                )

            vid_path = _extract_gradio_video_path(res)
            if vid_path and Path(vid_path).exists() and Path(vid_path).stat().st_size > 10_000:
                shutil.copyfile(vid_path, raw_mp4)
                print(f"  [zerogpu] SUCCESS from '{space_id}' ({raw_mp4.stat().st_size // 1024} KB)")
                return f"zerogpu:{space_id}"
            print(f"  [zerogpu] '{space_id}' returned no valid MP4 file: {res}")
        except Exception as exc:
            msg = str(exc)
            print(f"  [zerogpu] '{space_id}' unavailable: {msg[:240]}")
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
    headers = {"Authorization": f"Key {fal_key}", "Content-Type": "application/json"}
    motion_prompt = (
        f"{prompt}. Smooth 2D stylized Indian folk-cartoon storybook animation movement: "
        "expressive blinking eyes, gentle breathing, flowing scarf and silk robes, glowing sparkles and golden god-rays, "
        "gentle parallax camera push, consistent clean dark ink outlines and stylized 2D face, no warping, no 3D realism, no text."
    )
    payload: dict = {"image_url": _image_to_data_uri(image_path), "prompt": motion_prompt}
    if "ltx-2.3" in model_id or "seedance" in model_id or "veo" in model_id:
        payload["aspect_ratio"] = "9:16"
    if "ltx-2.3" in model_id or "seedance" in model_id:
        payload["generate_audio"] = False

    try:
        sub = requests.post(f"https://queue.fal.run/{model_id}", headers=headers, json=payload, timeout=60)
        if not sub.ok:
            print(f"[ai_video] fal submit failed ({sub.status_code}) on {model_id}: {sub.text[:220]}")
            return False
        sub_data = sub.json()
        request_id = sub_data.get("request_id")
        status_url = sub_data.get("status_url") or f"https://queue.fal.run/{model_id}/requests/{request_id}/status"
        response_url = sub_data.get("response_url") or f"https://queue.fal.run/{model_id}/requests/{request_id}"
        if not request_id:
            vid_url = _extract_video_url(sub_data)
            return _download_file(vid_url, raw_mp4) if vid_url else False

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
        return _download_file(vid_url, raw_mp4) if vid_url else False
    except Exception as exc:
        print(f"[ai_video] fal error on {model_id}: {exc}")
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
    """Conform AI video to 1080x1920 30fps matching exact scene length + smooth sliding progress bar."""
    theme = THEMES.get(category, THEMES["cosmic"])
    hex_bar = f"0x{theme.gold[0]:02X}{theme.gold[1]:02X}{theme.gold[2]:02X}"
    bar_x, bar_y, bar_w, bar_h = 72, 76, width - 144, 10
    p0 = start_offset / max(0.1, total_duration)
    pdur = duration / max(0.1, total_duration)
    fade_out_st = max(0.0, duration - 0.22)

    # Mask the sliding fill bar cleanly inside [bar_x..bar_x+bar_w] using split+crop+overlay (no seam!)
    # Plus brief CapCut-style RGB split flash on scene entry (0 -> 0.22s)
    filter_complex = (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps={fps},format=yuv420p,"
        f"rgbashift=rh=12:bh=-12:enable='lt(t\\,0.20)',"
        f"eq=brightness='0.28*max(0\\,1-t/0.22)':contrast='1+0.06*max(0\\,1-t/0.22)':eval=frame[vid];"
        f"[vid]drawbox=x={bar_x}:y={bar_y}:w={bar_w}:h={bar_h}:color=white@0.25:t=fill,split=2[b1][b2];"
        f"[b1]crop={bar_w}:{bar_h}:{bar_x}:{bar_y}[track_bg];"
        f"color=c={hex_bar}:s={bar_w}x{bar_h}:r={fps}:d={duration:.3f}[fill_src];"
        f"[track_bg][fill_src]overlay=x='-{bar_w}+{bar_w}*min(1\\,{p0:.4f}+{pdur:.4f}*t/{max(0.1, duration):.4f})':y=0[track_done];"
        f"[b2][track_done]overlay=x={bar_x}:y={bar_y},"
        f"fade=t=out:st={fade_out_st:.3f}:d=0.22[vout]"
    )
    cmd = [
        "ffmpeg", "-y",
        "-stream_loop", "-1",
        "-i", str(raw_mp4),
        "-t", f"{duration:.3f}",
        "-filter_complex", filter_complex,
        "-map", "[vout]",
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
    hf_token: str = "",
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> bool:
    """Generate a real moving AI character clip via fal.ai (if FAL_KEY set) or FREE HF ZeroGPU."""
    if not image_path.exists():
        return False

    got_video = False
    # 1. Optional paid fal.ai (if FAL_KEY is configured)
    if fal_key:
        chosen_model = (model_id or DEFAULT_MODEL).strip()
        models_to_try = [chosen_model]
        if chosen_model != "fal-ai/ltx-video/image-to-video":
            models_to_try.append("fal-ai/ltx-video/image-to-video")
        for mdl in models_to_try:
            print(f"  [ai_video] Animating character via fal.ai ({mdl})...")
            if _run_fal_i2v(image_path=image_path, prompt=prompt, fal_key=fal_key, model_id=mdl, raw_mp4=raw_mp4):
                got_video = True
                break

    # 2. FREE Hugging Face ZeroGPU Spaces (uses your existing HF_TOKEN!)
    if not got_video and hf_token:
        src_label = _run_hf_zerogpu_i2v(image_path=image_path, prompt=prompt, hf_token=hf_token, raw_mp4=raw_mp4)
        got_video = bool(src_label)

    if not got_video:
        return False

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
