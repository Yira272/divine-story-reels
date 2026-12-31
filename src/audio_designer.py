"""Procedural story-matched background music & SFX generator (100% copyright-free).

Generates a unique stereo soundtrack tailored to each story's mood:
- cosmic_synth: Ethereal deep-space pads, shimmering celestial harmonics & airy sweeps
- epic_war: Rhythmic war-drum/nagara low pulses, heroic fifth drone & intense boom transitions
- dark_mystery: Tense minor-second haunting drone, distant heartbeat thumps, eerie bell tolls & thunder rumbles
- divine_devotional: Warm tanpura Sa-Pa-Sa drone with resonant temple ghanti / singing-bowl chimes
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

MOOD_FOR_CATEGORY = {
    "cosmic": "cosmic_synth",
    "gods": "divine_devotional",
    "garud_puran": "dark_mystery",
    "ramayan": "epic_war",
    "mahabharat": "epic_war",
    "vikram_betal": "dark_mystery",
}


def pick_sound_mood(category: str, requested: str = "") -> str:
    valid = {"cosmic_synth", "epic_war", "dark_mystery", "divine_devotional"}
    if requested and requested.strip().lower() in valid:
        return requested.strip().lower()
    return MOOD_FOR_CATEGORY.get(category, "cosmic_synth")


def _write_wav_and_encode_mp3(left: np.ndarray, right: np.ndarray, sample_rate: int, out_mp3: Path) -> Path:
    """Normalize stereo float arrays and encode cleanly to MP3 via FFmpeg."""
    stereo = np.nan_to_num(np.stack([left, right], axis=1), nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(stereo))) if stereo.size else 1.0
    if peak > 1e-4:
        stereo = (stereo / peak) * 0.88
    pcm16 = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "s16le", "-ar", str(sample_rate), "-ac", "2", "-i", "-",
        "-c:a", "libmp3lame", "-q:a", "3",
        str(out_mp3),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    proc.stdin.write(pcm16.tobytes())
    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"Audio encode failed: {stderr[-800:]}")
    return out_mp3


def _add_boom(buf: np.ndarray, sr: int, start_s: float, dur_s: float = 0.9, freq0: float = 115.0, freq1: float = 34.0, amp: float = 0.55) -> None:
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf) - i0)
    if n <= 0 or i0 < 0:
        return
    t = np.arange(n, dtype=np.float32) / sr
    # Pitch drop sine kick / cinematic sub-boom
    phase = 2.0 * math.pi * (freq1 * t + (freq0 - freq1) * (1.0 - np.exp(-t * 9.0)) / 9.0)
    env = np.exp(-t * 4.2) * np.minimum(1.0, t / 0.012)
    buf[i0 : i0 + n] += np.sin(phase) * env * amp


def _add_bell(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, freq: float = 528.0, dur_s: float = 2.8, amp: float = 0.24) -> None:
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    t = np.arange(n, dtype=np.float32) / sr
    env = np.exp(-t * 1.9) * np.minimum(1.0, t / 0.008)
    # Inharmonic temple-bell overtones
    sig = (
        np.sin(2 * math.pi * freq * t)
        + 0.48 * np.sin(2 * math.pi * freq * 2.01 * t) * np.exp(-t * 1.4)
        + 0.22 * np.sin(2 * math.pi * freq * 2.76 * t) * np.exp(-t * 2.6)
    ) * env * amp
    buf_l[i0 : i0 + n] += sig * 0.92
    buf_r[i0 : i0 + n] += sig * 1.05


def _add_whoosh(buf_l: np.ndarray, buf_r: np.ndarray, sr: int, start_s: float, dur_s: float = 0.55, amp: float = 0.22, seed: int = 1) -> None:
    i0 = int(start_s * sr)
    n = min(int(dur_s * sr), len(buf_l) - i0)
    if n <= 0 or i0 < 0:
        return
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n).astype(np.float32)
    # Smooth moving-average lowpass for warm cinematic airy swoosh
    kernel = np.hanning(19).astype(np.float32)
    kernel /= kernel.sum()
    smooth = np.convolve(noise, kernel, mode="same")
    t = np.linspace(0.0, 1.0, n, dtype=np.float32)
    env = (np.clip(np.sin(t * math.pi), 0.0, 1.0) ** 1.6) * amp
    pan_l = 1.0 - 0.55 * t
    pan_r = 0.45 + 0.55 * t
    buf_l[i0 : i0 + n] += smooth * env * pan_l
    buf_r[i0 : i0 + n] += smooth * env * pan_r


def generate_story_soundtrack(
    *,
    mood: str,
    total_duration: float,
    scene_starts: list[float],
    out_mp3: Path,
    sample_rate: int = 24000,
    seed: int = 77,
) -> Path:
    """Create a unique, story-matched stereo music & transition SFX bed."""
    n = max(sample_rate, int(math.ceil(total_duration * sample_rate)))
    t = np.arange(n, dtype=np.float32) / sample_rate
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    if mood == "epic_war":
        # Heroic low fifth drone + rhythmic war-drum / nagara pulse
        d1 = 73.42  # D2
        d2 = 110.00  # A2
        d3 = 146.83  # D3
        pad_l = (0.32 * np.sin(2 * math.pi * d1 * t) + 0.24 * np.sin(2 * math.pi * d2 * t) + 0.14 * np.sin(2 * math.pi * d3 * t + 0.4))
        pad_r = (0.32 * np.sin(2 * math.pi * (d1 + 0.3) * t) + 0.24 * np.sin(2 * math.pi * (d2 - 0.25) * t) + 0.14 * np.sin(2 * math.pi * (d3 + 0.5) * t))
        breathe = 0.78 + 0.22 * np.sin(2 * math.pi * 0.24 * t)
        left += pad_l * breathe * 0.55
        right += pad_r * breathe * 0.55

        # Driving nagara-style double-beat every 1.25s (builds intensity gradually)
        beat_t = 0.0
        idx = 0
        while beat_t < total_duration - 0.5:
            intensity = 0.28 + 0.20 * (beat_t / max(1.0, total_duration))
            _add_boom(left, sample_rate, beat_t, dur_s=0.45, freq0=125.0, freq1=42.0, amp=intensity)
            _add_boom(right, sample_rate, beat_t, dur_s=0.45, freq0=122.0, freq1=41.0, amp=intensity)
            if idx % 2 == 1:
                _add_boom(left, sample_rate, beat_t + 0.26, dur_s=0.28, freq0=160.0, freq1=62.0, amp=intensity * 0.65)
                _add_boom(right, sample_rate, beat_t + 0.26, dur_s=0.28, freq0=155.0, freq1=60.0, amp=intensity * 0.65)
            beat_t += 1.25
            idx += 1

        # Scene entry epic impact + swoosh
        for j, st in enumerate(scene_starts):
            _add_boom(left, sample_rate, st, dur_s=1.0, freq0=135.0, freq1=32.0, amp=0.58 if j == 0 else 0.42)
            _add_boom(right, sample_rate, st, dur_s=1.0, freq0=130.0, freq1=31.0, amp=0.58 if j == 0 else 0.42)
            _add_whoosh(left, right, sample_rate, max(0.0, st - 0.12), dur_s=0.55, amp=0.28, seed=seed + j)

    elif mood == "dark_mystery":
        # Haunting minor-second tension drone + slow heartbeat + eerie deep bell tolls
        f1 = 55.0   # A1 sub
        f2 = 110.0  # A2
        f3 = 116.54 # Bb2 (tense minor second!)
        f4 = 233.08 # Bb3 shimmer
        lfo = 0.70 + 0.30 * np.sin(2 * math.pi * 0.13 * t)
        left += (0.36 * np.sin(2 * math.pi * f1 * t) + 0.22 * np.sin(2 * math.pi * f2 * t) + 0.10 * np.sin(2 * math.pi * f3 * t)) * lfo * 0.62
        right += (0.36 * np.sin(2 * math.pi * (f1 + 0.2) * t) + 0.20 * np.sin(2 * math.pi * f3 * t) + 0.08 * np.sin(2 * math.pi * f4 * t)) * lfo * 0.60

        # Slow suspense heartbeat every 2.0s
        hb = 0.4
        while hb < total_duration - 0.8:
            _add_boom(left, sample_rate, hb, dur_s=0.35, freq0=82.0, freq1=36.0, amp=0.32)
            _add_boom(right, sample_rate, hb, dur_s=0.35, freq0=80.0, freq1=36.0, amp=0.32)
            _add_boom(left, sample_rate, hb + 0.28, dur_s=0.28, freq0=68.0, freq1=32.0, amp=0.22)
            _add_boom(right, sample_rate, hb + 0.28, dur_s=0.28, freq0=66.0, freq1=32.0, amp=0.22)
            hb += 2.1

        # Distant haunting bell tolls + eerie thunder swoosh at scene changes
        bell_notes = (220.0, 233.08, 196.0, 220.0, 261.63, 233.08)
        for j, st in enumerate(scene_starts):
            _add_bell(left, right, sample_rate, st, freq=bell_notes[j % len(bell_notes)], dur_s=3.2, amp=0.28)
            _add_whoosh(left, right, sample_rate, max(0.0, st - 0.08), dur_s=0.85, amp=0.24, seed=seed + j * 11)

    elif mood == "divine_devotional":
        # Warm uplifting tanpura Sa-Pa-Sa + resonant golden temple ghanti chimes
        sa, pa, sa2, ga = 130.81, 196.00, 261.63, 329.63
        shimmer = 0.80 + 0.20 * np.sin(2 * math.pi * 0.16 * t)
        left += (0.28 * np.sin(2 * math.pi * sa * t) + 0.20 * np.sin(2 * math.pi * pa * t) + 0.12 * np.sin(2 * math.pi * sa2 * t)) * shimmer * 0.58
        right += (0.28 * np.sin(2 * math.pi * (sa + 0.25) * t) + 0.20 * np.sin(2 * math.pi * (pa - 0.2) * t) + 0.12 * np.sin(2 * math.pi * ga * t)) * shimmer * 0.55

        # Gentle uplifting temple bells throughout
        notes = (523.25, 659.25, 783.99, 523.25, 587.33, 659.25)
        for j, st in enumerate(scene_starts):
            _add_bell(left, right, sample_rate, st, freq=notes[j % len(notes)], dur_s=3.0, amp=0.26)
            _add_whoosh(left, right, sample_rate, max(0.0, st - 0.05), dur_s=0.50, amp=0.14, seed=seed + j)

    else:  # cosmic_synth
        # Wide stereo ethereal space pad (D-A-F-E) + shimmering starlight arpeggio pings
        base = 73.42
        lfo_l = 0.72 + 0.28 * np.sin(2 * math.pi * 0.11 * t)
        lfo_r = 0.72 + 0.28 * np.cos(2 * math.pi * 0.14 * t)
        left += (0.30 * np.sin(2 * math.pi * base * t) + 0.20 * np.sin(2 * math.pi * 146.83 * t) + 0.14 * np.sin(2 * math.pi * 220.0 * t)) * lfo_l * 0.58
        right += (0.30 * np.sin(2 * math.pi * (base + 0.35) * t) + 0.20 * np.sin(2 * math.pi * 174.61 * t) + 0.14 * np.sin(2 * math.pi * 329.63 * t)) * lfo_r * 0.56

        # Celestial shimmer chimes drifting every 2.8s
        arp = (587.33, 698.46, 880.00, 659.25, 783.99, 1046.50)
        ct = 0.6
        k = 0
        while ct < total_duration - 1.5:
            _add_bell(left, right, sample_rate, ct, freq=arp[k % len(arp)], dur_s=2.4, amp=0.14)
            ct += 2.8
            k += 1

        for j, st in enumerate(scene_starts):
            _add_boom(left, sample_rate, st, dur_s=0.95, freq0=95.0, freq1=34.0, amp=0.38)
            _add_boom(right, sample_rate, st, dur_s=0.95, freq0=92.0, freq1=33.0, amp=0.38)
            _add_whoosh(left, right, sample_rate, max(0.0, st - 0.10), dur_s=0.65, amp=0.22, seed=seed + j)

    # Smooth global fade-in / fade-out
    fi = min(int(0.8 * sample_rate), n)
    fo = min(int(1.6 * sample_rate), n)
    left[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    right[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    left[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
    right[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)

    return _write_wav_and_encode_mp3(left, right, sample_rate, out_mp3)
