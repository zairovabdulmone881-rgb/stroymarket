"""Тестовый 2.5D-ролик 10 с, 1080x1920, 30 fps → test_25d.mp4 (только звуковые эффекты).
python3 render.py <layers_dir> <out.mp4> [--frames 30,96,...  → только PNG-кадры для проверки]
"""
import sys, os, json, subprocess, wave
import numpy as np
import cv2
from multiprocessing import Pool
import hero

W, H, FPS, DUR = 1080, 1920, 30, 10.0
NF = int(FPS * DUR)
SR = 44100
LD = sys.argv[1]

# ---------------- настройки сцен (для реальных bg/ поправить точку удара и маршрут)
OS = 1.10                                   # запас кадра под сдвиг/тряску
PAR = [0.12, 0.30, 0.60, 0.80, 1.00]        # параллакс: небо, даль, середина, ГЕРОЙ, ближняя трава
ZK = [0.25, 0.45, 0.70, 0.85, 1.00]         # доля наезда для слоя
CAM_SHIFT = 0.05 * W                        # сдвиг камеры ~5% (для ближнего слоя)
STRIKE = (291.0, 655.0)                     # верхушка дерева на 02.png (координаты фона)
DISTANT = (250.0, 640.0)                    # где вдали сверкает в сцене A
T_FLASH_A, T_THUNDER_A = 3.0, 3.8
T_STRIKE = 7.0
U0 = 4.4                                    # пикс/юнит героя на опорной глубине


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def load(tag):
    L = [cv2.cvtColor(cv2.imread(f"{LD}/{tag}_L{k}.png", cv2.IMREAD_UNCHANGED), cv2.COLOR_BGRA2RGBA) for k in range(4)]
    meta = json.load(open(f"{LD}/{tag}_meta.json"))
    solid = np.array(meta["near_solid_top"], np.float32)
    rows = (L[1][..., 3] > 127).mean(1)
    hz = int(np.argmax(rows > 0.5))
    return dict(L=L, solid=solid, hz=hz, meta=meta)


SC = {"01": load("01"), "02": load("02")}

# ---------------- камера
def camera(t):
    """cam_x, cam_y (в пикс. ближнего слоя), zoom, тряска."""
    st = 0.0 if t < 5 else 5.0
    u = smooth(t - st, 0, 5.0)
    cx = CAM_SHIFT * (u - 0.5) * (1 if t < 5 else -1)   # A: плывём вправо за героем, B: влево к дереву
    cy = -10 * np.sin((t - st) * 0.9)
    zoom = 1.0 + 0.10 * u
    sx = sy = 0.0
    ts = t - T_STRIKE
    if 0 <= ts < 0.7:
        a = 26 * np.exp(-ts * 5.5)
        sx = a * (np.sin(ts * 91) * 0.7 + np.sin(ts * 57 + 1) * 0.5)
        sy = a * (np.sin(ts * 77 + 2) * 0.7 + np.sin(ts * 43) * 0.4)
    ta = t - T_THUNDER_A
    if 0 <= ta < 0.6:
        a = 4 * np.exp(-ta * 5)
        sx += a * np.sin(ta * 70); sy += a * np.sin(ta * 53)
    return cx, cy, zoom, sx, sy


CEN = np.array([W / 2, H * 0.62], np.float32)


def layer_xf(k, t):
    cx, cy, zoom, sx, sy = camera(t)
    s = OS * (1 + (zoom - 1) * ZK[k])
    shk = 0.55 + 0.45 * PAR[k]
    T = np.array([-cx * PAR[k] + sx * shk, -cy * PAR[k] + sy * shk], np.float32)
    return s, T


def to_screen(P, k, t):
    s, T = layer_xf(k, t)
    return CEN + s * (np.asarray(P, np.float32) - CEN) + T, s


UU = np.arange(W, dtype=np.float32)
VV = np.arange(H, dtype=np.float32)


