#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Шрифты с компьютера для панели правок vizavi.academy.

Запуск:  python3 sysfonts.py ПАПКА_РОЛИКА/fonts

Находит шрифты, установленные на компьютере, оставляет те, в которых есть русские и латинские буквы и цифры,
и кладёт в папку fonts:
  system.json   список: [{"name": "PT Sans Bold", "file": "system/PTSans.ttc", "index": 2}, ...]
  system/       ссылки на файлы шрифтов (сами файлы не копируются, если система разрешает ссылки)
Ничего не скачивает и не требует установки библиотек.
"""
import json, os, shutil, struct, sys

def font_dirs():
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return ["/System/Library/Fonts", "/System/Library/Fonts/Supplemental", "/Library/Fonts", home + "/Library/Fonts"]
    if os.name == "nt":
        return [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"), os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    return ["/usr/share/fonts", "/usr/local/share/fonts", home + "/.fonts", home + "/.local/share/fonts"]

def u16(b, o): return struct.unpack_from(">H", b, o)[0]
def u32(b, o): return struct.unpack_from(">I", b, o)[0]

def tables(b, off):
    out = {}
    for i in range(u16(b, off + 4)):
        r = off + 12 + 16 * i
        out[b[r:r + 4]] = (u32(b, r + 8), u32(b, r + 12))
    return out

def names(b, t):
    o, _ = t; cnt, so = u16(b, o + 2), o + u16(b, o + 4); best = {}
    for i in range(cnt):
        r = o + 6 + 12 * i
        pid, eid, lang, nid, ln, of = struct.unpack_from(">6H", b, r)
        if nid not in (1, 2, 4, 16, 17): continue
        raw = b[so + of: so + of + ln]
        try:
            if pid == 3 or pid == 0: s, rank = raw.decode("utf-16-be"), (3 if lang == 0x409 else 2)
            elif pid == 1: s, rank = raw.decode("mac-roman"), 1
            else: continue
        except Exception: continue
        s = s.strip("\x00 ").strip()
        if s and best.get(nid, (0, ""))[0] < rank: best[nid] = (rank, s)
    g = lambda n: best.get(n, (0, ""))[1]
    fam, sub, full = g(16) or g(1), g(17) or g(2), g(4)
    if not full: full = (fam + " " + sub).strip()
    if full == fam and sub and sub.lower() not in ("regular", "normal", "roman", "book"): full = fam + " " + sub
    return fam, full

def cmap_has(b, t, cps):
    o, _ = t; best = None
    for i in range(u16(b, o + 2)):
        r = o + 4 + 8 * i; pid, eid, so = u16(b, r), u16(b, r + 2), o + u32(b, r + 4)
        fmt = u16(b, so)
        rank = {(3, 10): 5, (0, 4): 4, (0, 6): 4, (3, 1): 3, (0, 3): 2}.get((pid, eid), 1 if pid == 0 else 0)
        if fmt in (4, 12) and rank and (best is None or rank > best[0]): best = (rank, fmt, so)
    if not best: return False
    _, fmt, so = best
    if fmt == 12:
        n = u32(b, so + 12); rng = [struct.unpack_from(">3I", b, so + 16 + 12 * i) for i in range(n)]
        return all(any(a <= cp <= z for a, z, _ in rng) for cp in cps)
    seg = u16(b, so + 6) // 2; e0 = so + 14; s0 = e0 + 2 * seg + 2; d0 = s0 + 2 * seg; r0 = d0 + 2 * seg
    def has(cp):
        for i in range(seg):
            end = u16(b, e0 + 2 * i)
            if cp > end: continue
            start = u16(b, s0 + 2 * i)
            if cp < start: return False
            ro = u16(b, r0 + 2 * i)
            if ro == 0: return ((cp + u16(b, d0 + 2 * i)) & 0xFFFF) != 0
            p = r0 + 2 * i + ro + 2 * (cp - start)
            return p + 2 <= len(b) and u16(b, p) != 0
        return False
    return all(has(cp) for cp in cps)

NEED = [ord(c) for c in "ЖяЁAg5"]

def faces(path):
    try:
        with open(path, "rb") as f: b = f.read()
    except Exception: return
    if len(b) < 12: return
    offs = [u32(b, 12 + 4 * i) for i in range(u32(b, 8))] if b[:4] == b"ttcf" else [0]
    for idx, off in enumerate(offs):
        try:
            if b[off:off + 4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"): continue
            t = tables(b, off)
            if b"name" not in t or b"cmap" not in t or not (b"glyf" in t or b"CFF " in t): continue
            # огромные шрифты (иероглифы, десятки тысяч знаков) браузер разбирает слишком долго: их пропускаем
            if b"maxp" not in t or u16(b, t[b"maxp"][0] + 4) > 6000: continue
            fam, full = names(b, t[b"name"])
            if not full or full.startswith(".") or fam.startswith("."): continue
            if not cmap_has(b, t[b"cmap"], NEED): continue
            yield full, (idx if b[:4] == b"ttcf" else None)
        except Exception: continue

def main():
    if len(sys.argv) < 2: print(__doc__); sys.exit(1)
    out = os.path.abspath(sys.argv[1]); sysdir = os.path.join(out, "system"); os.makedirs(sysdir, exist_ok=True)
    found, how = {}, set()
    for d in font_dirs():
        if not d or not os.path.isdir(d): continue
        for root, _, files in os.walk(d):
            for fn in sorted(files):
                if os.path.splitext(fn)[1].lower() not in (".ttf", ".otf", ".ttc", ".otc"): continue
                src = os.path.join(root, fn)
                for full, idx in faces(src):
                    if full not in found: found[full] = (src, idx)
    items, linked = [], {}
    for full in sorted(found, key=str.lower):
        src, idx = found[full]
        if src not in linked:
            name = os.path.basename(src); dst = os.path.join(sysdir, name); n = 1
            while os.path.lexists(dst) and os.path.realpath(dst) != os.path.realpath(src) and not (os.path.isfile(dst) and not os.path.islink(dst) and os.path.getsize(dst) == os.path.getsize(src)):
                n += 1; dst = os.path.join(sysdir, "%d_%s" % (n, name))
            if not os.path.lexists(dst):
                try: os.symlink(src, dst); how.add("ссылки")
                except Exception:
                    try: os.link(src, dst); how.add("жёсткие ссылки")
                    except Exception: shutil.copy2(src, dst); how.add("копии")
            linked[src] = "system/" + os.path.basename(dst)
        it = {"name": full, "file": linked[src]}
        if idx is not None: it["index"] = idx
        items.append(it)
    with open(os.path.join(out, "system.json"), "w", encoding="utf-8") as f: json.dump(items, f, ensure_ascii=False, indent=0)
    print("Шрифтов с русскими буквами: %d, файлов: %d (%s). Список: %s" % (len(items), len(linked), ", ".join(sorted(how)) or "уже были", os.path.join(out, "system.json")))

if __name__ == "__main__":
    main()
