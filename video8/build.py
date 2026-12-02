#!/usr/bin/env python3
"""Сборка final_video_8.mp4 «Ты провалился под лёд»: 1080x1920, 30 fps, H.264 + AAC.
Тот же код, что video7/build.py (final_video_7.mp4); сцены — scenario8.txt, картинки — imgs8/.
Пауза между сценами 0.15 с; цель 35–45 с. Лёгкий снег сверху в 01, 04, 07–09.
Движение: 01 — резкий наезд на пролом и тряска в момент треска; 02 — пузырьки и покачивание кадра, как на воде;
остальные — плавный наезд 1.00 → 1.10.
Без музыки: голос + звуковые эффекты (Freesound CC0, см. sfx_real/CREDITS.txt).
Запуск: python3 video8/tts.py --force && python3 video8/build.py [--frames DIR]"""
import json, os, re, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from script import SCENES
import sfx

ROOT = os.path.dirname(HERE)
W, H, FPS, SR = 1080, 1920, 30, 48000
FONT = os.path.join(ROOT, "fonts", "Montserrat_900Black.ttf")
FS, STROKE = 92, 12
SUB_CX, SUB_CY = 540, 1250
SUB_MAXW = 760          # центр 540 и пустые правые 160 px → блок не шире 2·(920−540)
YELLOW, RED, WHITE = (255, 210, 26), (255, 43, 28), (255, 255, 255)
GAP, LAST_TAIL = 0.15, 1.0
IMG_DIR = "imgs8"
OUT = os.path.join(ROOT, sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "final_video_8.mp4")
N = int(sys.argv[sys.argv.index("--upto") + 1]) if "--upto" in sys.argv else len(SCENES)   # --upto K: черновик первых K сцен


def ease(x):
    x = min(1.0, max(0.0, x)); return x * x * (3 - 2 * x)


# ---------------- тайминг ----------------
voices = [json.load(open(os.path.join(HERE, "voice", f"{n:02d}.json"))) for n in range(1, N + 1)]
# паузы между предложениями: тишину длиннее 0.32 с укорачиваем до 0.32 с (внутри фраз ничего не режется)
SIL_KEEP = 0.24
VOICE_PCM = []
for n, v in enumerate(voices, 1):
    a = sfx.load_from(os.path.join(HERE, "voice", f"{n:02d}.wav"))
    hop = int(0.01 * SR); k = len(a) // hop
    rmsdb = 20 * np.log10(np.sqrt((a[:k * hop].reshape(k, hop) ** 2).mean(1)) + 1e-9)
    quiet = rmsdb < rmsdb.max() - 42
    cuts = []                                              # (начало, длина вырезки) в секундах
    ws = v["words"]
    for w0, w1 in zip(ws, ws[1:]):
        if w1["t0"] - w0["t1"] < 0.45: continue
        lo, hi = int((w0["t1"] - 0.05) / 0.01), int((w1["t0"] + 0.05) / 0.01)
        best, run, bs = (0, 0), 0, 0
        for j in range(max(0, lo), min(k, hi)):
            if quiet[j]:
                if run == 0: bs = j
                run += 1
                if run > best[1]: best = (bs, run)
            else: run = 0
        dur = best[1] * 0.01
        if dur > SIL_KEEP + 0.05:
            cut = dur - SIL_KEEP
            cuts.append((best[0] * 0.01 + SIL_KEEP / 2, cut))
    out, pos = [], 0
    for c0, cl in cuts:
        i0, i1 = int(c0 * SR), int((c0 + cl) * SR)
        x = 64; seg = a[pos:i0].copy(); nxt = a[i1:i1 + x]
        if len(seg) > x and len(nxt) == x:                 # короткий кроссфейд на стыке
            r = np.linspace(0, 1, x, dtype=np.float32); seg[-x:] = seg[-x:] * (1 - r) + nxt * r; i1 += x
        out.append(seg); pos = i1
    out.append(a[pos:])
    a2 = np.concatenate(out)
    def shift(t):
        s = 0.0
        for c0, cl in cuts:
            if t >= c0 + cl: s += cl
            elif t > c0: s += t - c0
        return t - s
    for w in ws: w["t0"], w["t1"] = round(shift(w["t0"]), 3), round(shift(w["t1"]), 3)
    v["dur"] = round(len(a2) / SR, 3)
    VOICE_PCM.append(a2)
    print("tight", n, "cut %.2f s" % sum(c for _, c in cuts), flush=True)
