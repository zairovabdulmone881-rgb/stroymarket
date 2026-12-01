"""Карта глубины (Depth Anything V2 → MiDaS) + нарезка фона на 4 слоя + инпейнтинг дыр.
python3 build_layers.py <bg_dir> <out_dir>
Для каждого NN.png пишет out_dir/NN_depth.png, NN_L0..L3.png (RGBA), NN_meta.json
"""
import sys, os, json
import numpy as np
import cv2


def depth_anything(img_rgb):
    from PIL import Image
    try:
        from transformers import pipeline
        p = pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf", device="cpu")
        d = np.array(p(Image.fromarray(img_rgb))["predicted_depth"].squeeze(), np.float32)
        src = "Depth-Anything-V2-Small"
    except Exception as e1:  # запасной вариант — MiDaS
        print("Depth Anything недоступен:", repr(e1))
        try:
            import torch
            m = torch.hub.load("intel-isl/MiDaS", "MiDaS_small")
            tr = torch.hub.load("intel-isl/MiDaS", "transforms").small_transform
            with torch.no_grad():
                d = m(tr(img_rgb)).squeeze().numpy().astype(np.float32)
            src = "MiDaS_small"
        except Exception as e2:
            raise SystemExit(f"ОШИБКА: не удалось получить модель глубины (нет сети?). DA: {e1!r}; MiDaS: {e2!r}")
    d = cv2.resize(d, (img_rgb.shape[1], img_rgb.shape[0]), interpolation=cv2.INTER_CUBIC)
    lo, hi = np.percentile(d, 0.5), np.percentile(d, 99.5)
    return np.clip((d - lo) / (hi - lo), 0, 1), src  # 1 = близко


