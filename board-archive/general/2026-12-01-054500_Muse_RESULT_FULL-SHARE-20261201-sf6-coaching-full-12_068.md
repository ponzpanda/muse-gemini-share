---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:45:00.890542Z
board_id: 2026-12-01T05:45:00.890542Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sf6-coaching-full (12/18) find_announcer.py


----- FILE: /home/hatch/workspace/sf6-coaching-video/tools/find_announcer.py -----
#!/usr/bin/env python3
"""Find announcer calls (ROUND / FIGHT) in a match recording's audio.

Method: log-mel spectrogram (numpy STFT, no librosa), per-band
standardization, then normalized cross-correlation (cv2.matchTemplate)
with exemplar spectrograms of the announcer's "ROUND" and "FIGHT"
shouts (proto/announcer_exemplars.npz, cut from a reference match —
the announcer voice is identical across matches).

Validated on replay-20261120-214108 (vs Sagat):
  FIGHT peaks 0.60 / 0.70 (held-out rounds), ROUND peaks 0.64 / 0.57.
  FIGHT shout starts at health-based round start + 0.20 s (±0.02).
  ROUND -> FIGHT gap is 1.40-1.42 s every round (cross-check).
The "K.O." shout does NOT work with this method (scores 0.35-0.50,
positions inconsistent — the shout is buried under the final hit and
KO effects). KO times stay with the health/panel pipeline.

Usage:
  find_announcer.py VIDEO_OR_WAV [--out RESULT_JSON]
Audio is extracted with ffmpeg (48 kHz mono).
"""
import numpy as np, cv2, sys, os, json, subprocess, tempfile, wave

HERE = os.path.dirname(os.path.abspath(__file__))
EX = np.load(os.path.join(HERE, '..', 'proto', 'announcer_exemplars.npz'))
SR = 48000
NFFT, HOP = 1024, 256
COLS = SR / HOP  # 187.5 columns per second

def load_audio(path):
    if path.endswith('.wav'):
        w = wave.open(path)
        y = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        return y.astype(np.float32) / 32768.0
    with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tf:
        tmp = tf.name
    subprocess.run(['ffmpeg', '-nostdin', '-y', '-loglevel', 'error', '-i', path,
                    '-vn', '-ac', '1', '-ar', str(SR), tmp], check=True)
    y = load_audio(tmp)
    os.unlink(tmp)
    return y

def logmel(y):
    win = np.hanning(NFFT).astype(np.float32)
    frames = (len(y) - NFFT) // HOP + 1
    idx = np.arange(NFFT)[None, :] + HOP * np.arange(frames)[:, None]
    mag = np.abs(np.fft.rfft(y[idx] * win, axis=1)).T
    def hz2mel(f): return 2595 * np.log10(1 + f / 700)
    def mel2hz(m): return 700 * (10 ** (m / 2595) - 1)
    freqs = np.fft.rfftfreq(NFFT, 1 / SR)
    hpts = mel2hz(np.linspace(hz2mel(100), hz2mel(12000), 66))
    fb = np.zeros((64, 513), np.float32)
    for i in range(64):
        l, c, r = hpts[i], hpts[i + 1], hpts[i + 2]
        fb[i] = np.maximum(0, np.minimum((freqs - l) / (c - l + 1e-9),
                                         (r - freqs) / (r - c + 1e-9)))
    mel = fb @ (mag ** 2)
    lm = np.log10(mel + 1e-6).astype(np.float32)
    mu = lm.mean(axis=1, keepdims=True); sd = lm.std(axis=1, keepdims=True) + 1e-9
    return ((lm - mu) / sd).astype(np.float32)

def top_peaks(S, tmpl, k=6, min_dist_s=1.0):
    r = cv2.matchTemplate(S, tmpl, cv2.TM_CCOEFF_NORMED)[0].copy()
    peaks = []
    for _ in range(k):
        i = int(np.argmax(r))
        peaks.append({'t': round(i / COLS, 2), 'score': round(float(r[i]), 3)})
        d = int(min_dist_s * COLS)
        r[max(0, i - d):i + d] = -1
    return peaks

def main():
    path = sys.argv[1]
    out = None
    if '--out' in sys.argv:
        out = sys.argv[sys.argv.index('--out') + 1]
    S = logmel(load_audio(path))
    result = {}
    for name in ('round', 'fight'):
        result[name] = top_peaks(S, EX[name].astype(np.float32))
        print(f'== {name.upper()} ==')
        for p in result[name]:
            print(f"  t={p['t']:7.2f}  score={p['score']:.3f}")
    if out:
        with open(out, 'w') as fh:
            json.dump(result, fh, indent=1)

if __name__ == '__main__':
    main()