# темп голоса: ускоряем (atempo, тон не меняется) ровно настолько, чтобы полный ролик был ≤ TARGET с
TARGET, MAX_TEMPO = 44.7, 1.23
_raw = sum(v["dur"] for v in voices)
TEMPO = 1.0 if N < len(SCENES) else min(MAX_TEMPO, max(1.0, _raw / (TARGET - GAP * N - LAST_TAIL)))
if "--tempo" in sys.argv: TEMPO = float(sys.argv[sys.argv.index("--tempo") + 1])
for v in voices:
    v["dur"] = round(v["dur"] / TEMPO, 3)
    for w in v["words"]: w["t0"], w["t1"] = w["t0"] / TEMPO, w["t1"] / TEMPO
print("tempo %.3f" % TEMPO, flush=True)
durs = []
for i, v in enumerate(voices):
    d = v["dur"] + GAP
    if i == N - 1: d += LAST_TAIL
    durs.append(d)
starts = np.concatenate([[0], np.cumsum(durs)[:-1]])
TOTAL = float(sum(durs))
NF = int(round(TOTAL * FPS))


def word_t(i, prefix):
    return [w for w in voices[i]["words"] if w["w"].lower().strip("«»").startswith(prefix)][0]["t0"]


# ---------------- слова → фразы субтитров ----------------
def tokens(text):
    out = []
    for m in re.finditer(r"[\w][\w\-]*", text):
        tail = text[m.end():m.end() + 3]
        out.append((m.group(0), bool(re.match(r"\s*[.,:!?…—»]", tail))))
    return out


def chunks_for(i):
    sc, words = SCENES[i], voices[i]["words"]
    toks = tokens(sc["text"])
    assert len(toks) == len(words), (i, toks, [w["w"] for w in words])
    assert len(toks) == len(sc["disp"])
    keys = [k.lower() for k in sc["keys"]]
    items = []
    for (tok, brk), w, (disp, num) in zip(toks, words, sc["disp"]):
        if disp == "":                                    # слово внутри {…|число}: голос есть, в субтитре скрыто
            items[-1]["t1"], items[-1]["brk"] = w["t1"], brk
            continue
        items.append({"w": (disp or tok).upper(), "t0": w["t0"], "t1": w["t1"], "brk": brk,
                      "key": num or tok.lower() in keys, "num": num})
    groups, cur = [], []
    for k, it in enumerate(items):
        if it["num"] and len(cur) >= 2:                   # число начинает новый блок вместе со следующим словом
            groups.append(cur); cur = []
        cur.append(it)
        nxt = items[k + 1] if k + 1 < len(items) else None
        if it["num"] and not it["brk"] and nxt is not None:   # число не отрываем от следующего слова
            continue
        if it["brk"] or len(cur) >= 3 or nxt is None or nxt["t0"] - it["t1"] > 0.3:
            groups.append(cur); cur = []
    for k in range(len(groups) - 1):                      # короткий предлог в конце блока — к следующему слову
        g = groups[k]
        if len(g) > 1 and len(g[-1]["w"]) <= 2 and not g[-1]["brk"] and len(groups[k + 1]) < 3:
            groups[k + 1].insert(0, g.pop())
    return groups


font_cache = {}
def font(sz):
    if sz not in font_cache: font_cache[sz] = ImageFont.truetype(FONT, sz)
    return font_cache[sz]


def word_sprite(text, color, sz):
    f = font(sz)
    l, t, r, b = f.getbbox(text, stroke_width=STROKE)
    pad = 18
    im = Image.new("RGBA", (r - l + 2 * pad, b - t + 2 * pad), (0, 0, 0, 0))
    sh = Image.new("L", im.size, 0)
    ImageDraw.Draw(sh).text((pad - l, pad - t), text, font=f, fill=255, stroke_width=STROKE + 4)
    sh = sh.filter(ImageFilter.GaussianBlur(9)).point(lambda v: int(v * 0.75))
    im.putalpha(sh)
    ImageDraw.Draw(im).text((pad - l, pad - t), text, font=f, fill=color, stroke_width=STROKE, stroke_fill=(0, 0, 0))
    return im