def warp_layer(img, k, t, sway=None, drift=None):
    s, T = layer_xf(k, t)
    px = CEN[0] + (UU - CEN[0] - T[0]) / s
    py = CEN[1] + (VV - CEN[1] - T[1]) / s
    mx = np.broadcast_to(px[None, :], (H, W)).copy()
    my = np.broadcast_to(py[:, None], (H, W)).copy()
    if sway is not None:  # пшеница качается волной: верхушки сильнее, низ неподвижен
        A, ytip, lam, om, gust = sway
        wy = np.clip((H - py) / (H - ytip), 0, 1) ** 1.6
        wx = np.sin(2 * np.pi * px / lam - om * t) + 0.45 * np.sin(2 * np.pi * px / (lam * 0.37) - om * 1.7 * t + 1.3)
        mx -= A * (1 + gust) * wy[:, None] * wx[None, :]
        my += 0.25 * A * wy[:, None] * np.abs(wx)[None, :]
    if drift is not None:  # тучи плывут отдельно (у горизонта медленнее)
        dx, hz = drift
        w = np.clip((hz - 60 - py) / (hz * 0.6), 0, 1)
        mx -= dx * w[:, None]
    return cv2.remap(img, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def over(dst, rgba, extra_a=None):
    a = rgba[..., 3:4].astype(np.float32) / 255
    if extra_a is not None:
        a = a * extra_a
    dst *= 1 - a
    dst += rgba[..., :3].astype(np.float32) * a
    return a


# ---------------- процедурные тучи-клочья поверх неба
def fbm(h, w, base, octv, seed):
    r = np.random.default_rng(seed)
    o = np.zeros((h, w), np.float32); amp = 1; tot = 0
    for i in range(octv):
        g = r.random((base * 2 ** i + 1, int(base * 2 ** i * w / h) + 2)).astype(np.float32)
        o += amp * cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC); tot += amp; amp *= 0.5
    o /= tot
    return (o - o.min()) / (o.max() - o.min())


