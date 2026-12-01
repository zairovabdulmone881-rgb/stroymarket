"""Временные фоны для теста, если в bg/ нет 01.png / 02.png.
Рисует поле пшеницы перед грозой (01) и поле с одиноким деревом в ливень (02).
Запуск: python3 make_placeholder_bg.py <out_dir>
"""
import sys, os
import numpy as np
import cv2

W, H = 1080, 1920
rng = np.random.default_rng(7)


def fbm(h, w, base=4, octaves=6, seed=0):
    r = np.random.default_rng(seed)
    out = np.zeros((h, w), np.float32)
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        gh, gw = base * 2 ** o, base * 2 ** o
        g = r.random((gh + 1, int(gw * w / h) + 2)).astype(np.float32)
        out += amp * cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC)
        tot += amp
        amp *= 0.5
    out /= tot
    return (out - out.min()) / (out.max() - out.min() + 1e-6)


def lerp(a, b, t):
    a = np.asarray(a, np.float32); b = np.asarray(b, np.float32)
    return a + (b - a) * t


def sky(top, hor, hz, dark_left, seed):
    y = np.linspace(0, 1, hz)[:, None, None]
    img = lerp(np.array(top, np.float32), np.array(hor, np.float32), y ** 1.3)
    img = np.repeat(img, W, axis=1)
    n = fbm(hz, W, base=3, octaves=6, seed=seed)
    yy = np.linspace(0, 1, hz)[:, None]
    xx = np.linspace(0, 1, W)[None, :]
    bias = 0.28 * (1 - yy) + dark_left * 0.25 * np.exp(-((xx - 0.25) ** 2) / 0.08) * np.exp(-((yy - 0.55) ** 2) / 0.1)
    c = np.clip((n + bias - 0.52) / 0.18, 0, 1)
    c = cv2.GaussianBlur(c, (0, 0), 2)
    shifted = np.roll(c, 14, axis=0)
    shifted[:14] = c[:14]
    hi = np.clip(c - shifted, 0, 1)  # верхние края туч светлее
    body = lerp(np.array(hor, np.float32) * 0.85, np.array(top, np.float32) * 0.8, 0.5)
    cloud = body[None, None] * (0.75 + 0.35 * n[..., None]) + 90 * hi[..., None]
    img = img * (1 - c[..., None]) + cloud * c[..., None]
    return img


def field(img, hz, far_col, near_col, nstrokes, seed):
    r = np.random.default_rng(seed)
    y = np.linspace(0, 1, H - hz)[:, None, None]
    img[hz:] = lerp(np.array(far_col, np.float32), np.array(near_col, np.float32), y ** 0.8)
    for _ in range(nstrokes):
        yy = hz + int((H - hz) * r.random() ** 0.7)
        t = (yy - hz) / (H - hz)
        x = r.integers(-10, W + 10)
        ln = int(2 + 26 * t)
        col = np.array(lerp(far_col, near_col, t)) * r.uniform(0.7, 1.25)
        cv2.line(img, (x, yy), (x + r.integers(-2, 3), yy - ln), col.tolist(), max(1, int(3 * t)), cv2.LINE_AA)
    return img


def near_wheat(img, top_lo, top_hi, col, seed, n=900, left_boost=0.0):
    r = np.random.default_rng(seed)
    # плотная масса у низа кадра
    base_top = int(top_hi + 40)
    g = np.linspace(0, 1, H - base_top)[:, None, None]
    dark = np.array(col, np.float32) * 0.55
    mass = lerp(np.array(col, np.float32) * 0.9, dark, g)
    tex = fbm(H - base_top, W, base=8, octaves=4, seed=seed)[..., None]
    img[base_top:] = mass * (0.8 + 0.4 * tex)
    stalks = []
    for _ in range(n):
        x = r.uniform(-20, W + 20)
        lb = left_boost * max(0, 1 - x / (W * 0.6))
        ty = r.uniform(top_lo - lb, top_hi) if r.random() < 0.6 else r.uniform(top_hi, H - 120)
        stalks.append((ty, x))
    stalks.sort()
    for ty, x in stalks:
        ty = int(ty)
        bend = r.uniform(-25, 25)
        c = np.array(col) * r.uniform(0.75, 1.2)
        pts = []
        for k in range(12):
            t = k / 11
            yy = H + 10 - (H + 10 - ty) * t
            xx = x + bend * t ** 2
            pts.append((xx, yy))
        pts = np.array(pts, np.int32)
        cv2.polylines(img, [pts], False, (c * 0.35).tolist(), 6, cv2.LINE_AA)
        cv2.polylines(img, [pts], False, (c * 0.85).tolist(), 3, cv2.LINE_AA)
        # колос
        ex, ey = pts[-1]
        ang = np.arctan2(bend * 2, -(H - ty))
        for k in range(7):
            px = ex + np.sin(ang) * k * 9
            py = ey + 12 - k * 9
            for s in (-1, 1):
                cv2.ellipse(img, (int(px + s * 4), int(py)), (5, 8), np.degrees(ang) + s * 20, 0, 360, (c * 0.3).tolist(), -1, cv2.LINE_AA)
                cv2.ellipse(img, (int(px + s * 4), int(py)), (3, 6), np.degrees(ang) + s * 20, 0, 360, (c * 1.05).tolist(), -1, cv2.LINE_AA)
    return img