GAP_K, LINE_K = 0.18, 1.12
def text_w(spr):
    return spr.width - 36


def layout(group, accent, sz=FS):
    """слова целиком (без переносов), центр (540, 1250), ≤ 2 строк, строка ≤ SUB_MAXW"""
    spr = [word_sprite(it["w"], accent if it["key"] else WHITE, sz) for it in group]
    gap, lh = int(sz * GAP_K), int(sz * LINE_K)
    if max(text_w(x) for x in spr) > SUB_MAXW:
        return None
    lines = [[0]]
    for j in range(1, len(spr)):
        lw = sum(text_w(spr[q]) for q in lines[-1]) + gap * len(lines[-1]) + text_w(spr[j])
        if lw > SUB_MAXW: lines.append([j])
        else: lines[-1].append(j)
    if len(lines) > 2:
        return None
    widths = [sum(text_w(spr[q]) for q in ln) + gap * (len(ln) - 1) for ln in lines]
    y0 = SUB_CY - lh * len(lines) / 2
    out = []
    for li, ln in enumerate(lines):
        x = SUB_CX - widths[li] / 2
        for j in ln:
            out.append((j, spr[j], (x + text_w(spr[j]) / 2, y0 + li * lh + lh / 2)))
            x += text_w(spr[j]) + gap
    return out


def fit_groups(groups, accent):
    res, stack = [], list(groups)
    while stack:
        g = stack.pop(0)
        lay = layout(g, accent)
        if lay is None:
            if len(g) > 1:                                   # сначала делим фразу (не оставляя предлог в конце)
                m = (len(g) + 1) // 2
                if len(g[m - 1]["w"]) <= 2 and m > 1 and layout(g[m - 1:], accent) is not None:
                    m -= 1
                while m > 1 and g[m - 1]["num"]: m -= 1          # число остаётся со следующим словом
                stack = [g[:m], g[m:]] + stack
                continue
            for sz in range(FS - 2, 40, -2):                 # одно слово шире строки — уменьшаем шрифт
                lay = layout(g, accent, sz)
                if lay is not None: break
        res.append((g, lay))
    return res


SUBS, LAYOUT_LOG = [], []
for i in range(N):
    accent = RED if SCENES[i]["red"] else YELLOW
    gs = fit_groups(chunks_for(i), accent)
    for gi, (g, lay) in enumerate(gs):
        t_on = starts[i] + g[0]["t0"]
        if gi + 1 < len(gs):
            t_off = starts[i] + min(gs[gi + 1][0][0]["t0"], g[-1]["t1"] + 0.6)
        else:
            t_off = starts[i] + min(durs[i], g[-1]["t1"] + (LAST_TAIL if i == N - 1 else 0.6))
        SUBS.append((t_on, t_off, lay))
        LAYOUT_LOG.append((i + 1, " ".join(it["w"] for it in g), lay))


def word_t1(i, prefix, nth=0):
    return [w for w in voices[i]["words"] if w["w"].lower().strip("«»?.,").startswith(prefix)][nth]["t1"]


# ---------------- события кадра ----------------
SHAKE = []                                   # (время, амплитуда px, длительность)
T_CRACK = starts[0] + word_t(0, "хруст") if N > 0 else 0.0     # 01: момент треска льда
SHAKE.append((T_CRACK, 26, 0.5))
print("crack at %.2f" % T_CRACK, flush=True)


def shake_at(t):
    dx = dy = amp = 0.0
    for ts, a, d in SHAKE:
        u = t - ts
        if 0 <= u < d:
            e = a * (1 - u / d) ** 2
            dx += e * np.sin(2 * np.pi * 19 * u + ts); dy += e * np.sin(2 * np.pi * 23 * u + 1.7 * ts)
            amp = max(amp, a)
    return dx, dy, amp


# ---------------- картинки и движение ----------------
BASE = 1.25          # запас разрешения под наезды
def prep_image(i):
    src = Image.open(os.path.join(ROOT, IMG_DIR, f"{i + 1:02d}.png")).convert("RGB")
    assert abs(src.width / src.height - 9 / 16) < 0.01, src.size
    return src.resize((int(W * BASE), int(H * BASE)), Image.LANCZOS)


HOLE = (480 / 941, 760 / 1672)        # 01: герой и пролом (доли кадра)
SCN = []
for i in range(N):
    SCN.append({"img": prep_image(i)})
    print("scene", i + 1, "dur %.2f" % durs[i], flush=True)