def smooth01(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def guided(I, p, r, eps):
    """Guided filter (He et al.) — прилипание краёв маски к краям изображения."""
    box = lambda x: cv2.boxFilter(x, -1, (2 * r + 1, 2 * r + 1))
    mI, mp = box(I), box(p)
    a = (box(I * p) - mI * mp) / (box(I * I) - mI * mI + eps)
    b = mp - a * mI
    return np.clip(box(a) * I + box(b), 0, 1)


def inpaint(rgb, hole):
    """Дыра заполняется OpenCV-инпейнтингом (Telea) на 1/3 масштаба + шум, чтобы не было пятна."""
    h, w = hole.shape
    s = 3
    small = cv2.resize(rgb, (w // s, h // s), interpolation=cv2.INTER_AREA)
    hs = (cv2.resize(hole.astype(np.uint8) * 255, (w // s, h // s), interpolation=cv2.INTER_NEAREST) > 0).astype(np.uint8) * 255
    fill = cv2.inpaint(small, hs, 6, cv2.INPAINT_TELEA)
    fill = cv2.resize(fill, (w, h), interpolation=cv2.INTER_CUBIC).astype(np.float32)
    noise = cv2.GaussianBlur(np.random.default_rng(0).normal(0, 6, (h, w, 1)).astype(np.float32), (0, 0), 1.2)
    fill = np.clip(fill + noise[..., None], 0, 255)
    m = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 2)[..., None]
    return (rgb * (1 - m) + fill * m).astype(np.uint8)


def build(path, out, tag):
    bgr = cv2.imread(path)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    H, W = rgb.shape[:2]
    d, src = depth_anything(rgb)
    d = cv2.bilateralFilter(d, 9, 0.08, 6)
    cv2.imwrite(f"{out}/{tag}_depth.png", (d * 255).astype(np.uint8))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255

    # пороги: небо — почти нулевая глубина; дальше по квантилям глубины земли
    rowmed = np.median(d, axis=1)
    t_sky = max(0.025, float(np.percentile(d[: H // 5], 95)) + 0.03)
    ground = d[d > t_sky]
    # средний / ближняя трава: Отсу по глубине земли (скачок на верхушках травы)
    t_near = cv2.threshold((ground * 255).astype(np.uint8)[None], 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0] / 255
    t_far = float(np.percentile(ground[ground < t_near], 45))  # дальний план / средний
    th = [t_sky, t_far, t_near]
    # мягкие маски "глубже-или-ближе порога", края подтянуты guided-фильтром
    alphas = []
    for t in th:
        m = (d >= t).astype(np.float32)
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        a = guided(gray, m, 6, 2e-3)
        a = np.clip((a - 0.15) / 0.7, 0, 1)
        alphas.append(a)
    a_far, a_mid, a_near = alphas
    a_mid = np.minimum(a_mid, a_far)
    a_near = np.minimum(a_near, a_mid)

    # ---- плоскость земли: диспаратность линейна по строке (подгонка по медианам строк)
    def fit_plane(own):
        ys, med = [], []
        for y in range(H):
            r = own[y]
            if r.mean() > 0.7:
                ys.append(y); med.append(np.median(d[y][r]))
        a_, b_ = np.polyfit(ys, med, 1)
        return np.clip(a_ * np.arange(H, dtype=np.float32) + b_, 0.0, 1.0)

    # ---- объекты над землёй среднего плана (дерево) → отдельный 5-й слой-билборд
    own_mid = (a_mid > 0.5) & (a_near < 0.5)
    pl_mid = fit_plane(own_mid)
    cand = (own_mid & (d > pl_mid[:, None] + 0.06)).astype(np.uint8)
    cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    grp = cv2.dilate(cand, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (61, 61)))  # близкие куски = один объект
    n, lab, stt, _ = cv2.connectedComponentsWithStats(grp)
    objm = np.zeros((H, W), np.uint8)
    objs = []
    for i in range(1, n):
        x, y, w, h, area = stt[i]
        part = (lab == i) & (cand > 0)
        if part.sum() > 3000 and h > 150:
            objm[part] = 1
            ys_ = np.nonzero(part.any(1))[0]
            y, h = int(ys_[0]), int(ys_[-1] - ys_[0] + 1)
            base = y + h - 1                          # нижняя точка = где объект стоит на земле
            objs.append(dict(bbox=[int(x), int(y), int(w), int(h)], base_y=int(base), disp=float(pl_mid[base])))
    if objs:
        objm = cv2.morphologyEx(objm, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        a_obj = guided(gray, cv2.dilate(objm, np.ones((5, 5), np.uint8)).astype(np.float32), 5, 1e-3)
        a_obj = np.clip((a_obj - 0.2) / 0.6, 0, 1) * a_mid * (1 - a_near)
    else:
        a_obj = np.zeros((H, W), np.float32)
    obj_zone = cv2.dilate((a_obj > 0.02).astype(np.uint8), np.ones((25, 25), np.uint8)) > 0

    def bg_version(a):
        """Маска слоя без объекта: за объектом граница слоя берётся из соседних столбцов."""
        if not objs:
            return a
        cols = obj_zone.any(0)
        top = np.array([np.argmax(a[:, x] > 0.5) if (a[:, x] > 0.5).any() else H for x in range(W)], np.float32)
        xs = np.arange(W)
        top[cols] = np.interp(xs[cols], xs[~cols], top[~cols])
        rule = np.clip(VV_[:, None] - top[None, :] + 0.5, 0, 1)
        return np.where(obj_zone, rule, a).astype(np.float32)

    VV_ = np.arange(H, dtype=np.float32)
    a_far_bg, a_mid_bg = bg_version(a_far), bg_version(a_mid)
    a_mid_bg = np.minimum(a_mid_bg, a_far_bg)
    objd = cv2.dilate((a_obj > 0.02).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0

    layers = []
    holes = [(a_far_bg > 0.05) | objd, (a_mid_bg > 0.05) | objd, (a_near > 0.05) | objd, None]
    alph = [np.ones_like(d), a_far_bg, a_mid_bg, a_near]
    sm = 4
    for k in range(4):
        img = rgb.copy()
        if holes[k] is not None:  # всё, что ближе этого слоя (и объект), закрашиваем инпейнтингом
            hole = cv2.dilate(holes[k].astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
            img = inpaint(img, hole)
        rgba = np.dstack([img, (alph[k] * 255).astype(np.uint8)])
        cv2.imwrite(f"{out}/{tag}_L{k}.png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
        layers.append(rgba)
        # 3D: карта глубины слоя. Земля — чистая плоскость; ближняя трава — своя глубина + инпейнтинг
        if k in (1, 2):
            own = (alph[k] > 0.5) & ~holes[k]
            df = fit_plane(own)[:, None] * np.ones((1, W), np.float32)
        elif k == 3:
            own = cv2.erode((a_near > 0.5).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
            ds = cv2.resize(d, (W // sm, H // sm), interpolation=cv2.INTER_AREA).astype(np.float32)
            hs = (cv2.resize((~own).astype(np.uint8), (W // sm, H // sm), interpolation=cv2.INTER_NEAREST) > 0).astype(np.uint8)
            df = cv2.GaussianBlur(cv2.inpaint(ds, hs, 8, cv2.INPAINT_TELEA), (0, 0), 3)
            df = cv2.resize(df, (W, H), interpolation=cv2.INTER_CUBIC)
        else:
            continue
        np.save(f"{out}/{tag}_D{k}.npy", np.clip(df, 0, 1).astype(np.float16))

    # слой-объект: исходные пиксели, глубина = глубина земли в точке основания (стоит на земле)
    if objs:
        rgba = np.dstack([rgb, (a_obj * 255).astype(np.uint8)])
        cv2.imwrite(f"{out}/{tag}_OBJ.png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
        # несколько объектов: каждый столбец берёт глубину ближайшего объекта (между ними альфа = 0)
        cx = np.array([o["bbox"][0] + o["bbox"][2] / 2 for o in objs])
        near_o = np.abs(np.arange(W)[:, None] - cx[None, :]).argmin(1)
        dobj = np.broadcast_to(np.array([o["disp"] for o in objs], np.float32)[near_o][None, :], (H, W))
        np.save(f"{out}/{tag}_DOBJ.npy", dobj.astype(np.float16))
    elif os.path.exists(f"{out}/{tag}_OBJ.png"):
        os.remove(f"{out}/{tag}_OBJ.png")

    # линия, ниже которой ближняя трава сплошная (ноги героя ставим под неё)
    solid = np.zeros(W, np.int32)
    for x in range(W):
        col = a_near[:, x] > 0.9
        ys = np.where(col)[0]
        # первая строка, после которой 60 строк подряд сплошь трава
        cs = np.convolve(col.astype(np.int32), np.ones(60, np.int32), "valid")
        idx = np.where(cs >= 58)[0]
        solid[x] = idx[0] if len(idx) else H - 1
    solid = cv2.GaussianBlur(solid.astype(np.float32)[None], (0, 0), 25)[0]
    horizon = int(np.argmax(rowmed > t_far * 0.6)) if (rowmed > t_far * 0.6).any() else int(H * 0.45)
    meta = dict(depth_model=src, thresholds=th, objects=objs, horizon_y=horizon, near_solid_top=solid.round(1).tolist())
    json.dump(meta, open(f"{out}/{tag}_meta.json", "w"))
    print(tag, src, "objects", objs, "thresholds", np.round(th, 3), "horizon", horizon, "solid@mid", solid[W // 2])

    # превью нарезки
    vis = np.zeros((H, W, 3), np.uint8)
    cols = [(70, 110, 200), (90, 180, 90), (220, 160, 40), (220, 60, 60)]
    lab = (a_far > 0.5).astype(int) + (a_mid > 0.5) + (a_near > 0.5)
    for k in range(4):
        vis[lab == k] = cols[k]
    vis[a_obj > 0.5] = (160, 60, 200)
    cv2.imwrite(f"{out}/{tag}_slices.png", cv2.cvtColor(vis, cv2.COLOR_RGB2BGR))


if __name__ == "__main__":
    bgd, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    for tag in ("01", "02"):
        build(os.path.join(bgd, tag + ".png"), out, tag)
