"""Spectrogram contact sheet of audio/sfx/*.wav (visual sanity check: nothing here listens)."""
import glob, os, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.signal import stft
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audio_common import read_wav, AUDIO
files = sorted(glob.glob(os.path.join(AUDIO, sys.argv[1] if len(sys.argv) > 1 else 'sfx', '*.wav')))
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(AUDIO, 'analysis', 'sfx_spectrograms.png')
cols, cw, chh = 4, 460, 170
rows = (len(files) + cols - 1) // cols
im = Image.new('RGB', (cols * cw, rows * chh), 'white'); dr = ImageDraw.Draw(im)
font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial.ttf', 12)
for i, fp in enumerate(files):
    x, sr = read_wav(fp); m = x.mean(1)
    dur = len(m) / sr
    f, t, Z = stft(m, sr, nperseg=1024, noverlap=768)
    S = 20 * np.log10(np.abs(Z) + 1e-9); S -= S.max()
    S = np.clip((S + 80) / 80, 0, 1)
    # log-frequency rows 50 Hz..20 kHz
    fr = np.geomspace(50, 20000, chh - 24)
    rowsel = np.searchsorted(f, fr).clip(0, len(f) - 1)
    img = S[rowsel][::-1]
    img = (255 * (1 - img)).astype(np.uint8)
    tile = Image.fromarray(img).resize((cw - 10, chh - 24))
    cx, cy = (i % cols) * cw, (i // cols) * chh
    im.paste(tile.convert('RGB'), (cx + 5, cy + 20))
    dr.text((cx + 5, cy + 4), f"{os.path.basename(fp)}  {dur:.2f}s", fill=(0, 0, 0), font=font)
    for hz in (100, 1000, 10000):
        yy = cy + 20 + int((1 - np.log(hz / 50) / np.log(20000 / 50)) * (chh - 24))
        dr.line([(cx + 5, yy), (cx + 12, yy)], fill=(255, 0, 0)); dr.text((cx + 14, yy - 6), f"{hz if hz < 1000 else str(hz // 1000) + 'k'}", fill=(200, 0, 0), font=font)
im.save(out); print(out, len(files))
