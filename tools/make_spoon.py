#!/usr/bin/env python3
"""Paint the wooden spoon for Hide the Spoon (assets/spoon/).

A beech kitchen spoon, 36 cm long (a big one, so it reads on screen), lying
flat on the floor. It is a height field in centimetres (a rounded handle that
swells towards the neck, an oval bowl with a dished top), turned to each of
ANGLES on the floor, projected through the house's 2:1 camera (a 60 cm tile
edge is (56, 28) px) at SS times size, shaded with the rooms' light (key from
the upper left, a soft oiled-wood sheen, darker end grain and a little
staining in the bowl), then downsampled and given the soft dark painted
outline and contact shadow the other sprites have.

Output:
    spoon_<i>.png       on the floor, i = 0..len(ANGLES)-1 (the opposite
                        camera uses (i + 3) % 6: the same spoon turned round)
    spoon_big.png       a large one for the menus and the win screen
    spoon.json          frame sizes and the floor point under the middle

    python3 tools/make_spoon.py
"""
import json
import math
import os

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "assets", "spoon")
SS = 4
ANGLES = (15, 75, 135, 195, 255, 315)       # degrees on the floor, house axes
PX_CM = (56 / 60, 28 / 60)                  # screen px per cm along house x (and y, mirrored)
Z_PX_CM = 0.95                              # screen px per cm of height
LENGTH = 36.0
LIGHT = np.array([-0.55, -0.25, 0.80])
LIGHT /= np.linalg.norm(LIGHT)
WOOD = np.array([222, 172, 112], np.float32)       # beech
GRAIN = np.array([178, 124, 74], np.float32)
END = np.array([150, 100, 58], np.float32)
LINE = (40, 24, 14)


def height(u, v):
    """Top of the spoon (cm above the floor) at spoon-local u (along, 0 at the
    handle end) and v (across); 0 off the spoon. Also returns a stain amount."""
    h = np.zeros_like(u)
    # handle: an elliptical rod, 1.0 cm half-width at the end, 1.35 by the neck
    t = np.clip(u / 25.0, 0, 1)
    w = 1.0 + 0.35 * t ** 1.6
    w = np.where(u < 1.2, w * np.sqrt(np.clip(1 - ((1.2 - u) / 1.2) ** 2, 0, 1)), w)   # rounded end
    q = np.clip(1 - (v / np.maximum(w, 1e-3)) ** 2, 0, None)
    hh = np.where((u >= 0) & (u <= 25.4), 1.45 * np.sqrt(q), 0)
    h = np.maximum(h, hh)
    # neck: widens into the bowl
    t2 = np.clip((u - 24.6) / 1.5, 0, 1)
    wn = 1.35 + 0.7 * t2 ** 2
    qn = np.clip(1 - (v / wn) ** 2, 0, None)
    hn = np.where((u >= 24.6) & (u <= 25.5), (1.45 - 0.2 * t2) * np.sqrt(qn), 0)
    h = np.maximum(h, hn)
    # bowl: an oval, dished on top
    a, b, uc = 5.6, 3.7, 30.6
    r = np.sqrt(((u - uc) / a) ** 2 + (v / b) ** 2)
    shell = 2.0 * np.sqrt(np.clip(1 - r ** 4, 0, None))
    dip = 1.35 * np.clip(1 - (r / 0.84) ** 2, 0, None)
    hb = np.where(r <= 1, shell - dip, 0)
    h = np.maximum(h, hb)
    stain = np.clip(1 - (r / 0.8) ** 2, 0, 1) * (r <= 1)
    return h, stain, r


