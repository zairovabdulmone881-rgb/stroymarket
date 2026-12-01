"""2.5D-риг героя: части с шарнирами, мягкое затенение, обводка, 3 ракурса головы и корпуса.
Координаты в "юнитах": стопы на y=0, вверх — минус, рост ~108 юнитов. facing=+1 смотрит вправо.
"""
import numpy as np
import cv2

OUTLINE = np.array([14, 13, 12], np.float32)
C_HAT = (198, 42, 38)
C_PARKA = (106, 112, 58)
C_PACK = (112, 90, 60)
C_SKIN = (246, 246, 241)
C_BOOT = (34, 33, 34)
C_LEG = (18, 18, 18)
LIGHT = np.array([-0.45, -0.89])  # свет сверху-слева (экранные координаты)


def lerp(a, b, t):
    return a + (b - a) * t


def rot(p, c, deg):
    a = np.radians(deg)
    x, y = p[0] - c[0], p[1] - c[1]
    return (c[0] + x * np.cos(a) - y * np.sin(a), c[1] + x * np.sin(a) + y * np.cos(a))


def default_pose():
    return dict(facing=1, body_v=0.0, head_v=0.0, lean=0.0, head_tilt=0.0, air=0.0, bob=0.0,
                legs=[(0.0, 0.0), (0.0, 0.0)], arms=[(8.0, 10.0), (-6.0, 12.0)],
                brows=0.0, eyes_big=0.0, mouth=0, palm=0.0, squash=0.0)