def bob(lt):
    """02: покачивание на воде → (dx px, dy px, угол °)"""
    return 6 * np.sin(2 * np.pi * 0.31 * lt + 0.8), 11 * np.sin(2 * np.pi * 0.47 * lt), 0.7 * np.sin(2 * np.pi * 0.38 * lt + 0.3)


def view(i, lt, t):
    """→ (zoom, центр в долях кадра) с учётом тряски"""
    cx, cy = 0.5, 0.5
    if i == 0:                                            # 01: медленно до треска, потом резкий наезд за 0.25 с
        tc = T_CRACK - starts[0]
        k = ease((lt - tc) / 0.25) if lt >= tc else 0.0
        z = 1.0 + 0.04 * ease(lt / max(tc, 0.1)) * (1 - k) + (0.22 + 0.04 * ease((lt - tc) / (durs[0] - tc))) * k + 0.04 * k
        cx, cy = 0.5 + (HOLE[0] - 0.5) * k, 0.5 + (HOLE[1] - 0.5) * k
    elif i == 1:                                          # 02: запас под качку
        z = 1.07 + 0.04 * ease(lt / durs[i])
        dx, dy, _ = bob(lt)
        cx, cy = 0.5 + dx / W / z, 0.5 + dy / H / z
    else:
        z = 1.0 + 0.10 * ease(lt / durs[i])               # плавный наезд 1.00 → 1.10
    dx, dy, amp = shake_at(t)
    z = max(z, 1 + 2.4 * amp / W)                         # запас под тряску — без полей
    return z, cx + dx / W / z, cy + dy / H / z


def render_bg(i, lt, t):
    img = SCN[i]["img"]
    z, cx, cy = view(i, lt, t)
    bw, bh = img.width / z, img.height / z
    x0 = min(max(cx * img.width - bw / 2, 0), img.width - bw)
    y0 = min(max(cy * img.height - bh / 2, 0), img.height - bh)
    box = (x0, y0, x0 + bw, y0 + bh)
    fr = img.resize((W, H), Image.BILINEAR, box=box)
    if i == 1:                                            # 02: лёгкий наклон кадра (запас зума закрывает углы)
        m = 30                                            # поворот + обрезка по центру: без чёрных уголков
        fr = fr.rotate(bob(lt)[2], resample=Image.BICUBIC).resize((W, H), Image.BICUBIC, box=(m * W / H, m, W - m * W / H, H - m))
    return fr, box


# ---------------- снег: 2 слоя ----------------
_rg = np.random.default_rng(11)
def _layer(n, rmin, rmax, amin, amax, speed):
    return {"x": _rg.uniform(0, W, n), "y": _rg.uniform(0, H + 100, n), "r": _rg.uniform(rmin, rmax, n),
            "a": _rg.uniform(amin, amax, n), "v": speed * _rg.uniform(0.8, 1.2, n),
            "ph": _rg.uniform(0, 6.28, n), "f": _rg.uniform(0.15, 0.4, n)}
FAR = _layer(110, 2.0, 3.6, 110, 190, 70)                # дальние: мелкие, медленные
NEAR = _layer(26, 4.5, 7.5, 150, 220, 150)               # ближние: крупнее и быстрее, чуть размыты
SNOW_SCENES = {0, 3, 6, 7, 8}


def _flakes(L, t, blur):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    y = (L["y"] + L["v"] * t) % (H + 100) - 50
    x = (L["x"] + 26 * np.sin(2 * np.pi * L["f"] * t + L["ph"]) + 18 * t) % W
    for k in range(len(x)):
        r = L["r"][k]
        d.ellipse([x[k] - r, y[k] - r, x[k] + r, y[k] + r], fill=(245, 248, 255, int(L["a"][k])))
    return lay.filter(ImageFilter.GaussianBlur(blur)) if blur else lay


def draw_snow(fr, t):
    fr = fr.convert("RGBA")
    fr = Image.alpha_composite(fr, _flakes(FAR, t, 0.8))
    fr = Image.alpha_composite(fr, _flakes(NEAR, t, 1.6))
    return fr.convert("RGB")


