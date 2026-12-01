"""Сцены читаются из scenario6.txt: номер | текст | ключевые слова | звук.
Разметка {что говорит диктор|что в субтитрах} — числа цифрами: «{Девятый|9} этаж» → голос «Девятый этаж», субтитр «9 ЭТАЖ».
Слова внутри {…} озвучиваются, но в субтитрах заменяются одним токеном (остальные слова фрагмента скрыты)."""
import os, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORD = r"[\w][\w\-]*"
SCENES = []


def parse(raw):
    """→ (текст для голоса, список отображаемых токенов по словам голоса: str | '' (скрыто), признак числа)"""
    spoken, disp = [], []
    pos = 0
    for m in re.finditer(r"\{([^|}]+)\|([^}]+)\}", raw):
        for w in re.findall(WORD, raw[pos:m.start()]): disp.append((None, False))
        ws = re.findall(WORD, m.group(1))
        disp.append((m.group(2).strip(), True)); disp += [("", True)] * (len(ws) - 1)
        spoken.append(raw[pos:m.start()]); spoken.append(m.group(1)); pos = m.end()
    for w in re.findall(WORD, raw[pos:]): disp.append((None, False))
    spoken.append(raw[pos:])
    return "".join(spoken), disp


for line in open(os.path.join(ROOT, "scenario6.txt"), encoding="utf-8"):
    p = [x.strip() for x in line.split("|", 1)]
    if len(p) == 2 and p[0].isdigit():
        m = re.match(r"(.*?)\s\|\s(.*?)\s\|\s(.*)$", p[1])
        text, disp = parse(m.group(1))
        SCENES.append({"text": text, "disp": disp, "keys": [k.strip() for k in m.group(2).split(",")],
                       "sfx": m.group(3), "red": int(p[0]) in (5, 15)})
assert len(SCENES) == 16, len(SCENES)