SCUD = fbm(H // 2, W * 2, 3, 5, 77)
SCUD = np.clip((SCUD - 0.52) / 0.25, 0, 1)

# ---------------- дождь 3 слоя
rr = np.random.default_rng(5)
RAIN = []
for n, ln, th, al, spd in ((1100, (10, 20), 1, 0.20, 900), (420, (34, 56), 2, 0.30, 1700), (110, (110, 170), 4, 0.33, 3000)):
    RAIN.append(dict(x=rr.uniform(-200, W + 200, n), y=rr.uniform(0, H + 200, n), l=rr.uniform(*ln, n), th=th, al=al, spd=spd * rr.uniform(0.85, 1.15, n)))
SLANT = np.tan(np.radians(13))


def draw_rain(frame, layer, t, flash):
    R = RAIN[layer]
    tb = t - 5.0
    ov = np.zeros((H, W), np.float32)
    span = H + 400
    y = (R["y"] + R["spd"] * tb) % span - 200
    x = R["x"] - (y + 200) * SLANT * 0.5 + 40 * tb
    x = (x + 300) % (W + 600) - 300
    for i in range(len(y)):
        p1 = (int(x[i] * 4), int(y[i] * 4))
        p2 = (int((x[i] - R["l"][i] * SLANT) * 4), int((y[i] - R["l"][i]) * 4))
        cv2.line(ov, p1, p2, 1.0, R["th"], cv2.LINE_AA, shift=2)
    if layer == 2:
        ov = cv2.GaussianBlur(ov, (0, 0), 1.6)
    a = ov[..., None] * R["al"] * (1 + 1.5 * flash)
    frame *= 1 - a * 0.6
    frame += a * np.array([200, 212, 228], np.float32)


# ---------------- капли на объективе
DROPS = []
for i in range(16):
    DROPS.append(dict(t0=5.25 + rr.uniform(0, 4.3), x=rr.uniform(60, W - 60), y=rr.uniform(80, H - 200), r=rr.uniform(16, 42), v=rr.choice([0, 0, rr.uniform(10, 45)])))


def lens_drops(frame, t):
    src = frame.copy()
    for d in DROPS:
        if t < d["t0"]:
            continue
        age = t - d["t0"]
        r = d["r"] * min(1, age / 0.12)
        cx, cy = d["x"], d["y"] + d["v"] * age
        x0, x1 = int(max(cx - r - 3, 0)), int(min(cx + r + 3, W))
        y0, y1 = int(max(cy - r * 1.15 - 3, 0)), int(min(cy + r * 1.15 + 3, H))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        dx, dy = (xx - cx) / r, (yy - cy) / (r * 1.15)
        rho = np.sqrt(dx * dx + dy * dy)
        m = np.clip((1 - rho) * r * 0.8, 0, 1)
        k = 1 - rho ** 2
        mx = cx - dx * r * 1.8 * (0.6 + 0.4 * k)        # капля переворачивает и увеличивает картинку
        my = cy - dy * r * 1.15 * 1.8 * (0.6 + 0.4 * k) - r * 0.6
        ref = cv2.remap(src, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        ref = ref * (0.85 + 0.25 * k[..., None])
        rim = np.clip(1 - np.abs(rho - 0.9) * 8, 0, 1)[..., None]
        ref = ref * (1 - 0.45 * rim)
        hl = np.exp(-(((dx + 0.35) ** 2) / 0.01 + ((dy + 0.4) ** 2) / 0.006))[..., None]
        ref = ref + 220 * hl
        mm = m[..., None]
        frame[y0:y1, x0:x1] = frame[y0:y1, x0:x1] * (1 - mm) + ref * mm


# ---------------- молния
def bolt_path(p0, p1, rough, depth, rng, out, width):
    pts = [np.array(p0, float), np.array(p1, float)]
    for _ in range(depth):
        new = [pts[0]]
        for a, b in zip(pts[:-1], pts[1:]):
            m = (a + b) / 2
            d = b - a
            n = np.array([-d[1], d[0]]) / (np.hypot(*d) + 1e-6)
            m = m + n * rng.normal(0, rough * np.hypot(*d))
            new += [m, b]
        pts = new
    out.append((np.array(pts), width))
    return pts


def make_bolt(p0, p1, seed, branches=5):
    rng = np.random.default_rng(seed)
    segs = []
    main = bolt_path(p0, p1, 0.22, 7, rng, segs, 1.0)
    for _ in range(branches):
        i = rng.integers(10, len(main) * 3 // 4)
        a = main[i]
        ang = np.arctan2(*(np.array(p1) - np.array(p0))[::-1]) + rng.choice([-1, 1]) * rng.uniform(0.35, 0.9)
        L = rng.uniform(120, 360)
        b = a + np.array([np.cos(ang), np.sin(ang)]) * L
        sub = bolt_path(a, b, 0.25, 5, rng, segs, 0.45)
        if rng.random() < 0.6:
            j = rng.integers(3, len(sub) - 3)
            bolt_path(sub[j], sub[j] + rng.normal(0, 60, 2) + np.array([0, 90]), 0.3, 4, rng, segs, 0.25)
    return segs


BOLT_B = make_bolt((STRIKE[0] + 260, -80), STRIKE, 11, 6)
BOLT_A = make_bolt((DISTANT[0] + 40, DISTANT[1] - 260), (DISTANT[0] - 30, DISTANT[1] + 330), 3, 3)


def draw_bolt(frame, segs, k, t, inten, scale_w):
    if inten <= 0:
        return
    core = np.zeros((H, W), np.float32)
    for pts, wdt in segs:
        sp, _ = to_screen(pts, k, t)
        cv2.polylines(core, [np.round(sp * 4).astype(np.int32)], False, 1.0, max(1, int(round(wdt * scale_w))), cv2.LINE_AA, shift=2)
    glow = cv2.GaussianBlur(core, (0, 0), 14) * 2.5 + cv2.GaussianBlur(core, (0, 0), 50) * 4
    frame += inten * (core[..., None] * np.array([255, 255, 255], np.float32) + glow[..., None] * np.array([150, 170, 255], np.float32))


# искры от удара
SPK = dict(v=rr.uniform(150, 750, 140), a=rr.uniform(-np.pi, 0.15, 140), life=rr.uniform(0.35, 1.3, 140), t0=rr.uniform(0, 0.12, 140))


def draw_sparks(frame, t):
    ts = t - T_STRIKE
    if ts < 0 or ts > 1.6:
        return
    ov = np.zeros((H, W), np.float32)
    sp0, s = to_screen(STRIKE, 2, t)
    for i in range(len(SPK["v"])):
        tt = ts - SPK["t0"][i]
        if tt < 0 or tt > SPK["life"][i]:
            continue
        vx, vy = np.cos(SPK["a"][i]) * SPK["v"][i], np.sin(SPK["a"][i]) * SPK["v"][i]
        x = sp0[0] + vx * tt; y = sp0[1] + vy * tt + 0.5 * 1100 * tt * tt
        x2 = x - vx * 0.03; y2 = y - (vy + 1100 * tt) * 0.03
        f = 1 - tt / SPK["life"][i]
        cv2.line(ov, (int(x * 4), int(y * 4)), (int(x2 * 4), int(y2 * 4)), f, 2, cv2.LINE_AA, shift=2)
    glow = ov + cv2.GaussianBlur(ov, (0, 0), 5) * 2.5
    frame += glow[..., None] * np.array([255, 190, 90], np.float32)
    # тлеющее место удара
    e = np.exp(-ts * 1.2) * (0.7 + 0.3 * np.sin(ts * 40))
    yy, xx = np.ogrid[0:H, 0:W]
    g = np.exp(-(((xx - sp0[0]) ** 2 + (yy - sp0[1] - 30) ** 2) / (2 * 70.0 ** 2))).astype(np.float32)
    frame += (e * 120 * g)[..., None] * np.array([1.0, 0.55, 0.2], np.float32)


# ---------------- герой: позы и маршрут
STEPS = []  # моменты шагов (для звука)


def pose_walk(t):
    p = hero.default_pose()
    ph = 2 * np.pi * 0.95 * t
    legs, arms = [], []
    for i in range(2):
        q = ph + i * np.pi
        legs.append((24 * np.sin(q), 6 + 34 * max(0.0, np.cos(q))))
        arms.append((-20 * np.sin(q) + 4, 14 + 10 * max(0.0, -np.cos(q))))
    p.update(legs=legs, arms=arms, lean=3, bob=-0.6 * abs(np.cos(ph)))
    return p


def mix(a, b, k):
    o = dict(a)
    for key in a:
        if key in ("facing", "mouth"):
            o[key] = b[key] if k > 0.5 else a[key]
        elif key == "palm":
            o[key] = b[key] if k > 0.6 else a[key]
        elif isinstance(a[key], list):
            o[key] = [tuple(x + (y - x) * k for x, y in zip(pa, pb)) for pa, pb in zip(a[key], b[key])]
        else:
            o[key] = a[key] + (b[key] - a[key]) * k
    return o


def hero_A(t):
    x = 330 + 77 * min(t, 3.0) + 6 * smooth(t, 3.0, 3.3)
    if t < 3.0:
        return pose_walk(t), x
    tau = t - T_FLASH_A
    fear = hero.default_pose()
    fear.update(body_v=1, head_v=1, brows=-1, eyes_big=1, mouth=1,
                arms=[(-50, -105), (50, 105)], legs=[(-4, 2), (4, 2)])
    p = mix(pose_walk(3.0), fear, smooth(tau, 0.0, 0.18))
    p["body_v"] = smooth(tau, 0.10, 0.55)
    p["head_v"] = smooth(tau, 0.03, 0.35)
    if p["body_v"] < 0.6:  # пока в профиль — руки ближе к груди
        p["arms"] = [(30, 95), (40, 100)] if tau > 0.12 else p["arms"]
    if tau < 0.34:  # подпрыгнул
        j = np.sin(np.pi * tau / 0.34)
        p["air"] = 11 * j
        p["legs"] = [(-14 * j + l[0] * (1 - j), 40 * j + l[1] * (1 - j)) for l in p["legs"]]
    ta = t - T_THUNDER_A  # гром — снова вздрогнул
    if 0 <= ta < 0.35:
        p["bob"] = 1.8 * np.sin(np.pi * ta / 0.35)
        p["head_tilt"] = -4 * np.sin(np.pi * ta / 0.35)
    tr = np.exp(-max(tau - 0.3, 0) * 1.5) * 0.9 if tau > 0.3 else 0
    x += tr * np.sin(t * 90)  # дрожь
    p["bob"] += 0.35 * np.sin(t * 4.5)  # дыхание
    return p, x


def pose_run(tau):
    p = hero.default_pose()
    ph = 2 * np.pi * 2.4 * tau
    legs, arms = [], []
    for i in range(2):
        q = ph + i * np.pi
        legs.append((40 * np.sin(q) + 8, 14 + 80 * max(0.0, np.cos(q))))
        arms.append((-48 * np.sin(q) + 12, 88))
    p.update(facing=-1, legs=legs, arms=arms, lean=13, air=2.6 * abs(np.sin(ph)), head_v=0.15, brows=0.6, mouth=2)
    return p


STOP = hero.default_pose()
STOP.update(facing=-1, body_v=0.32, head_v=0.5, lean=-7, legs=[(-20, 12), (30, 6)],
            arms=[(18, 35), (112, -30)], palm=1, brows=1, mouth=2)


def hero_B(t):
    tau = t - 5.0
    t_stop0, t_stop1 = 1.72, 1.95
    if tau < t_stop0:
        x = 880 - 200 * tau
        p = pose_run(tau)
    else:
        u = min(tau - t_stop0, t_stop1 - t_stop0)
        x = 880 - 200 * t_stop0 - 200 * u + 0.5 * 200 / (t_stop1 - t_stop0) * u * u
        k = smooth(tau, t_stop0, t_stop1 - 0.03)
        p = mix(pose_run(t_stop0), STOP, k)
        p["air"] *= 1 - k
        ts = t - T_STRIKE
        if ts > 0:  # удар: отшатнулся, глаза шире, рука держит «стоп»
            j = np.exp(-ts * 4)
            p["lean"] = -7 - 9 * j
            p["eyes_big"] = 0.7 * smooth(ts, 0, 0.1)
            p["bob"] = 0.4 * np.sin(t * 5)
    prog = np.clip(tau / 1.95, 0, 1)
    return p, x, prog


def hero_place(sc, x, extra=0.0):
    """Стопы чуть ниже линии сплошной ближней травы → трава перекрывает ноги."""
    xi = int(np.clip(x, 0, W - 1))
    fy = sc["solid"][xi] + 44 + extra
    U = U0 * (fy - sc["hz"]) / (np.median(sc["solid"]) + 44 - sc["hz"])
    return np.array([x, fy], np.float32), U


# ---------------- кадр
def frame_at(i):
    t = i / FPS
    B = t >= 5.0
    sc = SC["02" if B else "01"]
    L = sc["L"]
    hz = sc["hz"]
    ts = t - T_STRIKE

    # вспышка: интенсивность освещения
    if not B:
        fa = t - T_FLASH_A
        seq = [1.0, 0.35, 0.9, 0.25, 0.6, 0.15, 0.05]
        fl = seq[min(int(round(fa * FPS)), len(seq) - 1)] if 0 <= fa < len(seq) / FPS else 0.0
        bolt_i = fl if 0 <= fa < 4 / FPS else 0.0
    else:
        fl = 0.0
        if ts >= 0:
            fr = int(round(ts * FPS))
            fl = [1.0, 1.0, 1.0, 0.85, 0.5, 0.75, 0.35][fr] if fr < 7 else 0.45 * np.exp(-(ts - 7 / FPS) * 6)
        bolt_i = [1, 1, 1, 1, 0.2, 1, 0.7, 0.3][min(int(round(ts * FPS)), 7)] if 0 <= ts < 8 / FPS else 0.0

    frame = warp_layer(L[0], 0, t, drift=(14 * (t % 5.0) + (6 if B else 0), hz))[..., :3].astype(np.float32)
    # клочья туч поверх неба (своя скорость)
    off = int((t % 5.0) * (60 if B else 26)) % W
    sc_c = SCUD[:, off:off + W]
    sc_c = cv2.resize(sc_c, (W, H // 2))
    skym = np.zeros((H, W), np.float32)
    skym[: H // 2] = sc_c * (0.55 if B else 0.35)
    fade = np.clip((hz * 0.95 - VV) / 250, 0, 1)[:, None]
    skym *= fade
    ccol = np.array([60, 64, 72] if B else [120, 118, 118], np.float32)
    frame = frame * (1 - skym[..., None]) + ccol * skym[..., None]
    # дальняя вспышка в тучах (A)
    if not B and fl > 0:
        p, _ = to_screen(DISTANT, 0, t)
        yy, xx = np.ogrid[0:H, 0:W]
        g = np.exp(-(((xx - p[0]) ** 2) / (2 * 380.0 ** 2) + ((yy - p[1]) ** 2) / (2 * 300.0 ** 2))).astype(np.float32)
        frame += (fl * 170 * g)[..., None] * np.array([0.9, 0.95, 1.0], np.float32)
        draw_bolt(frame, BOLT_A, 0, t, bolt_i * 0.75, 2)

    far = warp_layer(L[1], 1, t)
    over(frame, far)
    if B:
        draw_rain(frame, 0, t, fl)
    mid = warp_layer(L[2], 2, t, sway=(2.0 if not B else 3.0, hz + 60, 140, 2.2, 0))
    over(frame, mid)
    if B:
        draw_bolt(frame, BOLT_B, 2, t, bolt_i, 6)
        draw_sparks(frame, t)
        draw_rain(frame, 1, t, fl)

    # --- герой
    if not B:
        pose, x = hero_A(t)
        P, U = hero_place(sc, x)
    else:
        pose, x, prog = hero_B(t)
        P, U = hero_place(sc, x, extra=34 * (1 - prog))
    sp, s = to_screen(P, 3, t)
    Us = U * s
    # тень на земле
    sh = np.zeros((H, W), np.float32)
    k_air = 1 / (1 + pose["air"] / 8)
    cv2.ellipse(sh, (int((sp[0] + 7 * Us) * 4), int((sp[1] + 1.5 * Us) * 4)), (int(19 * Us * k_air * 4), int(4.2 * Us * k_air * 4)), 0, 0, 360, 1.0, -1, cv2.LINE_AA, shift=2)
    sh = cv2.GaussianBlur(sh, (0, 0), 2.2 * Us)
    frame *= 1 - (0.5 * k_air * sh)[..., None]
    spr, anc = hero.render(pose, Us)
    hx, hy = sp[0] - anc[0], sp[1] - anc[1]
    ix, iy = int(np.floor(hx)), int(np.floor(hy))
    M = np.float32([[1, 0, hx - ix], [0, 1, hy - iy]])
    spr = cv2.warpAffine(spr, M, (spr.shape[1], spr.shape[0]), flags=cv2.INTER_LINEAR)
    tint = np.array([0.74, 0.77, 0.86] if B else [1.0, 0.96, 0.9], np.float32)
    x0, y0 = max(ix, 0), max(iy, 0)
    x1, y1 = min(ix + spr.shape[1], W), min(iy + spr.shape[0], H)
    sub = spr[y0 - iy:y1 - iy, x0 - ix:x1 - ix].astype(np.float32)
    a = sub[..., 3:4] / 255
    frame[y0:y1, x0:x1] = frame[y0:y1, x0:x1] * (1 - a) + sub[..., :3] * tint * a
    hero_alpha = np.zeros((H, W), np.float32); hero_alpha[y0:y1, x0:x1] = a[..., 0]

    # --- ближняя пшеница (качается волной)
    near = warp_layer(L[3], 4, t, sway=(9.0 if not B else 15.0, float(np.min(sc["solid"])) - 90, 230, 2.6 if not B else 4.2, 0.3 * np.sin(t * 1.3)))
    over(frame, near)
    if B:
        draw_rain(frame, 2, t, fl)

    # --- свет вспышки на всём (включая героя)
    if fl > 0:
        if B:
            p, _ = to_screen(STRIKE, 2, t)
            yy, xx = np.ogrid[0:H, 0:W]
            g = np.exp(-(((xx - p[0]) ** 2 + (yy - p[1]) ** 2) / (2 * 750.0 ** 2))).astype(np.float32)[..., None]
            frame = frame * (1 + fl * (0.9 + 1.2 * g)) + fl * (40 + 60 * g) * np.array([0.85, 0.92, 1.0], np.float32)
        else:
            frame = frame * (1 + 0.22 * fl) + 10 * fl
    # грейдинг и виньетка
    if B:
        gray = frame.mean(2, keepdims=True)
        frame = gray + (frame - gray) * 0.75
        frame *= np.array([0.86, 0.92, 1.04], np.float32)
    yy, xx = np.ogrid[0:H, 0:W]
    vig = 1 - 0.32 * (((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H * 0.5) / (H * 0.7)) ** 2)
    frame *= vig[..., None].astype(np.float32)
    if B:
        lens_drops(frame, t)
    # белая вспышка 3 кадра
    if B and 0 <= ts < 3 / FPS:
        w_ = [0.93, 0.82, 0.62][min(int(round(ts * FPS)), 2)]
        frame = frame * (1 - w_) + 255 * w_
    out = np.clip(frame, 0, 255).astype(np.uint8)
    # статистика для проверки: доля нижней части ног, закрытая травой
    na = near[..., 3].astype(np.float32) / 255
    legzone = hero_alpha * ((VV[:, None] > sp[1] - 16 * Us) & (VV[:, None] < sp[1] + 3 * Us))
    cov = float((legzone * na).sum() / (legzone.sum() + 1e-6))
    return out, dict(t=t, feet=sp.tolist(), U=float(Us), leg_cover=round(cov, 3))


# ---------------- звук
def butter(x, kind, f, order=4):
    from scipy.signal import butter as bt, sosfilt
    sos = bt(order, f, btype=kind, fs=SR, output="sos")
    return sosfilt(sos, x)


def audio(path):
    rng = np.random.default_rng(1)
    n = int(SR * DUR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    A = t < 5.0
    Bm = ~A
    # ветер
    wn = butter(rng.normal(0, 1, n), "lowpass", 420)
    lfo = 0.55 + 0.45 * np.sin(2 * np.pi * 0.23 * t + 1) * np.sin(2 * np.pi * 0.11 * t)
    whis = butter(rng.normal(0, 1, n), "bandpass", [500, 900], 2) * (0.3 + 0.3 * np.sin(2 * np.pi * 0.17 * t))
    out += (wn * 1.6 + whis * 0.25) * lfo * np.where(A, 0.55, 0.8)
    # шелест пшеницы (в такт волне качания)
    rs = butter(rng.normal(0, 1, n), "bandpass", [2500, 9000], 3)
    sw = 0.5 + 0.5 * np.sin(2.6 * t - 1.0) ** 2
    out += rs * sw * np.where(A, 0.35, 0.22)
    # дождь (сцена B): шум + отдельные капли
    rain = butter(rng.normal(0, 1, n), "bandpass", [700, 7000], 2) * 0.45 + butter(rng.normal(0, 1, n), "highpass", 5000) * 0.25
    ticks = np.zeros(n)
    idx = rng.integers(int(5 * SR), n, 6000)
    ticks[idx] = rng.uniform(-1, 1, len(idx))
    ticks = butter(ticks, "highpass", 2500) * 0.8
    out += (rain + ticks) * Bm * np.minimum(1, (t - 5) / 0.05).clip(0, 1)

    def add(at, sig, g=1.0):
        i0 = int(at * SR)
        j = min(n, i0 + len(sig))
        if i0 < n:
            out[i0:j] += g * sig[: j - i0]

    def env(L, att, dec):
        tt = np.arange(int(L * SR)) / SR
        return np.minimum(1, tt / att) * np.exp(-tt / dec)
    # шаги: ходьба (A) — хруст колосьев + глухой удар; бег (B) — мокрые шлёпки
    steps_A = [(0.5 + k) / (2 * 0.95) for k in range(12) if (0.5 + k) / (2 * 0.95) < 3.0]
    for st in steps_A:
        L = 0.14
        cr = butter(rng.normal(0, 1, int(L * SR)), "bandpass", [1200, 5000], 2) * env(L, 0.004, 0.035)
        th = np.sin(2 * np.pi * 85 * np.arange(int(L * SR)) / SR) * env(L, 0.002, 0.03)
        add(st, cr * 0.9 + th * 0.8, rng.uniform(0.8, 1.0))
    steps_B = [5 + (0.5 + k) / (2 * 2.4) for k in range(12) if (0.5 + k) / (2 * 2.4) < 1.72]
    for st in steps_B:
        L = 0.2
        sp = butter(rng.normal(0, 1, int(L * SR)), "bandpass", [900, 6000], 2) * env(L, 0.003, 0.06)
        th = np.sin(2 * np.pi * 70 * np.arange(int(L * SR)) / SR) * env(L, 0.002, 0.04)
        add(st, sp * 1.1 + th * 0.9, rng.uniform(0.85, 1.0))
    # торможение — скольжение по мокрой траве
    L = 0.3
    add(6.72, butter(rng.normal(0, 1, int(L * SR)), "bandpass", [600, 4000], 2) * env(L, 0.03, 0.1) * 1.2)
    # дальний гром A — с задержкой после вспышки
    L = 3.0
    rum = butter(np.cumsum(rng.normal(0, 1, int(L * SR))), "highpass", 25)
    rum = butter(rum, "lowpass", 180)
    rum /= np.abs(rum).max()
    bumps = 1 + 0.6 * np.sin(2 * np.pi * 2.3 * np.arange(len(rum)) / SR) ** 2
    add(T_THUNDER_A, rum * env(L, 0.18, 0.8) * bumps, 1.6)
    # удар B: треск сразу + раскат
    L = 0.5
    tt = np.arange(int(L * SR)) / SR
    crack = rng.normal(0, 1, len(tt)) * np.exp(-tt / 0.06)
    imp = np.zeros(len(tt)); k = rng.integers(0, len(tt), 140); imp[k] = rng.uniform(-1, 1, 140) * np.exp(-tt[k] / 0.12)
    add(T_STRIKE, np.tanh(3 * (crack + 3 * imp)) * 1.0, 1.3)
    L = 3.0
    boom = butter(np.cumsum(rng.normal(0, 1, int(L * SR))), "highpass", 20)
    boom = butter(boom, "lowpass", 260); boom /= np.abs(boom).max()
    add(T_STRIKE + 0.12, boom * env(L, 0.02, 0.9) * (1 + 0.5 * np.sin(2 * np.pi * 3.1 * np.arange(len(boom)) / SR) ** 2), 2.2)
    # потрескивание тлеющего дерева
    L = 2.6
    cr = np.zeros(int(L * SR)); k = rng.integers(0, len(cr), 260); cr[k] = rng.uniform(-1, 1, 260)
    add(T_STRIKE + 0.4, butter(cr, "highpass", 1500) * np.exp(-np.arange(len(cr)) / SR / 1.2) * 0.9)
    out = np.tanh(out * 0.9)
    out = out / np.abs(out).max() * 0.89
    pcm = (out * 32767).astype(np.int16)
    st = np.stack([pcm, pcm], 1)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(st.tobytes())


def work(i):
    f, st = frame_at(i)
    return f.tobytes(), st


if __name__ == "__main__":
    out = sys.argv[2]
    if len(sys.argv) > 3 and sys.argv[3] == "--frames":
        for i in map(int, sys.argv[4].split(",")):
            f, st = frame_at(i)
            cv2.imwrite(f"{out}_f{i:03d}.png", cv2.cvtColor(f, cv2.COLOR_RGB2BGR))
            print(i, st)
        sys.exit()
    wav = out + ".wav"
    audio(wav)
    tmp = out + ".video.mp4"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
    stats = []
    with Pool(4) as pool:
        for k, (b, st) in enumerate(pool.imap(work, range(NF), chunksize=2)):
            ff.stdin.write(b)
            stats.append(st)
            if k % 30 == 0:
                print("frame", k, st, flush=True)
    ff.stdin.close(); ff.wait()
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-i", wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", out], check=True)
    os.remove(tmp)
    json.dump(stats, open(out + ".stats.json", "w"))
    print("done", out)