# ---------------- пузырьки (02) ----------------
_rb = np.random.default_rng(5)
NB = 46
BUB = {"x": _rb.uniform(120, 960, NB), "r": _rb.uniform(9, 24, NB), "t0": _rb.uniform(0, 2.4, NB),
       "life": _rb.uniform(1.0, 2.2, NB), "y0": _rb.uniform(1400, 1900, NB), "ph": _rb.uniform(0, 6.28, NB)}


def draw_bubbles(fr, lt):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    for k in range(NB):
        u = ((lt - BUB["t0"][k]) % 2.4)
        if u > BUB["life"][k]: continue
        p = u / BUB["life"][k]
        r = BUB["r"][k] * (0.6 + 0.5 * p)
        x = BUB["x"][k] + 9 * np.sin(2 * np.pi * 1.3 * u + BUB["ph"][k])
        y = BUB["y0"][k] - 340 * p
        a = int(220 * min(1, p * 6) * (1 - p) ** 0.6)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(200, 225, 255, a // 5), outline=(235, 245, 255, a), width=max(2, int(r / 5)))
        h = r * 0.35
        d.ellipse([x - r * 0.45 - h / 2, y - r * 0.45 - h / 2, x - r * 0.45 + h / 2, y - r * 0.45 + h / 2], fill=(255, 255, 255, a))
    return Image.alpha_composite(fr.convert("RGBA"), lay.filter(ImageFilter.GaussianBlur(0.6))).convert("RGB")


def draw_subs(frame, t):
    for t_on, t_off, lay in SUBS:
        if not (t_on <= t < t_off): continue
        k = min(1.0, (t - t_on) / 0.12)
        s = 0.7 + 0.3 * (1 - (1 - k) ** 3)
        for _, spr, (cx, cy) in lay:
            if s < 0.999:
                spr = spr.resize((max(1, int(spr.width * s)), max(1, int(spr.height * s))), Image.BICUBIC)
                cx, cy = SUB_CX + (cx - SUB_CX) * s, SUB_CY + (cy - SUB_CY) * s
            frame.alpha_composite(spr, (int(round(cx - spr.width / 2)), int(round(cy - spr.height / 2))))
    return frame


def frame_at(fi):
    t = fi / FPS
    i = int(np.searchsorted(starts, t, side="right") - 1)
    lt = t - starts[i]
    fr, box = render_bg(i, lt, t)
    if i == 1: fr = draw_bubbles(fr, lt)
    if i in SNOW_SCENES: fr = draw_snow(fr, t)
    if i == 0 and 0 <= t - T_CRACK < 0.12:                 # 01: белая вспышка-удар в момент треска
        fr = Image.blend(fr, Image.new("RGB", (W, H), (235, 245, 255)), 0.35 * (1 - (t - T_CRACK) / 0.12))
    if i > 0 and lt < 0.1:                                 # белый блик 0.1 с на склейке
        fr = Image.blend(fr, Image.new("RGB", (W, H), (255, 255, 255)), 0.25 * (1 - lt / 0.1))
    return draw_subs(fr.convert("RGBA"), t).convert("RGB")


# ---------------- звук ----------------
def build_audio():
    n = int(TOTAL * SR) + SR
    voice = np.zeros(n, np.float32); fx = np.zeros(n, np.float32)
    for i in range(N):
        vx = VOICE_PCM[i]
        if abs(TEMPO - 1) > 1e-3:
            vx = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                                 "-af", f"atempo={TEMPO:.4f}", "-f", "f32le", "-"], input=vx.tobytes(),
                                capture_output=True, check=True).stdout
            vx = np.frombuffer(vx, np.float32).copy()
        sfx.place(voice, vx, starts[i])
    act = np.abs(voice) > 0.02
    tgt = float(np.sqrt(np.mean(voice[act] ** 2))) * 10 ** (-10 / 20)   # эффекты на −10 дБ под голосом

    def add(x, at, rel_db=0.0):
        a = np.abs(x) > np.abs(x).max() * 0.05
        r = float(np.sqrt(np.mean(x[a] ** 2))) + 1e-9
        sfx.place(fx, x * (tgt / r) * 10 ** (rel_db / 20), at)

    S, D = starts, durs
    Wd = lambda i, w: S[i] + word_t(i, w)
    VE = lambda i: S[i] + voices[i]["dur"]                  # конец голоса сцены

    def R(name, t0=0.0, t1=None, fi=0.03, fo=0.15, lp=None, hp=None, rate=1.0):
        x = sfx.load_from(os.path.join(HERE, "sfx_real", name + ".wav"))
        x = x[int(t0 * SR): int(t1 * SR) if t1 else None]
        if rate != 1.0:
            x = np.interp(np.arange(0, len(x) - 1, rate), np.arange(len(x)), x).astype(np.float32)
        if lp: x = sfx.lp(x, lp)
        if hp: x = sfx.hp(x, hp)
        return sfx.fade(x, fi, fo)

    def bed(name, t0, d, at, rel=-10, **kw):              # фон: −20 дБ под голосом
        add(R(name, t0, t0 + d, fi=0.25, fo=0.4, **kw), at, rel)

    def loop(x, d, xf=0.4):                                # зацикливание с кроссфейдом
        n, k = int(d * SR), int(xf * SR)
        out = x.copy()
        while len(out) < n:
            ramp = np.linspace(0, 1, k, dtype=np.float32)
            out = np.concatenate([out[:-k], out[-k:] * (1 - ramp) + x[:k] * ramp, x[k:]])
        return sfx.fade(out[:n], 0.25, 0.4)

    def rms(x):
        a = np.abs(x) > np.abs(x).max() * 0.05
        return float(np.sqrt(np.mean(x[a] ** 2))) + 1e-9

    Wt1 = lambda i, w: S[i] + [x for x in voices[i]["words"] if x["w"].lower().startswith(w)][0]["t1"]

    END = S[N - 1] + D[N - 1]
    sec = lambda i: (S[i], S[i] + D[i])
    # ветер весь ролик; в 09 — тихий
    wind = loop(R("wind", 5.0, 120.0, fi=0.3, fo=0.3, lp=4000, hp=100), END + 0.5, 1.5)
    tt = np.arange(len(wind)) / SR
    g = np.ones(len(wind), np.float32)
    if N > 8: g *= np.interp(tt, [S[8] - 0.2, S[8] + 0.6], [1.0, 0.45]).astype(np.float32)
    sfx.place(fx, sfx.fade(wind * g, 0.5, 1.2) * (tgt / rms(wind)) * 10 ** (-9 / 20), 0.0)
    gust = loop(R("wind_strong", 2.5, 43.0, fi=0.3, fo=0.3, lp=1800, hp=150), min(END, S[8] if N > 8 else END), 1.0)
    sfx.place(fx, gust * (tgt / rms(gust)) * 10 ** (-17 / 20), 0.0)
    # 01 — шаги по снегу/льду до треска, треск, громкий всплеск
    tc = T_CRACK
    add(R("snow_crunch", 1.0, 1.0 + max(0.3, tc - S[0]), fi=0.05, fo=0.15), S[0], -8)
    add(R("ice_crack", 0.38, 2.6, fi=0.002, fo=0.5), tc - 0.04, 3)
    add(R("ice_destr", 0.0, 1.6, fi=0.002, fo=0.6), tc + 0.02, 0)
    add(R("water_jump", 0.15, 4.6, fi=0.005, fo=1.2), tc + 0.32, 4)
    add(R("splash", 0.0, 2.6, fi=0.005, fo=0.8), tc + 0.36, 1)
    add(R("bubbling", 0.0, max(0.5, S[0] + D[0] - tc - 1.0), fi=0.4, fo=0.4, lp=2500), tc + 1.0, -10)
    if N > 1:                                              # 02 — частое дыхание, бульканье
        a, b = sec(1)
        add(loop(R("breath_fast", 0.5, 5.1, fi=0.02, fo=0.02), b - a, 0.15), a, -4)
        add(R("bubbling", 0.0, min(7.7, b - a), fi=0.3, fo=0.4), a, -8)
        add(R("bubbles", 0.5, 4.3, fi=0.1, fo=0.4), a + 0.6, -9)
    if N > 2:                                              # 03 — хруст кромки на «ломается», плеск
        a, b = sec(2)
        add(R("creek_swim", 0.0, b - a, fi=0.2, fo=0.3), a, -10)
        tb = S[2] + word_t(2, "ломается")
        add(R("ice_destr", 3.45, 5.0, fi=0.002, fo=0.5), tb - 0.05, 0)
        add(R("ice_crack", 4.4, 6.0, fi=0.002, fo=0.4), a + 0.3, -6)
        add(R("splash", 0.0, 1.8, fi=0.005, fo=0.6), tb + 0.15, -4)
    if N > 3:                                              # 04 — плеск, удары ногами (спокойнее)
        a, b = sec(3)
        add(R("creek_swim", 3.0, 3.0 + b - a, fi=0.2, fo=0.3), a, -6)
        add(R("swim", 0.0, b - a, fi=0.2, fo=0.3), a, -10)
    if N > 4:                                              # 05 — активнее: ногами как пловец
        a, b = sec(4)
        add(R("swim", 3.4, 3.4 + b - a, fi=0.15, fo=0.3), a, -3)
        add(R("creek_swim", 8.0, 8.0 + b - a, fi=0.2, fo=0.3), a, -8)
    if N > 5:                                              # 06 — шорох по снегу: выталкивание и перекаты
        a, b = sec(5)
        add(R("water_jump", 0.3, 2.0, fi=0.01, fo=0.6, lp=3000), a + 0.1, -6)
        add(R("snow_crunch", 10.0, 10.0 + (b - a) / 0.8, fi=0.2, fo=0.4, lp=2200, rate=0.8), a + 0.5, -5)
    if N > 6:                                              # 07 — тяжёлое дыхание, скрип льда
        a, b = sec(6)
        add(R("breath_heavy", 1.0, 1.0 + b - a, fi=0.3, fo=0.4), a, -6)
        add(R("ice_slow", 3.0, 3.0 + b - a, fi=0.3, fo=0.4, lp=4000), a, -5)
    if N > 7:                                              # 08 — плеск
        a, b = sec(7)
        add(R("creek_swim", 11.0, 11.0 + b - a, fi=0.2, fo=0.3), a, -7)
        add(R("splash", 3.0, 3.0 + min(3.0, b - a), fi=0.2, fo=0.5), a + 0.5, -10)
    if N > 8:                                              # 09 — тихий ветер, пар от чая
        a, b = sec(8)
        add(R("steam", 1.0, 1.0 + b - a, fi=0.6, fo=1.2, hp=1500), a, -14)
    # склейки: «вуш»
    for i in range(1, N):
        add(R("whoosh", fi=0.005, fo=0.1), S[i] - 0.25, -9)

    mix = (voice + fx)[: int(TOTAL * SR)]
    pre = os.path.join(HERE, "mix_pre.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", pre],
                   input=mix.astype(np.float32).tobytes(), check=True)
    comp = os.path.join(HERE, "mix_comp.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", pre, "-af",
                    "acompressor=threshold=-18dB:ratio=2.5:attack=5:release=120:makeup=1,alimiter=limit=0.7:level=false", comp], check=True)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", comp, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    m = json.loads(r[r.rindex("{"):r.rindex("}") + 1])
    af = ("loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:measured_I={input_i}:measured_TP={input_tp}:"
          "measured_LRA={input_lra}:measured_thresh={input_thresh}:offset={target_offset}").format(**m)
    fin = os.path.join(HERE, "mix.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", comp, "-af", af + ",aresample=48000", "-ac", "2", fin], check=True)
    return fin


if __name__ == "__main__":
    for sc, txt, lay in LAYOUT_LOG:
        xs = [(c[0] - text_w(s) / 2, c[0] + text_w(s) / 2) for _, s, c in lay]
        print("sub", sc, txt, "| x %d..%d" % (min(a for a, b in xs), max(b for a, b in xs)), "lines", len({round(c[1]) for _, _, c in lay}))
    if "--frames" in sys.argv:
        od = sys.argv[sys.argv.index("--frames") + 1]; os.makedirs(od, exist_ok=True)
        for i in range(N):
            frame_at(int((starts[i] + durs[i] / 2) * FPS)).save(os.path.join(od, f"mid_{i+1:02d}.png"))
        sys.exit()
    wav = build_audio(); print("audio ok", flush=True)
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", wav, "-map", "0:v", "-map", "1:a",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-profile:v", "high",
                           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", OUT],
                          stdin=subprocess.PIPE)
    for fi in range(NF):
        ff.stdin.write(frame_at(fi).tobytes())
        if fi % 300 == 0: print("frame", fi, "/", NF, flush=True)
    ff.stdin.close(); ff.wait()
    print("done", OUT, "%.2f s" % TOTAL)
