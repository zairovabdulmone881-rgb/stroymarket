#!/usr/bin/env python3
"""Сборка final_video_7.mp4 «Гроза в поле»: 1080x1920, 30 fps, H.264 + AAC.
Тот же код, что video5/build.py (final_video_5.mp4); сцены — scenario7.txt, картинки — imgs7/.
Отличия: пауза между сценами 0.15 с; цель 35–45 с. Поверх картинки — косой дождь в 2 слоя (01–08, в 09 редкие капли,
в 05 — только за стеклом машины), вспышки молний (3 кадра, синеватый отблеск), тряска камеры на каждом громе.
Движение: плавный наезд 1.00 → 1.10 на каждой картинке, в 03 — резкий наезд на место удара молнии.
Без музыки: голос + звуковые эффекты (Freesound CC0, см. sfx_real/CREDITS.txt).
Запуск: python3 video7/tts.py --force && python3 video7/build.py [--frames DIR]"""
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
GAP, LAST_TAIL = 0.15, 1.2
IMG_DIR = "imgs7"
OUT = os.path.join(ROOT, sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "final_video_7.mp4")
N = int(sys.argv[sys.argv.index("--upto") + 1]) if "--upto" in sys.argv else len(SCENES)   # --upto K: черновик первых K сцен


def ease(x):
    x = min(1.0, max(0.0, x)); return x * x * (3 - 2 * x)


# ---------------- тайминг ----------------
voices = [json.load(open(os.path.join(HERE, "voice", f"{n:02d}.json"))) for n in range(1, N + 1)]
# паузы между предложениями: тишину длиннее 0.32 с укорачиваем до 0.32 с (внутри фраз ничего не режется)
SIL_KEEP = 0.32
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
TARGET, MAX_TEMPO = 44.0, 1.12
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


# ---------------- молнии и гром ----------------
# вспышка: (время, сила); гром: (время, амплитуда тряски px, длительность); локальное время сцены → глобальное
FLASH, SHAKE, THUNDER = [], [], []          # THUNDER: (время, вид, громкость) — для звука


def lightning(i, lt, delay, strength=1.0, shake=7):
    if i >= N: return
    t = starts[i] + lt
    FLASH.append((t, strength)); SHAKE.append((t + delay, shake, 0.55)); THUNDER.append((t + delay, "near", 0.0))


lightning(0, word_t1(0, "поле") + 0.12, 1.2)                     # 01
lightning(1, word_t(1, "бегут"), 1.0)                            # 02
if N > 2:                                                        # 03 — удар: мощная вспышка с первого кадра + тряска 0.4 с
    FLASH.append((starts[2], 1.25)); SHAKE.append((starts[2], 24, 0.4)); THUNDER.append((starts[2], "strike", 0.0))
lightning(3, word_t(3, "вспышку"), 1.5)                          # 04 — «увидел вспышку — считай»
if N > 4: SHAKE.append((starts[4] + 0.9, 3, 0.5)); THUNDER.append((starts[4] + 0.9, "far", -6.0))   # 05 — далёкий гром
lightning(5, word_t1(5, "нет") + 0.1, 0.8)                       # 06
lightning(6, word_t1(6, "несколько") + 0.1, 1.0)                 # 07
if N > 7: SHAKE.append((starts[7] + 0.6, 3, 0.5)); THUNDER.append((starts[7] + 0.6, "far", -9.0))   # 08 — последний далёкий раскат
print("flashes", [round(t, 2) for t, _ in FLASH], "thunder", [round(t, 2) for t, _, _ in THUNDER], flush=True)

FLASH_K = [0.85, 0.55, 0.25]                 # 3 кадра: резко белеет и быстро гаснет
FLASH_C = Image.new("RGB", (W, H), (212, 226, 255))


