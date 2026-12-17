"""Audio evidence: acoustic condition analysis (offline, numpy/scipy) + optional speech-to-text.

Acoustic analysis of a machine recording (phone mic held near the bearing housing is enough for a first look):
  * level, crest factor, kurtosis          - impulsiveness (rolling-element defects produce periodic impacts)
  * envelope spectrum (2-8 kHz band)        - the classic bearing-diagnosis technique: demodulate the resonance band
                                              and look for impact repetition rates; matched against BPFO/BPFI estimates
                                              derived from the machine's running speed
  * running-speed harmonics 1x / 2x         - unbalance / misalignment hints
  * spectral flatness + high-band energy    - broadband crackle typical of cavitation, or grinding
Speech: a technician's voice note is transcribed (OpenAI / Groq Whisper, or local faster-whisper if installed)
and its text goes through the same entity linking as typed descriptions - any Indian language Whisper supports.
"""
from __future__ import annotations

import io
import logging
import shutil
import subprocess
import wave

import numpy as np
from scipy import signal as sps
from scipy.stats import kurtosis

from app.config import settings
from app.ml.bearings import orders as bearing_orders

log = logging.getLogger(__name__)
MAX_SECONDS = 30

NAMES = {"BPFO": "BPFO (outer race)", "BPFI": "BPFI (inner race)", "BSF": "BSF (ball)"}


def load_audio(data: bytes, filename: str = "audio.wav") -> tuple[np.ndarray, int]:
    try:
        with wave.open(io.BytesIO(data)) as w:
            sr, ch, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
            raw = w.readframes(min(n, sr * MAX_SECONDS))
        if width == 3:
            b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
            x = ((b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)) << 8) >> 8
            x = x / 2**23
        else:
            dtype = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
            x = np.frombuffer(raw, dtype).astype(np.float64)
            x = (x - 128) / 128 if width == 1 else x / float(2 ** (8 * width - 1))
        x = x.reshape(-1, ch).mean(axis=1)
        return x.astype(np.float32), sr
    except (wave.Error, EOFError, KeyError, ValueError):
        pass
    if not shutil.which("ffmpeg"):
        raise ValueError("Only WAV is supported without ffmpeg installed (convert to .wav or install ffmpeg)")
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-t", str(MAX_SECONDS), "-ac", "1", "-ar", "16000",
         "-f", "s16le", "pipe:1"], input=data, capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        raise ValueError(f"Could not decode audio {filename}: {proc.stderr.decode()[:200]}")
    return (np.frombuffer(proc.stdout, np.int16) / 32768.0).astype(np.float32), 16000


def _amp_at(freqs: np.ndarray, psd: np.ndarray, f: float, tol: float = 0.03) -> float:
    m = (freqs >= f * (1 - tol)) & (freqs <= f * (1 + tol))
    return float(psd[m].max()) if m.any() else 0.0


def analyse(x: np.ndarray, sr: int, rpm: float | None = None, bearing: str | None = None) -> dict:
    """bearing: designation (e.g. '6309 C3') -> exact defect frequencies; None -> typical deep-groove orders."""
    x = x - np.mean(x)
    if len(x) < sr // 2:
        raise ValueError("Recording too short (need at least 0.5 s)")
    rms = float(np.sqrt(np.mean(x**2))) or 1e-9
    feats: dict = {
        "duration_s": round(len(x) / sr, 1), "sample_rate": sr,
        "rms_dbfs": round(20 * np.log10(rms), 1), "crest_factor": round(float(np.max(np.abs(x)) / rms), 2),
        "kurtosis": round(float(kurtosis(x, fisher=False)), 2),
    }
    freqs, psd = sps.welch(x, sr, nperseg=min(8192, len(x)))
    psd_n = psd / (psd.sum() or 1)
    feats["dominant_hz"] = round(float(freqs[np.argmax(psd)]), 1)
    feats["spectral_centroid_hz"] = round(float((freqs * psd_n).sum()), 0)
    feats["spectral_flatness"] = round(float(np.exp(np.mean(np.log(psd + 1e-20))) / (np.mean(psd) + 1e-20)), 3)
    nyq = sr / 2
    feats["energy_low_lt500"] = round(float(psd_n[freqs < 500].sum()), 3)
    feats["energy_mid_500_2k"] = round(float(psd_n[(freqs >= 500) & (freqs < 2000)].sum()), 3)
    feats["energy_high_gt2k"] = round(float(psd_n[freqs >= 2000].sum()), 3)

    # envelope analysis in the resonance band
    lo, hi = min(2000, nyq * 0.3), min(8000, nyq * 0.9)
    env_peak = None
    if hi > lo * 1.2:
        sos = sps.butter(4, [lo, hi], btype="bandpass", fs=sr, output="sos")
        env = np.abs(sps.hilbert(sps.sosfiltfilt(sos, x)))
        env = env - env.mean()
        ef, ep = sps.welch(env, sr, nperseg=min(16384, len(env)))
        band = (ef >= 5) & (ef <= 500)
        if band.any():
            i = np.argmax(ep[band])
            peak_f, peak_p = float(ef[band][i]), float(ep[band][i])
            prominence = peak_p / (float(np.median(ep[band])) or 1e-20)
            env_peak = {"freq_hz": round(peak_f, 1), "prominence": round(prominence, 1)}
            feats["envelope_peak"] = env_peak

    if rpm and rpm > 0:
        fr = rpm / 60
        a1, a2 = _amp_at(freqs, psd, fr), _amp_at(freqs, psd, 2 * fr)
        feats["running_speed_hz"] = round(fr, 2)
        feats["ratio_2x_to_1x"] = round(a2 / a1, 2) if a1 else None
        ords = bearing_orders(bearing)
        feats["bearing"] = bearing or "typical deep-groove (unknown bearing)"
        feats["defect_frequencies_hz"] = {k: round(v * fr, 1) for k, v in ords.items()}
        if env_peak and env_peak["prominence"] > 10:
            for key in ("BPFO", "BPFI", "BSF"):
                order = ords[key] * (2 if key == "BSF" else 1)  # ball defects strike both races: 2 x BSF
                for h in (1, 2):
                    if abs(env_peak["freq_hz"] - h * order * fr) <= 0.06 * h * order * fr:
                        feats["bearing_match"] = f"{NAMES[key]}{' 2nd harmonic' if h == 2 else ''} ≈ {h * order:.2f}× running speed"
                        break
                if "bearing_match" in feats:
                    break
    return feats