class Canvas:
    def __init__(self, S, wu=150, hu=150, ox=75, oy=128):
        self.S = S
        self.W, self.H = int(wu * S), int(hu * S)
        self.ox, self.oy = ox * S, oy * S
        self.rgb = np.zeros((self.H, self.W, 3), np.float32)
        self.a = np.zeros((self.H, self.W), np.float32)
        self.facing = 1
        self.base_y = 0.0

    def P(self, p):
        return (self.ox + self.facing * p[0] * self.S, self.oy + (p[1] + self.base_y) * self.S)

    # --- примитивы → полигоны в пикселях
    def prim_pts(self, prim):
        k = prim[0]
        if k == "poly":
            return [np.array([self.P(p) for p in prim[1]], np.float32)]
        if k == "circle":
            c, r = prim[1], prim[2]
            t = np.linspace(0, 2 * np.pi, 48, endpoint=False)
            wob = prim[3] if len(prim) > 3 else 0.0
            rr = r * (1 + wob * np.sin(t * 11))
            return [np.array([self.P((c[0] + rr[i] * np.cos(t[i]), c[1] + rr[i] * np.sin(t[i]))) for i in range(len(t))], np.float32)]
        if k == "ellipse":
            c, ax, ay, ang = prim[1], prim[2], prim[3], prim[4]
            t = np.linspace(0, 2 * np.pi, 40, endpoint=False)
            pts = [rot((c[0] + ax * np.cos(a), c[1] + ay * np.sin(a)), c, ang) for a in t]
            return [np.array([self.P(p) for p in pts], np.float32)]
        if k == "capsule":
            p1, p2, r1, r2 = prim[1:5]
            d = np.array(p2, float) - np.array(p1, float)
            L = np.hypot(*d) + 1e-6
            ang = np.arctan2(d[1], d[0])
            pts = []
            for a in np.linspace(np.pi / 2, 3 * np.pi / 2, 12):
                pts.append((p1[0] + r1 * np.cos(ang + a), p1[1] + r1 * np.sin(ang + a)))
            for a in np.linspace(-np.pi / 2, np.pi / 2, 12):
                pts.append((p2[0] + r2 * np.cos(ang + a), p2[1] + r2 * np.sin(ang + a)))
            return [np.array([self.P(p) for p in pts], np.float32)]
        raise ValueError(k)

    def part(self, prims, color, ow=2.1, shade=True, details=None, gloss=False, dark=1.0):
        polys = []
        for pr in prims:
            polys += self.prim_pts(pr)
        allp = np.concatenate(polys)
        pad = int(ow * self.S + 6)
        x0, y0 = np.floor(allp.min(0)).astype(int) - pad
        x1, y1 = np.ceil(allp.max(0)).astype(int) + pad
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, self.W), min(y1, self.H)
        if x1 <= x0 or y1 <= y0:
            return
        h, w = y1 - y0, x1 - x0
        m = np.zeros((h, w), np.uint8)
        sh = 4
        for p in polys:  # по одному: fillPoly со списком делает XOR на пересечениях
            cv2.fillPoly(m, [np.round((p - (x0, y0)) * (1 << sh)).astype(np.int32)], 255, cv2.LINE_AA, shift=sh)
        mf = m.astype(np.float32) / 255
        crgb = self.rgb[y0:y1, x0:x1]
        ca = self.a[y0:y1, x0:x1]
        if ow > 0:
            r = max(1, int(round(ow * self.S)))
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
            dil = cv2.dilate(mf, k)
            dil = cv2.GaussianBlur(dil, (0, 0), 0.6)
            crgb[:] = crgb * (1 - dil[..., None]) + OUTLINE * dil[..., None]
            np.maximum(ca, dil, out=ca)
        col = np.array(color, np.float32) * dark
        if shade:
            ys, xs = np.nonzero(m > 127)
            if len(xs):
                bx0, bx1, by0, by1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
                yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
                gx = (xx - bx0) / max(bx1 - bx0, 1) - 0.5
                gy = (yy - by0) / max(by1 - by0, 1) - 0.5
                g = gx * LIGHT[0] + gy * LIGHT[1]  # +0.5 у освещённой стороны
                sig = 0.14 * min(bx1 - bx0, by1 - by0) + 1
                inner = cv2.GaussianBlur(mf, (0, 0), sig)
                light = (0.93 + 0.42 * g) * (0.72 + 0.28 * np.clip(inner * 1.6, 0, 1))
                fill = col[None, None] * light[..., None]
            else:
                fill = np.broadcast_to(col, (h, w, 3))
        else:
            fill = np.broadcast_to(col, (h, w, 3))
        fill = np.array(fill, np.float32)
        if gloss:
            ys, xs = np.nonzero(m > 127)
            cx, cy = xs.mean(), ys.mean()
            rr = (xs.max() - xs.min()) / 2
            gl = np.zeros((h, w), np.float32)
            cv2.ellipse(gl, (int(cx - rr * 0.38), int(cy - rr * 0.45)), (int(rr * 0.32), int(rr * 0.2)), -35, 0, 360, 1.0, -1, cv2.LINE_AA)
            gl = cv2.GaussianBlur(gl, (0, 0), rr * 0.09 + 1) * 0.85
            fill = fill * (1 - gl[..., None]) + 255 * gl[..., None]
        if details is not None:
            details(fill, (x0, y0))
        crgb[:] = crgb * (1 - mf[..., None]) + fill * mf[..., None]
        np.maximum(ca, mf, out=ca)

    def line_on(self, img, off, pts, color, th):
        p = np.array([self.P(q) for q in pts], np.float32) - off
        cv2.polylines(img, [np.round(p * 16).astype(np.int32)], False, color, max(1, int(th * self.S)), cv2.LINE_AA, shift=4)

    def ell_on(self, img, off, c, ax, ay, color, ang=0.0):
        p = np.array(self.P(c)) - off
        cv2.ellipse(img, (int(p[0] * 16), int(p[1] * 16)), (int(ax * self.S * 16), int(ay * self.S * 16)), ang, 0, 360, color, -1, cv2.LINE_AA, shift=4)


HIP_Y = -30.0
L_TH, L_SH = 14.0, 14.5
L_UA, L_FA = 11.0, 10.0


def leg_fk(hip, th, knee):
    a1 = np.radians(th)
    k = (hip[0] + np.sin(a1) * L_TH, hip[1] + np.cos(a1) * L_TH)
    a2 = np.radians(th - knee)
    an = (k[0] + np.sin(a2) * L_SH, k[1] + np.cos(a2) * L_SH)
    return k, an, a2