def render(angle_deg, scale):
    """RGBA image (PIL) and the anchor (px) of the spoon's middle on the floor."""
    step = 0.06 if scale <= SS else 0.025
    us = np.arange(-0.5, LENGTH + 0.5, step)
    vs = np.arange(-4.2, 4.2, step)
    U, V = np.meshgrid(us, vs, indexing="ij")
    H, stain, rb = height(U, V)
    mask = H > 0.02
    # normals from the height field
    gu, gv = np.gradient(H, step, step)
    n = np.stack([-gu, -gv, np.ones_like(H)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    # spoon-local -> house floor (cm), centred on the middle of the spoon
    th = math.radians(angle_deg)
    c, s = math.cos(th), math.sin(th)
    lu, lv = U - LENGTH / 2, V
    wx, wy = lu * c - lv * s, lu * s + lv * c
    nx = n[..., 0] * c - n[..., 1] * s
    ny = n[..., 0] * s + n[..., 1] * c
    nw = np.stack([nx, ny, n[..., 2]], -1)
    # light: key, a little ambient, a soft sheen
    lam = np.clip((nw * LIGHT).sum(-1), 0, 1)
    half = LIGHT + np.array([0.45, 0.45, 0.77])
    half /= np.linalg.norm(half)
    spec = np.clip((nw * half).sum(-1), 0, 1) ** 26
    # grain: long lines along the spoon, wobbling a little; end grain in the bowl
    wob = np.sin(U * 0.35 + 1.3) * 0.6 + np.sin(U * 1.7) * 0.15
    g = 0.5 + 0.5 * np.sin((V + wob) * 7.0)
    g = g ** 6
    col = WOOD[None, None] * (1 - 0.55 * g[..., None]) + GRAIN[None, None] * (0.55 * g[..., None])
    ring = (0.5 + 0.5 * np.sin(rb * 22.0)) ** 8 * (rb < 1) * 0.35
    col = col * (1 - ring[..., None]) + END[None, None] * ring[..., None]
    col = col * (1 - 0.18 * stain[..., None])
    shade = 0.52 + 0.58 * lam
    col = col * shade[..., None] + 255 * 0.32 * spec[..., None]
    side = col * 0.70
    # project
    k = scale
    sx = (wx * PX_CM[0] - wy * PX_CM[0]) * k
    sy = (wx * PX_CM[1] + wy * PX_CM[1]) * k
    ztop = H * Z_PX_CM * k
    sel = mask
    sx, sy, ztop = sx[sel], sy[sel], ztop[sel]
    col, side = col[sel], side[sel]
    depth = (wx + wy)[sel]
    pad = 6 * k
    x0, x1 = sx.min() - pad, sx.max() + pad
    y0, y1 = (sy - ztop).min() - pad, sy.max() + pad
    W, Hh = int(math.ceil(x1 - x0)), int(math.ceil(y1 - y0))
    W += (-W) % k
    Hh += (-Hh) % k
    img = np.zeros((Hh, W, 4), np.float32)
    zb = np.full((Hh, W), -1e9, np.float32)
    px = np.round(sx - x0).astype(int)
    gy = sy - y0
    nz = int(math.ceil(ztop.max())) + 1
    # sides first then tops, each a column from the floor up, z-buffered by depth
    entries = []
    for dz in range(nz + 1):
        sel2 = ztop >= dz
        yy = np.round(gy[sel2] - dz).astype(int)
        top = (ztop[sel2] - dz) < 1.0
        c2 = np.where(top[:, None], col[sel2], side[sel2])
        entries.append((px[sel2], yy, depth[sel2] + dz * 1e-4 + top * 1e-3, c2))
    for xs, ys, ds, cs in entries:
        for ox in (0, 1):
            for oy in (0, 1):
                xx, yy2 = xs + ox, ys + oy
                ok = (xx >= 0) & (xx < W) & (yy2 >= 0) & (yy2 < Hh)
                xx, yy2, d2, c3 = xx[ok], yy2[ok], ds[ok], cs[ok]
                order = np.argsort(d2)
                xx, yy2, d2, c3 = xx[order], yy2[order], d2[order], c3[order]
                cur = zb[yy2, xx]
                win = d2 >= cur
                zb[yy2[win], xx[win]] = d2[win]
                img[yy2[win], xx[win], :3] = c3[win]
                img[yy2[win], xx[win], 3] = 255
    pil = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGBA")
    ax, ay = -x0, -y0
    return pil, (ax, ay)


def finish(pil, anchor, down):
    """Downsample, add the painted outline and a soft contact shadow."""
    W, H = pil.size
    small = pil.resize((W // down, H // down), Image.LANCZOS) if down > 1 else pil
    a = small.split()[3]
    o = 2 if down == 1 else 1
    grow = a.filter(ImageFilter.MaxFilter(2 * o + 1))
    out = Image.new("RGBA", small.size, (0, 0, 0, 0))
    # contact shadow: the silhouette, a touch lower, blurred
    sh = Image.new("RGBA", small.size, (20, 12, 8, 0))
    sa = a.transform(a.size, Image.AFFINE, (1, 0, -1 * o, 0, 1, -2 * o)).filter(ImageFilter.GaussianBlur(1.6 * o))
    sh.putalpha(sa.point(lambda p: int(p * 0.45)))
    out = Image.alpha_composite(out, sh)
    line = Image.new("RGBA", small.size, (*LINE, 0))
    line.putalpha(grow.point(lambda p: int(p * 0.78)))
    out = Image.alpha_composite(out, line)
    out = Image.alpha_composite(out, small)
    return out, (anchor[0] / down, anchor[1] / down)


def main():
    os.makedirs(OUT, exist_ok=True)
    meta = {"angles": list(ANGLES), "frames": [], "length_cm": LENGTH}
    for i, a in enumerate(ANGLES):
        pil, anc = render(a, SS)
        img, anc = finish(pil, anc, SS)
        img.save(os.path.join(OUT, f"spoon_{i}.png"))
        meta["frames"].append({"size": list(img.size), "anchor": [round(anc[0], 1), round(anc[1], 1)]})
    pil, anc = render(200, 12)
    img, anc = finish(pil, anc, 2)
    img.save(os.path.join(OUT, "spoon_big.png"))
    meta["big"] = {"size": list(img.size), "anchor": [round(anc[0], 1), round(anc[1], 1)]}
    with open(os.path.join(OUT, "spoon.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