def flash(fr, t):
    f = 0.0
    for tf, st in FLASH:
        k = int(np.floor((t - tf) * FPS + 1e-6))
        if 0 <= k < len(FLASH_K): f = max(f, min(0.97, FLASH_K[k] * st))
        elif len(FLASH_K) <= k < len(FLASH_K) + 5: f = max(f, 0.07 * st * (1 - (k - 3) / 5))   # синеватое послесвечение
    return Image.blend(fr, FLASH_C, f) if f > 0 else fr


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


STRIKE = (600 / 941, 700 / 1672)      # 03: место удара молнии в дерево (доли кадра)
WINDOW = [(452, 160), (941, 160), (941, 1035), (640, 1035), (585, 640), (470, 260)]   # 05: стекло окна машины, px исходника 941×1672

SCN = []
for i in range(N):
    img = prep_image(i)
    mask = None
    if i == 4:
        sx, sy = img.width / 941, img.height / 1672
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon([(x * sx, y * sy) for x, y in WINDOW], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(6))
    SCN.append({"img": img, "mask": mask})
    print("scene", i + 1, "dur %.2f" % durs[i], flush=True)


def view(i, lt, t):
    """→ (zoom, центр в долях кадра) с учётом тряски"""
    if i == 2:                                            # 03: резкий наезд на место удара за 0.35 с, дальше медленно
        k = ease(lt / 0.35)
        z = 1.0 + 0.20 * k + 0.05 * ease(lt / durs[i])
        cx, cy = 0.5 + (STRIKE[0] - 0.5) * k, 0.5 + (STRIKE[1] - 0.5) * k
    else:
        z = 1.0 + 0.10 * ease(lt / durs[i])               # плавный наезд 1.00 → 1.10
        cx, cy = 0.5, 0.5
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
    return img.resize((W, H), Image.BILINEAR, box=box), box


# ---------------- дождь: 2 слоя косых капель ----------------
_rg = np.random.default_rng(11)
SLANT = 0.24                                              # косой: на 1 px вниз — 0.24 px вправо
def _layer(n, lmin, lmax, wdt, amin, amax, speed):
    return {"x": _rg.uniform(0, W + 400, n), "y": _rg.uniform(0, H + 300, n), "L": _rg.uniform(lmin, lmax, n),
            "a": _rg.uniform(amin, amax, n), "v": speed * _rg.uniform(0.9, 1.1, n), "w": wdt}
FAR = _layer(300, 26, 46, 2, 55, 95, 1900)               # дальние: мелкие, медленнее
NEAR = _layer(70, 95, 150, 4, 95, 150, 3300)              # ближние: крупнее и быстрее
RAIN_AMT = {7: 0.65, 8: 0.09}                             # 08 стихает, 09 — редкие капли


