#!/usr/bin/env python3
"""Сборка final_video_6.mp4 «Ты один в ТЦ, когда всё началось»: 1080x1920, 30 fps, H.264 + AAC.
Тот же код, что video5/build.py (final_video_5.mp4); сцены — scenario6.txt, картинки — imgs6/.
Отличия: пауза между сценами 0.2 с, хвост 1.0 с; числа в субтитрах цифрами и всегда в одном блоке со следующим словом. Картинка на весь экран, поверх — только субтитры.
Без музыки: голос + звуковые эффекты (Freesound CC0, см. sfx_real/CREDITS.txt).
Движение: медленный наезд 1.00 → 1.10 за сцену + резкие наезды на ключевых словах (пауза без наезда ≤ 2.5 с),
на склейках белый блик 0.1 с и «вуш».
Запуск: python3 video6/tts.py --force && python3 video6/build.py [--frames DIR]"""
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
SUB_CX, SUB_CY = 540, 1520   # в video5 было 1250; здесь лица героя на 1000–1380 (крупный план в 03)
SUB_MAXW = 760          # центр 540 и пустые правые 160 px → блок не шире 2·(920−540)
YELLOW, RED, WHITE = (255, 210, 26), (255, 43, 28), (255, 255, 255)
GAP, LAST_TAIL = 0.2, 1.0
PRE15 = 0.7            # перед сценой 15 — 0.7 с тишины (добавляется в конец сцены 14)
IMG_DIR = "imgs6"
OUT = os.path.join(ROOT, sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "final_video_6.mp4")
N = int(sys.argv[sys.argv.index("--upto") + 1]) if "--upto" in sys.argv else len(SCENES)   # --upto K: черновик первых K сцен


def ease(x):
    x = min(1.0, max(0.0, x)); return x * x * (3 - 2 * x)


# ---------------- тайминг ----------------
voices = [json.load(open(os.path.join(HERE, "voice", f"{n:02d}.json"))) for n in range(1, N + 1)]
# темп голоса: ускоряем (atempo, тон не меняется) ровно настолько, чтобы полный ролик был ≤ TARGET с
TARGET, MAX_TEMPO = 62.0, 1.15
_raw = sum(v["dur"] for v in voices)
TEMPO = 1.0 if N < len(SCENES) else min(MAX_TEMPO, max(1.0, _raw / (TARGET - GAP * N - LAST_TAIL - PRE15)))
if "--tempo" in sys.argv: TEMPO = float(sys.argv[sys.argv.index("--tempo") + 1])
for v in voices:
    v["dur"] = round(v["dur"] / TEMPO, 3)
    for w in v["words"]: w["t0"], w["t1"] = w["t0"] / TEMPO, w["t1"] / TEMPO
print("tempo %.3f" % TEMPO, flush=True)
durs = []
for i, v in enumerate(voices):
    d = v["dur"] + GAP
    if i == N - 1: d += LAST_TAIL
    if i == 13 and N > 14: d += PRE15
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
        if lay is None and len(g) == 2 and min(len(it["w"]) for it in g) <= 2:   # «ТЫ ПРОСЫПАЕШЬСЯ», «В ПРАВИЛЬНОМ»:
            for sz in range(FS - 2, 60, -2):                 # короткое слово не оставляем одно — чуть уменьшаем шрифт
                lay = layout(g, accent, sz)
                if lay is not None: break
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


# ---------------- картинки и движение ----------------
BASE = 1.25          # запас разрешения под наезды
def prep_image(i):
    src = Image.open(os.path.join(ROOT, IMG_DIR, f"{i + 1:02d}.png")).convert("RGB")
    assert abs(src.width / src.height - 9 / 16) < 0.01, src.size
    return src.resize((int(W * BASE), int(H * BASE)), Image.LANCZOS)


def punches_for(i):
    """резкие наезды на ключевых словах; ни один отрезок без наезда/склейки не длиннее 2.5 с"""
    d, words = durs[i], voices[i]["words"]
    keys = [k.lower() for k in SCENES[i]["keys"]]
    toks = tokens(SCENES[i]["text"])
    kp = sorted(w["t0"] for (tok, _), w in zip(toks, words) if tok.lower() in keys and w["t0"] > 0.7)
    pts = []
    for p in kp:                                          # не чаще раза в 0.8 с
        if not pts or p - pts[-1] > 0.8: pts.append(p)
    changed = True
    while changed:                                        # заполняем паузы > 2.5 с
        changed = False
        ev = [0.0] + pts + [d]
        for a, b in zip(ev, ev[1:]):
            if b - a > 2.5:
                mid = (a + b) / 2
                cand = [w["t0"] for w in words if a + 0.8 < w["t0"] < b - 0.8] or [mid]
                pts.append(min(cand, key=lambda t: abs(t - mid))); pts.sort(); changed = True
                break
    res = pts
    ok = lambda ps: all(b - a <= 2.5 for a, b in zip([0.0] + ps, ps + [d]))
    assert ok(res), (i, res, d)
    return res


SCN = []
for i in range(N):
    p = punches_for(i)
    SCN.append({"img": prep_image(i), "punch": p})
    print("scene", i + 1, "dur %.2f" % durs[i], "punches", [round(x, 2) for x in p], flush=True)


def zoom_at(i, t):
    z = 1.0 + 0.10 * ease(t / durs[i])                     # медленный наезд 1.00 → 1.10
    pk, amp = 0.0, 0.08
    for p in SCN[i]["punch"]:
        if t >= p:
            pk = ease((t - p) / 0.12) * (1 - 0.7 * ease((t - p - 0.12) / 1.6))
            amp = 0.08
    return z * (1 + amp * pk)