def symptoms_from_features(f: dict) -> list[tuple[str, float, str]]:
    """(symptom key, confidence, explanation)"""
    out = []
    env = f.get("envelope_peak") or {}
    structured = f["spectral_flatness"] < 0.25  # periodic impacts are tonal-ish; random crackle (cavitation) is flat
    impulsive = structured and (f["kurtosis"] > 5 or f["crest_factor"] > 6 or env.get("prominence", 0) > 25)
    if f.get("bearing_match") and env.get("prominence", 0) > 10:
        out.append(("impulsive_noise", 0.9, f"Periodic impacts: envelope peak {env['freq_hz']} Hz matches {f['bearing_match']}"))
        out.append(("noise_grinding", 0.6, "Bearing-defect signature in the high-frequency resonance band"))
    elif impulsive:
        out.append(("impulsive_noise", 0.65, f"Impulsive signal (kurtosis {f['kurtosis']}, crest factor {f['crest_factor']})"))
    if f["spectral_flatness"] > 0.25 and f["energy_high_gt2k"] > 0.35 and not f.get("bearing_match"):
        if 3.5 < f["kurtosis"] <= 12:
            out.append(("cavitation_noise", 0.6, f"Random broadband crackle (flatness {f['spectral_flatness']}, {f['energy_high_gt2k']:.0%} energy > 2 kHz)"))
        else:
            out.append(("noise_grinding", 0.5, f"Broadband high-frequency noise ({f['energy_high_gt2k']:.0%} energy > 2 kHz)"))
    if f.get("ratio_2x_to_1x") and f["ratio_2x_to_1x"] > 1.5:
        out.append(("axial_vibration", 0.45, f"2× running speed dominates 1× (ratio {f['ratio_2x_to_1x']}) - typical of misalignment"))
    return out


def transcribe(data: bytes, filename: str) -> tuple[str | None, str]:
    """Returns (transcript or None, engine used / reason)."""
    if settings.transcription == "none":
        return None, "disabled"
    import httpx

    targets = []
    if settings.groq_api_key:
        targets.append(("groq whisper-large-v3", "https://api.groq.com/openai/v1", settings.groq_api_key, "whisper-large-v3"))
    if settings.openai_api_key:
        targets.append(("openai whisper-1", settings.openai_base_url, settings.openai_api_key, "whisper-1"))
    for name, base, key, model in targets:
        try:
            from app.llm.providers import _post

            r = _post(f"{base.rstrip('/')}/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                           files={"file": (filename, data)}, data={"model": model}, timeout=120)
            r.raise_for_status()
            return r.json().get("text", "").strip() or None, name
        except httpx.HTTPError as e:
            log.warning("Transcription via %s failed: %s", name, e)
    try:
        from faster_whisper import WhisperModel  # optional local STT

        x, sr = load_audio(data, filename)
        if sr != 16000:
            x = sps.resample_poly(x, 16000, sr).astype(np.float32)
        segs, _ = WhisperModel("small", device="cpu", compute_type="int8").transcribe(x)
        return " ".join(s.text for s in segs).strip() or None, "faster-whisper small (local)"
    except ImportError:
        return None, "no speech-to-text configured (set GROQ_API_KEY / OPENAI_API_KEY or pip install faster-whisper)"