def arm_fk(sh, ang, elbow):
    a1 = np.radians(ang)
    e = (sh[0] + np.sin(a1) * L_UA, sh[1] + np.cos(a1) * L_UA)
    a2 = np.radians(ang + elbow)
    h = (e[0] + np.sin(a2) * L_FA, e[1] + np.cos(a2) * L_FA)
    return e, h


def boot_prim(an, v, a2):
    fwd = 3.2 * (1 - v)
    tilt = np.degrees(a2) * 0.25 * (1 - v)
    return ("ellipse", (an[0] + fwd, an[1] + 1.2), lerp(6.0, 4.4, v), 3.1, -tilt)


def foot_bottom(pose):
    v = pose["body_v"]
    out = []
    for i, (th, kn) in enumerate(pose["legs"]):
        hx = (i * 2 - 1) * lerp(1.2, 4.2, v)
        k, an, a2 = leg_fk((hx, HIP_Y), th, kn)
        out.append(an[1] + 1.2 + 3.1)
    return max(out)


def render(pose, U, ss=2):
    """Возвращает RGBA-спрайт (uint8) и точку опоры (стопы) в пикселях спрайта."""
    S = U * ss
    cv_ = Canvas(S)
    cv_.facing = pose["facing"]
    bv, hv = pose["body_v"], pose["head_v"]
    cv_.base_y = -foot_bottom(pose) - pose["air"]
    hip = (0.0, HIP_Y + pose["bob"])
    lean = pose["lean"]
    R = lambda p: rot(p, hip, lean)  # корпус наклоняется вокруг таза

    wt, wb = lerp(8.5, 11.5, bv), lerp(10.5, 13.5, bv)
    bulge = lerp(1.6, 0.0, bv)
    sh_y = -54.0 + pose["bob"]
    shoulders = [R((-lerp(0.5, 11.0, bv), sh_y)), R((lerp(0.5, 11.0, bv), sh_y))]

    def arm(i, dark):
        ang, el = pose["arms"][i]
        sh = shoulders[i]
        e, h = arm_fk(sh, ang + lean, el)
        cv_.part([("capsule", sh, e, 3.6, 3.3), ("capsule", e, h, 3.3, 3.0)], C_PARKA, dark=dark)
        if i == 1 and pose["palm"] > 0.5:  # ладонь «стоп»: раскрытая кисть
            d = np.array([0.12, -1.0]); d /= np.hypot(*d)  # пальцы вверх, ладонь к зрителю
            nrm = np.array([-d[1], d[0]])
            c = np.array(h) + d * 3.2
            prims = [("ellipse", tuple(c), 4.4, 4.8, 0.0)]
            for k in (-1.5, -0.5, 0.5, 1.5):
                prims.append(("capsule", tuple(c + nrm * k * 1.9), tuple(c + nrm * k * 2.1 + d * 6.0), 1.15, 1.05))
            prims.append(("capsule", tuple(c + nrm * 3.6 - d * 0.5), tuple(c + nrm * 6.6 + d * 2.0), 1.2, 1.1))
            cv_.part(prims, C_SKIN, ow=1.6)
        else:
            cv_.part([("circle", h, 4.3)], C_SKIN, dark=dark)

    # 1) дальняя рука (за корпусом), если не анфас
    if bv < 0.6:
        arm(0, 0.82)
    # 2) ноги
    for i, (th, kn) in enumerate(pose["legs"]):
        hx = (i * 2 - 1) * lerp(1.2, 4.2, bv)
        k, an, a2 = leg_fk((hx, hip[1]), th, kn)
        cv_.part([("capsule", (hx, hip[1]), k, 1.25, 1.15), ("capsule", k, an, 1.15, 1.05)], C_LEG, ow=0.9, shade=False)
        cv_.part([boot_prim(an, bv, a2)], C_BOOT, ow=1.6, dark=1.0 if i else 0.8)
    # 3) рюкзак
    if bv < 0.85:
        px = -wt - lerp(5.5, 1.0, bv)
        cv_.part([("poly", [R(p) for p in [(px, sh_y - 1), (px + 9, sh_y - 2), (px + 9, sh_y + 21), (px - 1, sh_y + 21)]]),
                  ("circle", R((px + 4, sh_y + 1.5)), 4.8)], C_PACK,
                 details=lambda img, off: cv_.line_on(img, off, [R((px + 0.5, sh_y + 9)), R((px + 7, sh_y + 9))], (70, 54, 34), 0.9))
    # 4) парка
    cy, hh = -41.0 + pose["bob"], 14.5
    t = np.linspace(0, 2 * np.pi, 60, endpoint=False)
    pts = []
    for a in t:
        s, c = np.sin(a), np.cos(a)
        y = cy + np.sign(s) * abs(s) ** 0.55 * hh
        f = (y - (cy - hh)) / (2 * hh)
        w = lerp(wt, wb, f)
        x = np.sign(c) * abs(c) ** 0.55 * w + (bulge * f if c > 0 else -0.3 * bulge)
        pts.append(R((x, y)))

    def parka_det(img, off):
        dk = (66, 70, 34)
        zx = lerp(wt * 0.75, 0.0, bv)
        cv_.line_on(img, off, [R((zx, cy - hh + 2)), R((zx + bulge * 0.6, cy + hh - 1))], dk, 0.7)
        cv_.line_on(img, off, [R((-wb + 1, cy + 6)), R((wb - 1, cy + 6))], dk, 0.6)
        for sx in ((-1, 1) if bv > 0.4 else (1,)):
            pxx = lerp(wt * 0.1, sx * wb * 0.55, bv)
            cv_.line_on(img, off, [R((pxx - 3.5, cy + 8.5)), R((pxx + 3.5, cy + 8.5))], dk, 0.8)
        if bv > 0.25:  # лямки рюкзака спереди
            for sx in (-1, 1):
                cv_.line_on(img, off, [R((sx * wt * 0.62 + lerp(3, 0, bv), cy - hh + 1)), R((sx * wt * 0.7 + lerp(3, 0, bv), cy + 2))], (78, 62, 40), 1.6)
        else:
            cv_.line_on(img, off, [R((-1.0, cy - hh + 1)), R((0.5, cy + 3))], (78, 62, 40), 1.6)
    cv_.part([("poly", pts)], C_PARKA, details=parka_det)
    # капюшон-воротник
    neck = R((lerp(-2.0, 0.0, bv), sh_y - 3.5))
    cv_.part([("ellipse", neck, lerp(9.5, 12.5, bv), 5.0, lean * 0.5)], C_PARKA, dark=0.9)
    # 5) голова
    hc = R((lerp(1.5, 0.0, bv), -76.0 + pose["bob"]))
    tilt = pose["head_tilt"] + lean * 0.4
    H = lambda p: rot((hc[0] + p[0], hc[1] + p[1]), hc, tilt)
    fx = lerp(8.0, 0.0, hv)
    eo = lerp(2.9, 5.6, hv)
    big = pose["eyes_big"]
    b = pose["brows"]

    def face(img, off):
        eyes = [(fx - eo, lerp(0.0, 1.0, np.clip(hv * 4, 0, 1))), (fx + eo, 1.0)]
        for i, (ex, vis) in enumerate(eyes):
            if vis < 0.05:
                continue
            sx = lerp(0.55, 1.0, vis)
            cv_.ell_on(img, off, H((ex, 4.0)), 1.55 * sx * (1 + 0.35 * big), 2.5 * (1 + 0.4 * big), (12, 12, 12), tilt)
            if big > 0.3:
                cv_.ell_on(img, off, H((ex - 0.5, 3.0)), 0.5, 0.5, (255, 255, 255))
            inner = 1 if i == 0 else -1  # направление к другому глазу
            by = -1.0 - 0.6 * max(b, 0) - 1.0 * max(-b, 0)
            dy_in = -1.7 * max(-b, 0) + 1.6 * max(b, 0)  # испуг: внутренний край вверх; решимость: вниз
            p_in = (ex + inner * 2.2 * sx, by + dy_in)
            p_out = (ex - inner * 2.4 * sx, by - 0.4 * dy_in * 0.5)
            cv_.line_on(img, off, [H(p_out), H(p_in)], (12, 12, 12), 1.25)
        if pose["mouth"] == 1:
            cv_.ell_on(img, off, H((fx, 11.5)), 1.4, 1.9, (40, 20, 20), tilt)
        elif pose["mouth"] == 2:
            cv_.line_on(img, off, [H((fx - 2, 11.0)), H((fx + 2, 11.3))], (20, 20, 20), 0.8)
    cv_.part([("circle", hc, 17.0)], C_SKIN, details=face, gloss=True)
    # 6) шапка
    hcx = lerp(-1.0, 0.0, hv)
    dome = [H((hcx + 17.6 * np.cos(a), -10.0 + 14.0 * np.sin(a))) for a in np.linspace(np.pi, 2 * np.pi, 30)]
    cuff = [H((hcx - 18.8, -11.0)), H((hcx + 18.8, -11.0)), H((hcx + 18.6, -3.4)), H((hcx, -2.6)), H((hcx - 18.6, -3.4))]

    def knit(img, off):
        dk = (140, 26, 24)
        for k in np.linspace(-1, 1, 11):
            cv_.line_on(img, off, [H((hcx + k * 17.5 + 2 * (1 - hv) * 0.5, -10.5)), H((hcx + k * 7.0, -22.0))], dk, 0.55)
        for k in np.linspace(-1, 1, 19):
            cv_.line_on(img, off, [H((hcx + k * 18.0, -10.2)), H((hcx + k * 18.0, -3.8))], dk, 0.5)
    cv_.part([("poly", dome), ("poly", cuff)], C_HAT, details=knit)
    cv_.part([("circle", H((hcx + lerp(-6.0, 0.0, hv), -27.0)), 6.6, 0.07)], C_HAT, dark=1.05, ow=1.8,
             details=lambda img, off: [cv_.line_on(img, off, [H((hcx + lerp(-6, 0, hv) + 3.5 * np.cos(a), -27 + 3.5 * np.sin(a))), H((hcx + lerp(-6, 0, hv) + 5.5 * np.cos(a), -27 + 5.5 * np.sin(a)))], (150, 28, 26), 0.5) for a in np.linspace(0, 2 * np.pi, 9)])
    # 7) ближняя рука; в анфас — обе руки поверх корпуса
    if bv >= 0.6:
        arm(0, 0.92)
    arm(1, 1.0)

    rgb = cv2.resize(cv_.rgb, (cv_.W // ss, cv_.H // ss), interpolation=cv2.INTER_AREA)
    a = cv2.resize(cv_.a, (cv_.W // ss, cv_.H // ss), interpolation=cv2.INTER_AREA)
    sprite = np.dstack([np.clip(rgb, 0, 255), np.clip(a * 255, 0, 255)]).astype(np.uint8)
    anchor = (cv_.ox / ss, (cv_.oy) / ss)
    return sprite, anchor


if __name__ == "__main__":
    import sys
    sheet = []
    poses = []
    for v in (0.0, 0.5, 1.0):
        p = default_pose(); p.update(body_v=v, head_v=v); poses.append(p)
    p = default_pose(); p.update(body_v=1, head_v=1, brows=-1, eyes_big=1, mouth=1, air=10, arms=[(-150, -20), (150, 20)], legs=[(-15, 40), (15, 40)]); poses.append(p)
    p = default_pose(); p.update(body_v=0.35, head_v=0.5, brows=1, palm=1, mouth=2, arms=[(10, 20), (95, -5)], legs=[(-12, 5), (18, 10)]); poses.append(p)
    p = default_pose(); p.update(lean=12, legs=[(40, 70), (-30, 10)], arms=[(-45, 80), (55, 80)], bob=-1); poses.append(p)
    for p in poses:
        spr, anc = render(p, 4.4)
        bg = np.zeros(spr.shape[:2] + (3,), np.float32); bg[..., :] = (150, 170, 190)
        al = spr[..., 3:4] / 255.0
        im = (bg[..., :3] * (1 - al) + spr[..., :3] * al).astype(np.uint8)
        cv2.circle(im, (int(anc[0]), int(anc[1])), 4, (255, 0, 0), -1)
        sheet.append(im)
    cv2.imwrite(sys.argv[1], cv2.cvtColor(np.hstack(sheet), cv2.COLOR_RGB2BGR))
