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

    layers = []
    covers = [a_far, a_mid, a_near, None]
    alph = [np.ones_like(d), a_far, a_mid, a_near]
    for k in range(4):
        img = rgb.copy()
        if covers[k] is not None:  # всё, что ближе этого слоя, закрашиваем инпейнтингом
            hole = cv2.dilate((covers[k] > 0.05).astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
            img = inpaint(img, hole)
        rgba = np.dstack([img, (alph[k] * 255).astype(np.uint8)])
        cv2.imwrite(f"{out}/{tag}_L{k}.png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA))
        layers.append(rgba)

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
    meta = dict(depth_model=src, thresholds=th, horizon_y=horizon, near_solid_top=solid.round(1).tolist())
    json.dump(meta, open(f"{out}/{tag}_meta.json", "w"))
    print(tag, src, "thresholds", np.round(th, 3), "horizon", horizon, "solid@mid", solid[W // 2])

    # превью нарезки
    vis = np.zeros((H, W, 3), np.uint8)
    cols = [(70, 110, 200), (90, 180, 90), (220, 160, 40), (220, 60, 60)]
    lab = (a_far > 0.5).astype(int) + (a_mid > 0.5) + (a_near > 0.5)
    for k in range(4):
        vis[lab == k] = cols[k]
    cv2.imwrite(f"{out}/{tag}_slices.png", cv2.cvtColor(vis, cv2.COLOR_RGB2BGR))


if __name__ == "__main__":
    bgd, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    for tag in ("01", "02"):
        build(os.path.join(bgd, tag + ".png"), out, tag)