def draw_rain(fr, i, t, box):
    amt = RAIN_AMT.get(i, 1.0)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    for L, col in ((FAR, (205, 215, 235)), (NEAR, (225, 232, 245))):
        n = len(L["x"]); m = max(1, int(round(n * amt))) if amt < 1 else n
        span = H + 300
        y = (L["y"][:m] + L["v"][:m] * t) % span - 150
        x = (L["x"][:m] + SLANT * y) % (W + 400) - 200
        for k in range(m):
            ln = L["L"][k]
            d.line([(x[k] - SLANT * ln, y[k] - ln), (x[k], y[k])], fill=col + (int(L["a"][k] * (0.85 if amt < 0.5 else 1)),), width=L["w"])
    if SCN[i]["mask"] is not None:                         # 05: дождь только за стеклом машины
        m = SCN[i]["mask"].resize((W, H), Image.BILINEAR, box=box)
        a = np.asarray(lay.getchannel("A"), np.float32) * np.asarray(m, np.float32) / 255 * 0.75
        lay.putalpha(Image.fromarray(a.astype(np.uint8)))
    return Image.alpha_composite(fr.convert("RGBA"), lay).convert("RGB")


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
    fr = draw_rain(fr, i, t, box)
    fr = flash(fr, t)
    if i > 0 and lt < 0.1 and i != 2:                      # белый блик 0.1 с на склейке (в 03 вместо него молния)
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
    # дождь весь ролик: 01–04, 06–08 — ливень; 05 — глухо, как по крыше машины; 08 стихает; 09 — редкие капли
    rain = loop(R("rain_heavy", 2.0, 69.0, fi=0.3, fo=0.3), END + 0.5, 1.0)
    g = np.ones(len(rain), np.float32); tt = np.arange(len(rain)) / SR
    if N > 4:
        a, b = S[4], S[4] + D[4]
        g *= np.where((tt > a - 0.15) & (tt < b + 0.15), 0.12, 1.0).astype(np.float32)   # в машине ливень почти не слышен снаружи
    if N > 7:
        g *= np.interp(tt, [S[7], S[7] + D[7], S[8] + 1.5 if N > 8 else END], [1.0, 0.35, 0.0]).astype(np.float32)
    g = np.convolve(g, np.ones(int(0.25 * SR)) / int(0.25 * SR), "same").astype(np.float32)
    sfx.place(fx, rain * g * (tgt / rms(rain)) * 10 ** (-3 / 20), 0.0)
    if N > 4:                                              # 05 — дождь по крыше машины (глухо)
        add(R("rain_car", 5.0, 5.0 + D[4] + 0.4, fi=0.2, fo=0.25, lp=1600), S[4] - 0.15, -4)
    # ветер (01–07)
    w_end = S[6] + D[6] if N > 6 else END
    wind = loop(R("wind_strong", 2.5, 43.0, fi=0.3, fo=0.3, lp=2500, hp=120), w_end, 1.0)
    ww = np.ones(len(wind), np.float32)
    if N > 4:
        ww *= np.where((np.arange(len(wind)) / SR > S[4] - 0.1) & (np.arange(len(wind)) / SR < S[4] + D[4] + 0.1), 0.15, 1.0).astype(np.float32)
    ww = np.convolve(ww, np.ones(int(0.3 * SR)) / int(0.3 * SR), "same").astype(np.float32)
    sfx.place(fx, sfx.fade(wind * ww, 0.5, 1.0) * (tgt / rms(wind)) * 10 ** (-11 / 20), 0.0)
    # гром с задержкой после каждой вспышки; в 03 — треск удара и раскат
    for k, (tg, kind, rel) in enumerate(THUNDER):
        if kind == "strike":
            add(R("thunder_close", 0.42, 9.0, fi=0.002, fo=2.0), tg - 0.02, 3)
            add(R("tree_crack", 2.15, 3.4, fi=0.002, fo=0.4), tg + 0.03, -1)
            add(R("thunderclap", 2.5, 7.5, fi=0.4, fo=1.5, lp=900), tg + 1.0, -3)
        elif kind == "near":
            src = [("thunderclap", 0.55, 6.6), ("thunder_close", 0.45, 6.0)][k % 2]
            add(R(src[0], src[1], src[2], fi=0.03, fo=1.5, lp=3500), tg - 0.05, -2)
        else:                                              # далёкий раскат: глухо
            add(R("thunder_roll", 4.0, 12.0, fi=0.4, fo=1.5, lp=500), tg, rel)
    # 02 — шлёпанье шагов по лужам
    if N > 1:
        add(R("puddle_steps", 0.0, min(21.0, D[1] + 0.3), fi=0.1, fo=0.4), S[1] - 0.05, -5)
        add(R("puddle_run", 0.3, 3.4, fi=0.05, fo=0.3), S[1] + 0.2, -6)
    # 09 — редкие капли и тишина
    if N > 8:
        drops = R("drops", 0.5, 0.5 + D[8] - 1.0, fi=0.3, fo=1.5)
        add(drops, S[8], -12)
    # склейки: «вуш»
    for i in range(1, N):
        if i != 2: add(R("whoosh", fi=0.005, fo=0.1), S[i] - 0.25, -8)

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