def hills(img, hz, col, seed, amp=60):
    r = np.random.default_rng(seed)
    prof = cv2.resize(r.random((1, 9)).astype(np.float32), (W, 1), interpolation=cv2.INTER_CUBIC)[0]
    prof2 = cv2.resize(r.random((1, 60)).astype(np.float32), (W, 1), interpolation=cv2.INTER_CUBIC)[0]
    ytop = hz - 12 - amp * prof - 14 * prof2
    yy = np.arange(H)[:, None]
    m = (yy >= ytop[None, :]) & (yy < hz + 6)
    tex = fbm(H, W, base=10, octaves=3, seed=seed + 1)[..., None]
    img[:] = np.where(m[..., None], np.array(col, np.float32) * (0.85 + 0.3 * tex), img)
    return img


def tree(img, bx, by, scale, seed):
    r = np.random.default_rng(seed)
    trunk = (38, 30, 26)
    pts = np.array([[bx - 22 * scale, by], [bx - 10 * scale, by - 220 * scale], [bx + 12 * scale, by - 220 * scale], [bx + 26 * scale, by]], np.int32)
    cv2.fillPoly(img, [pts], trunk, cv2.LINE_AA)
    for a, l in [(-0.9, 150), (0.8, 170), (-0.4, 200), (0.3, 190), (-1.3, 110), (1.2, 120)]:
        x0, y0 = bx, by - 190 * scale
        x1, y1 = x0 + np.sin(a) * l * scale, y0 - np.cos(a) * l * scale
        cv2.line(img, (int(x0), int(y0)), (int(x1), int(y1)), trunk, int(10 * scale), cv2.LINE_AA)
    cy = by - 300 * scale
    blobs = [(r.normal(0, 85), r.normal(0, 45), r.uniform(28, 55)) for _ in range(70)]
    for dx, dy, rad in sorted(blobs, key=lambda b: b[1]):
        c = np.array((34, 52, 36)) * r.uniform(0.7, 1.25)
        cv2.circle(img, (int(bx + dx * scale), int(cy + dy * scale)), int(rad * scale), (c * 0.6).tolist(), -1, cv2.LINE_AA)
        cv2.circle(img, (int(bx + dx * scale - 8), int(cy + dy * scale - 8)), int(rad * scale * 0.85), c.tolist(), -1, cv2.LINE_AA)
    return img


def make01():
    hz = int(0.47 * H)
    img = np.zeros((H, W, 3), np.float32)
    img[:hz] = sky((52, 62, 84), (200, 184, 150), hz, dark_left=1.0, seed=3)
    img = field(img, hz, (176, 160, 112), (214, 168, 72), 60000, 11)
    img = hills(img, hz, (92, 106, 116), 5, amp=50)
    img = near_wheat(img, 0.655 * H, 0.75 * H, (222, 172, 70), 21)
    return img


def make02():
    hz = int(0.45 * H)
    img = np.zeros((H, W, 3), np.float32)
    img[:hz] = sky((26, 30, 40), (98, 104, 108), hz, dark_left=0.6, seed=9)
    img = field(img, hz, (96, 100, 82), (132, 124, 72), 60000, 12)
    img = hills(img, hz, (52, 62, 66), 6, amp=40)
    img = tree(img, int(0.27 * W), int(0.585 * H), 1.15, 4)
    img = near_wheat(img, 0.67 * H, 0.76 * H, (150, 136, 74), 22, left_boost=40)
    return img


if __name__ == "__main__":
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    for name, f in (("01.png", make01), ("02.png", make02)):
        p = os.path.join(out, name)
        if not os.path.exists(p):
            im = np.clip(f(), 0, 255).astype(np.uint8)
            im = cv2.GaussianBlur(im, (0, 0), 0.6)
            cv2.imwrite(p, im[..., ::-1])
            print("wrote", p)
