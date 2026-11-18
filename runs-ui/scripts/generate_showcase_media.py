#!/usr/bin/env python3
"""Generate the synthetic media used by the public demo (`?demo=1`).

Deterministic: rerunning produces the same files in
runs-ui/fixtures/showcase/. Requires numpy and Pillow (both in the project
.venv). Nothing here is real experiment output.
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / 'fixtures/showcase'
INK, PAPER, MUTE = (17, 17, 17), (255, 255, 255), (74, 74, 74)
# Paul Tol BuRd, colour-blind safe diverging map.
BURD = ['#2166AC', '#4393C3', '#92C5DE', '#D1E5F0', '#F7F7F7', '#FDDBC7', '#F4A582', '#D6604D', '#B2182B']


def lut(stops, n=256):
    rgb = np.array([[int(s[i:i + 2], 16) for i in (1, 3, 5)] for s in stops], float)
    x = np.linspace(0, len(stops) - 1, n)
    return np.stack([np.interp(x, np.arange(len(stops)), rgb[:, c]) for c in range(3)], 1).astype(np.uint8)


DIVERGING = lut(BURD)
GIF_PALETTE = Image.new('P', (1, 1))
GIF_PALETTE.putpalette([v for i in range(24) for v in DIVERGING[round(i * 255 / 23)]] + [*INK, *PAPER, *MUTE] + [0] * 3 * (256 - 27))


def smooth_noise(rng, n, scale):
    """Periodic random field with energy below wavenumber `scale`."""
    k = np.fft.fftfreq(n) * n
    kk = np.sqrt(k[:, None] ** 2 + k[None, :] ** 2)
    spectrum = (rng.standard_normal((n, n)) + 1j * rng.standard_normal((n, n))) * np.exp(-(kk / scale) ** 2)
    field = np.fft.ifft2(spectrum).real
    return field / (np.abs(field).max() + 1e-9)


def vorticity(t, n=128):
    """Co-rotating periodic vortices plus a slowly drifting shear layer."""
    y, x = np.mgrid[0:n, 0:n] / n
    field = 0.35 * np.sin(2 * np.pi * (y + 0.05 * np.sin(2 * np.pi * (x + 0.15 * t))))
    for k, (sign, radius, phase) in enumerate([(1, .22, 0), (-1, .22, np.pi), (1, .12, 1.3), (-1, .14, 4.1)]):
        cx = .5 + radius * np.cos(phase + 0.9 * t * (1 + .2 * k))
        cy = .5 + radius * np.sin(phase + 0.9 * t * (1 + .2 * k))
        dx = (x - cx + .5) % 1 - .5
        dy = (y - cy + .5) % 1 - .5
        field += sign * np.exp(-(dx ** 2 + dy ** 2) / (2 * (.055 + .01 * k) ** 2))
    return np.clip(field / 1.4, -1, 1)


def diverging(field, scale=2, levels=256):
    # Fewer levels (banded contours) keep the animated GIFs small.
    index = np.clip(np.round((field + 1) / 2 * (levels - 1)) * (255 / (levels - 1)), 0, 255).astype(np.uint8)
    return Image.fromarray(DIVERGING[index]).resize((field.shape[1] * scale, field.shape[0] * scale), Image.NEAREST)


def labelled(panels, labels, title=None):
    gap, band = 6, 16
    width = sum(p.width for p in panels) + gap * (len(panels) - 1)
    top = band + (band if title else 0)
    canvas = Image.new('RGB', (width, panels[0].height + top), PAPER)
    draw = ImageDraw.Draw(canvas)
    if title:
        draw.text((0, 2), title, fill=INK)
    x = 0
    for panel, label in zip(panels, labels):
        draw.text((x, top - band + 3), label, fill=MUTE)
        canvas.paste(panel, (x, top))
        draw.rectangle([x, top, x + panel.width - 1, top + panel.height - 1], outline=INK)
        x += panel.width + gap
    return canvas


def fluid():
    rng = np.random.default_rng(7)
    error_shape = smooth_noise(rng, 128, 6)
    for level, amp in enumerate([.75, .45, .28, .16, .09, .05]):
        ref = vorticity(1.0)
        pred = np.clip(vorticity(1.0 + amp * .15) + amp * error_shape, -1, 1)
        err = np.abs(pred - ref)
        gray = Image.fromarray((255 - np.clip(err / .8, 0, 1) * 230).astype(np.uint8)).convert('RGB').resize((256, 256), Image.NEAREST)
        image = labelled([diverging(ref), diverging(pred), gray], ['REFERENCE', 'PREDICTION', f'|ERROR|  mean {err.mean():.3f}'])
        image.save(OUT / f'fluid/vorticity-{level}.png', optimize=True)
    for level, amp in enumerate([.5, .08]):
        frames = []
        drift = smooth_noise(np.random.default_rng(11 + level), 128, 5)
        for i in range(36):
            t = 1 + i * .06
            ref = vorticity(t)
            pred = np.clip(vorticity(t * (1 + amp * .08)) + amp * (i / 35) * drift, -1, 1)
            frame = labelled([diverging(ref, levels=24), diverging(pred, levels=24)], ['REFERENCE', f'PREDICTION  t={i:02d}'])
            frames.append(frame.quantize(palette=GIF_PALETTE, dither=Image.Dither.NONE))
        frames[0].save(OUT / f'fluid/rollout-{level}.gif', save_all=True, append_images=frames[1:], duration=90, loop=0, optimize=True)


def scene(rng, n=32):
    """A tiny procedural picture: sky, horizon, a disc and a block."""
    y, x = np.mgrid[0:n, 0:n] / n
    sky, ground, disc, block = (rng.uniform(.2, 1, 3) for _ in range(4))
    horizon = rng.uniform(.45, .75)
    image = np.where((y > horizon)[..., None], ground * (.6 + .4 * y[..., None]), sky * (1 - .4 * y[..., None]))
    cx, cy, r = rng.uniform(.2, .8), rng.uniform(.15, .45), rng.uniform(.08, .18)
    image = np.where((((x - cx) ** 2 + (y - cy) ** 2) < r * r)[..., None], disc, image)
    bx, bw, bh = rng.uniform(.1, .7), rng.uniform(.12, .3), rng.uniform(.1, .3)
    inside = (x > bx) & (x < bx + bw) & (y > horizon - bh) & (y < horizon + .02)
    return np.where(inside[..., None], block, image)


def blur(image, passes):
    for _ in range(passes):
        image = (image + np.roll(image, 1, 0) + np.roll(image, -1, 0) + np.roll(image, 1, 1) + np.roll(image, -1, 1)) / 5
    return image


def diffusion():
    rng = np.random.default_rng(3)
    scenes = [scene(rng) for _ in range(16)]
    noise = [rng.standard_normal((32, 32, 3)) for _ in range(16)]
    # Early checkpoints: grey, blurred and grainy; later ones: sharp scenes.
    for level, (alpha, passes, grain) in enumerate([(.25, 6, .45), (.5, 4, .28), (.7, 3, .16), (.85, 2, .08), (.95, 1, .04), (1, 0, .015)]):
        tiles = []
        for img, eps in zip(scenes, noise):
            x = alpha * blur(img, passes) + (1 - alpha) * .5 + grain * eps.mean(axis=2, keepdims=True) + grain * .3 * eps
            tiles.append(Image.fromarray((np.clip(x, 0, 1) * 255).astype(np.uint8)).resize((64, 64), Image.NEAREST))
        grid = Image.new('RGB', (4 * 64 + 3 * 3, 4 * 64 + 3 * 3), PAPER)
        for i, tile in enumerate(tiles):
            grid.paste(tile, ((i % 4) * 67, (i // 4) * 67))
        grid.save(OUT / f'diffusion/samples-{level}.png', optimize=True)


def cartpole():
    for level, (growth, wobble, drift) in enumerate([(.11, .0, .9), (.0, .22, .45), (-.05, .05, .1)]):
        frames = []
        theta, x = .05, 0.0
        for i in range(48):
            t = i / 8
            if level == 0:
                theta = min(1.45, .05 * np.exp(growth * i * 3))
            else:
                theta = (wobble + .04) * np.exp(growth * t) * np.sin(2.2 * t + .4)
            x = drift * np.sin(.8 * t)
            img = Image.new('RGB', (240, 120), PAPER)
            d = ImageDraw.Draw(img)
            d.line([(10, 92), (230, 92)], fill=MUTE, width=1)
            cx = 120 + x * 70
            d.rectangle([cx - 18, 80, cx + 18, 92], outline=INK, fill=(230, 230, 230))
            tip = (cx + 60 * np.sin(theta), 80 - 60 * np.cos(theta))
            d.line([(cx, 80), tip], fill=INK, width=4)
            d.text((6, 4), f'EVAL  t={i:02d}', fill=MUTE)
            if level == 0 and theta > 1.2:
                d.text((180, 4), 'FELL', fill=INK)
            frames.append(img.quantize(colors=16, dither=Image.Dither.NONE))
        frames[0].save(OUT / f'rl/cartpole-{level}.gif', save_all=True, append_images=frames[1:], duration=80, loop=0, optimize=True)


def main():
    for sub in ('fluid', 'diffusion', 'rl'):
        (OUT / sub).mkdir(parents=True, exist_ok=True)
    fluid()
    diffusion()
    cartpole()
    total = sum(p.stat().st_size for p in OUT.rglob('*') if p.is_file())
    print(f'wrote {sum(1 for p in OUT.rglob("*") if p.is_file())} files, {total / 1e6:.2f} MB to {OUT}')


if __name__ == '__main__':
    main()