def render_bg(i, t):
    img = SCN[i]["img"]
    z = zoom_at(i, t)
    bw, bh = img.width / z, img.height / z
    x0, y0 = (img.width - bw) / 2, (img.height - bh) / 2
    return img.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + bw, y0 + bh))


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
    fr = render_bg(i, lt).convert("RGBA")
    if i > 0 and lt < 0.1:                                 # белый блик 0.1 с на склейке
        a = int(255 * 0.25 * (1 - lt / 0.1))
        fr = Image.alpha_composite(fr, Image.new("RGBA", (W, H), (255, 255, 255, a)))
    return draw_subs(fr, t).convert("RGB")


# ---------------- звук ----------------
def build_audio():
    n = int(TOTAL * SR) + SR
    voice = np.zeros(n, np.float32); fx = np.zeros(n, np.float32)
    for i in range(N):
        vx = sfx.load_from(os.path.join(HERE, "voice", f"{i+1:02d}.wav"))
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

    # 01 — эхо пустого ТЦ, щелчки выключателей, звон ключей
    add(R("hall", 10.0, 10.0 + D[0] + 0.3, fi=0.4, fo=0.4), S[0], -12)
    for k, dt in enumerate((0.0, 0.55, 1.1)):
        add(sfx.reverb(R("switch", fi=0.002, fo=0.03), 0.9, 0.35), Wt1(0, "закрыва") + 0.1 + dt, -3 - 2 * k)
    add(sfx.reverb(R("keys", 0.0, 2.4, fi=0.01, fo=0.3), 1.0, 0.3), Wd(0, "задремал") - 0.2, -6)
    # 02 — тишина, гул вентиляции (тянется под 03)
    add(R("vent", 20.0, 20.0 + D[1] + D[2] + 0.4, fi=0.6, fo=1.0, lp=1500), S[1], -14)
    # 04 — звон разбитого стекла (снизу, с эхом)
    add(sfx.reverb(R("glass_break", 0.0, 1.9, fi=0.002, fo=0.4), 1.4, 0.4), Wd(3, "звон") - 0.05, 0)
    try:                                                   # в черновике (--upto) поздних сцен нет
        # 05 — рычание толпы, хруст стекла
        add(R("horde", 0.0, min(6.2, D[4] + 0.3), fi=0.3, fo=0.6), S[4], -6)
        add(R("glass_crunch", 0.0, 4.5, fi=0.02, fo=0.4), S[4] + 0.6, -8)
        # 06–08 — тихий гул, шаги
        add(R("vent", 60.0, 60.0 + D[5] + D[6] + D[7], fi=0.5, fo=0.6, lp=1200), S[5], -14)
        add(loop(R("steps_tile", 1.0, 13.0, fi=0.1, fo=0.1, lp=5000), D[5] + D[6] + D[7] - 0.6), S[5] + 0.3, -13)
        # 09 — бег, рычание вдалеке
        add(R("steps_fast", 0.0, D[8] + 0.2, fi=0.1, fo=0.4, lp=5000), S[8], -7)
        add(sfx.reverb(R("growl", 0.0, 3.9, fi=0.05, fo=0.6, lp=1500), 1.5, 0.5), S[8] + 0.6, -12)
        # 10 — писк лифта, мигание ламп
        add(R("elev_ding", 0.0, 2.2, fi=0.005, fo=0.5), Wt1(9, "лифт") + 0.05, -2)
        add(R("flicker", 0.0, min(5.8, D[9]), fi=0.05, fo=0.4), Wd(9, "отключат"), -8)
        # 11 — бег, хлопок двери
        add(R("steps_fast", 3.0, 3.0 + D[10] * 0.55, fi=0.1, fo=0.4, lp=5000), S[10], -7)
        add(R("door_slam", 0.0, 3.0, fi=0.002, fo=0.6), Wt1(10, "выход") + 0.1, -1)
        # 12 — скрежет металла
        add(R("metal_scrape", 2.0, 5.5, fi=0.05, fo=0.5), Wd(11, "подпира"), -4)
        # 13 — скрежет ногтей, стук
        add(R("scratch_wood", 0.0, D[12] + 0.2, fi=0.3, fo=0.5, lp=5000), S[12], -7)
        for dt in (0.0, 0.35, 0.7):
            add(R("knock", 0.0, 0.35, fi=0.002, fo=0.08), Wt1(12, "скреб") + 0.15 + dt, -4)
        # 14 — тишина (только гул), далёкие птицы
        add(R("birds", 30.0, 30.0 + D[13] - PRE15 - 0.3, fi=0.8, fo=0.6, hp=1500), S[13] + 0.3, -16)
        # 15 — звон ключей, рычание
        add(R("keys", 0.0, 2.4, fi=0.01, fo=0.3), Wd(14, "охранник") + 0.1, -5)
        add(R("growl", 0.0, 3.9, fi=0.02, fo=0.5), Wt1(14, "них") - 0.05, -2)
        # 16 — удар-акцент
        add(R("boom", 0, 3.0, fi=0.002, fo=0.8, lp=2500), S[15], -4)
    except IndexError:
        pass
    # склейки: «вуш»
    for i in range(1, N):
        if i == 14: continue                               # перед 15 — 0.7 с полной тишины
        add(R("whoosh", fi=0.005, fo=0.1), S[i] - 0.25, -5)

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
