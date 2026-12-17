"""Generate demo media for multimodal troubleshooting into data/samples/.

    python -m scripts.make_samples

Audio (16-bit WAV, 22.05 kHz): healthy pump, pump with outer-race bearing defect (impacts at BPFO exciting a
3.6 kHz resonance), pump cavitation (random broadband bursts), motor misalignment (strong 2x running speed).
Images: a synthetic thermal image of a motor with a bearing hotspot, and a compressor HMI alarm screen (A-102).
These are synthetic stand-ins - record real ones with a phone on the shop floor for the final demo.
"""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.config import settings

SR = 22050
OUT = settings.data_dir / "samples"


def _write_wav(path: Path, x: np.ndarray) -> None:
    x = np.clip(x / (np.max(np.abs(x)) or 1) * 0.8, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype(np.int16).tobytes())


def _machine_hum(t: np.ndarray, fr: float, a1=0.05, a2=0.02) -> np.ndarray:
    return a1 * np.sin(2 * np.pi * fr * t) + a2 * np.sin(2 * np.pi * 2 * fr * t + 0.4) + 0.03 * np.sin(2 * np.pi * 100 * t)


def audio(seconds: float = 8.0) -> None:
    rng = np.random.default_rng(1)
    t = np.arange(int(SR * seconds)) / SR
    fr = 2950 / 60
    noise = lambda a: a * rng.normal(size=len(t))  # noqa: E731

    _write_wav(OUT / "pump_normal.wav", _machine_hum(t, fr) + noise(0.01))

    # outer-race defect: impacts at BPFO = 3.05 x fr, each ringing a 3.6 kHz structural resonance
    x = _machine_hum(t, fr) + noise(0.01)
    bpfo = 3.05 * fr
    ring = np.exp(-np.arange(int(0.004 * SR)) / (0.0008 * SR)) * np.sin(2 * np.pi * 3600 * np.arange(int(0.004 * SR)) / SR)
    for k in np.arange(0, seconds, 1 / bpfo):
        i = int((k + rng.normal(0, 0.0002)) * SR)
        if 0 <= i < len(x) - len(ring):
            x[i:i + len(ring)] += 0.35 * ring
    _write_wav(OUT / "pump_bearing_fault.wav", x)

    # cavitation: random broadband bursts (collapsing vapour bubbles)
    x = _machine_hum(t, fr) + noise(0.01)
    for i in rng.integers(0, len(t) - 40, size=int(seconds * 400)):
        x[i:i + 20] += rng.uniform(0.02, 0.12) * rng.normal(size=20)
    _write_wav(OUT / "pump_cavitation.wav", x)

    # misalignment on a 4-pole motor: 2x dominates 1x
    fr_m = 1480 / 60
    _write_wav(OUT / "motor_misalignment.wav", _machine_hum(t, fr_m, a1=0.02, a2=0.07) + noise(0.008))


def _font(size: int):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def images() -> None:
    # thermal image (ironbow-like palette) of a motor with a hot drive-end bearing
    w, h = 480, 320
    yy, xx = np.mgrid[0:h, 0:w]
    heat = 0.15 + 0.05 * np.sin(xx / 60)  # ambient
    body = (xx > 90) & (xx < 360) & (yy > 90) & (yy < 250)
    heat[body] = 0.45
    heat += 0.55 * np.exp(-(((xx - 370) ** 2) / (2 * 28**2) + ((yy - 170) ** 2) / (2 * 28**2)))  # DE bearing hotspot
    heat = np.clip(heat, 0, 1)
    stops = np.array([[0, 0, 0.1], [0.35, 0, 0.5], [0.8, 0.1, 0.3], [1, 0.5, 0], [1, 0.9, 0.2], [1, 1, 0.9]])
    pos = np.linspace(0, 1, len(stops))
    rgb = np.stack([np.interp(heat, pos, stops[:, c]) for c in range(3)], axis=-1)
    img = Image.fromarray((rgb * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2))
    d = ImageDraw.Draw(img)
    d.rectangle([8, 8, 190, 44], fill=(0, 0, 0))
    d.text((14, 12), "Max 92.4 °C", font=_font(24), fill=(255, 255, 255))
    img.save(OUT / "thermal_motor_bearing_hotspot.png")

    # compressor HMI alarm screen
    img = Image.new("RGB", (640, 300), (18, 22, 28))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 640, 54], fill=(200, 30, 30))
    d.text((20, 10), "PX-LOGIC   ALARM", font=_font(30), fill=(255, 255, 255))
    d.text((20, 90), "A-102  HIGH ELEMENT TEMP", font=_font(32), fill=(255, 200, 0))
    d.text((20, 150), "Discharge temp: 97 C", font=_font(28), fill=(230, 230, 230))
    d.text((20, 200), "Ambient: 44 C   Load: 92%", font=_font(24), fill=(170, 170, 170))
    img.save(OUT / "compressor_hmi_alarm_A-102.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    audio()
    images()
    print("Wrote", sorted(p.name for p in OUT.iterdir()))
