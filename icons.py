#!/usr/bin/env python3
"""Значки списков: icons.json — единственное место, где они лежат.

Панель SteerUI качает icons.json вместе с lists.json, поэтому новому списку значок добавляется
ЗДЕСЬ, без выпуска новой панели. Прежние панели и ядро этот файл не читают и не замечают.

    python3 icons.py check            проверить файл и покрытие каталога (так делает workflow)
    python3 icons.py stamp            пересчитать version после правки руками
    python3 icons.py refresh [ключ…]  скачать пути заново из source (без ключей — все)

КАК ДОБАВИТЬ ЗНАЧОК. Впишите в `icons` запись без `d`, в `lists` — «id списка: ключ» и запустите
`refresh ключ`: путь скачается, приведётся к полю 24×24 и округлится. Поля записи:

    d        один путь 24×24 (только он попадёт в атрибут d элемента <path>; разметки здесь нет)
    color    цвет плашки #rrggbb; знак на ней белый
    w        толщина линии, если знак рисуется линией; нет поля — путь заливается
    evenodd  true — заливка по правилу evenodd (в исходнике fill-rule)
    source   откуда взят: адрес .svg или «адрес набора Iconify#имя»
    license  лицензия источника (SPDX)
    box      «x y ширина высота» — часть исходника, которая попадает в поле 24×24 (по центру); контуры
             целиком вне её отбрасываются. Нет — весь viewBox
    pick     номера фигур исходника (с нуля), если нужен один слой многоцветного логотипа

Логотипы по памяти не рисуем: нет источника с ясной лицензией — id идёт в `without` с причиной,
и панель покажет буквы. Товарные знаки принадлежат владельцам; здесь — только чтобы узнать сервис.

Зависимостей нет: только стандартная библиотека Python 3.8+.
"""

import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(ROOT, "icons.json")
LISTS = os.path.join(ROOT, "lists.json")

# Пределы панели (root/usr/share/ucode/steer_ui/icons.uc и ui/src/icon-data.ts): что их не
# проходит, роутер выбросит молча, поэтому ловим здесь.
MAX_FILE, MAX_PATH, MAX_ICONS, MAX_LISTS = 256 * 1024, 6000, 1024, 4096
PATH_RE = re.compile(r"[Mm][MmLlHhVvCcSsQqTtAaZz0-9 .,eE+-]*")
KEY_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
COLOR_RE = re.compile(r"#[0-9a-f]{6}")


# ---- путь SVG ------------------------------------------------------------------------

ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
NUM = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def segments(d):
    """Путь → [(команда, числа)], координаты абсолютные; H и V становятся L."""
    out, i, cmd, x, y, sx, sy = [], 0, None, 0.0, 0.0, 0.0, 0.0
    while True:
        while i < len(d) and d[i] in " ,\t\r\n":
            i += 1
        if i >= len(d):
            return out
        if d[i].upper() in ARGS:
            cmd, i = d[i], i + 1
        elif cmd is None or cmd in "Zz":
            raise ValueError("путь не разобран на позиции %d" % i)
        up, a = cmd.upper(), []
        for n in range(ARGS[up]):
            while d[i] in " ,\t\r\n":
                i += 1
            if up == "A" and n in (3, 4):  # флаги дуги пишут слитно: «a1 1 0 012 3»
                a.append(float(d[i]))
                i += 1
                continue
            m = NUM.match(d, i)
            if not m:
                raise ValueError("путь не разобран на позиции %d" % i)
            a.append(float(m.group()))
            i = m.end()
        if up == "Z":
            x, y = sx, sy
            out.append(("Z", []))
            continue
        if up == "H":
            a = [a[0] + (x if cmd == "h" else 0), y]
        elif up == "V":
            a = [x, a[0] + (y if cmd == "v" else 0)]
        elif cmd.islower():
            k = 5 if up == "A" else 0
            a = a[:k] + [v + (y if n % 2 else x) for n, v in enumerate(a[k:])]
        x, y = a[-2:]
        if up == "M":
            sx, sy = x, y
            cmd = "l" if cmd == "m" else "L"
        out.append(("L" if up in "HV" else up, a))


def moved(segs, m):
    """Перенос, поворот, отражение и равномерный масштаб; перекос дуг не поддерживается."""
    a, b, c, d, e, f = m
    k, flip = math.hypot(a, b), a * d - b * c < 0
    t = -1 if flip else 1
    if any(s[0] == "A" for s in segs) and (abs(a - t * d) > 1e-6 * k or abs(b + t * c) > 1e-6 * k):
        raise ValueError("неравномерное преобразование дуги: %s" % (m,))
    out = []
    for cmd, v in segs:
        h = [v[0] * k, v[1] * k, t * v[2] + math.degrees(math.atan2(b, a)), v[3], 1 - v[4] if flip else v[4]] if cmd == "A" else []
        p = v[len(h):]
        out.append((cmd, h + [q for n in range(0, len(p), 2)
                              for q in (a * p[n] + c * p[n + 1] + e, b * p[n] + d * p[n + 1] + f)]))
    return out


def num(v, digits=2):
    s = ("%.*f" % (digits, v)).rstrip("0").rstrip(".") if digits else "%d" % round(v)
    s = re.sub(r"^(-?)0\.", r"\1.", s)
    return "0" if s in ("-0", "", "-") else s


def compact(segs):
    """Короткая относительная запись. Смещения считаются от УЖЕ округлённой точки: ошибка не копится."""
    out, x, y, sx, sy, last = [], 0.0, 0.0, 0.0, 0.0, ""
    for cmd, v in segs:
        if cmd == "Z":
            out.append("z")
            x, y, last = sx, sy, "z"
            continue
        h = [num(v[0]), num(v[1]), num(v[2], 1), num(v[3], 0), num(v[4], 0)] if cmd == "A" else []
        p = [num(t - (y if n % 2 else x)) for n, t in enumerate(v[len(h):])]
        x, y = x + float(p[-2]), y + float(p[-1])
        name = cmd.lower()
        if cmd == "M":
            sx, sy = x, y
        elif cmd == "L" and p[1] == "0":
            name, p = "h", p[:1]
        elif cmd == "L" and p[0] == "0":
            name, p = "v", p[1:]
        elif cmd == "L" and p == ["0", "0"]:
            continue
        s = "" if name == last and name != "m" else name
        prev = "" if s else out[-1]
        for t in h + p:
            # Пробел нужен, если без него два числа склеятся: «1 .5» → «1 .5», но «.5.5» и «1-2» читаются.
            glue = (s or prev)[-1:]
            tail = re.search(r"[\d.]+$", s or prev)
            if glue.isdigit() or glue == ".":
                if not (t[0] == "-" or (t[0] == "." and "." in tail.group())):
                    s += " "
            s += t
        out.append(s)
        last = name
    return re.sub(r"^m", "M", "".join(out))


def transform(text):
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, raw in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(t) for t in NUM.findall(raw)]
        if name == "translate":
            n = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            n = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            r = math.radians(v[0])
            c, s, px, py = math.cos(r), math.sin(r), *(v[1:3] if len(v) > 2 else (0, 0))
            n = (c, s, -s, c, px - c * px + s * py, py - s * px - c * py)
        elif name == "matrix":
            n = tuple(v)
        else:
            raise ValueError("преобразование %s" % name)
        m = mul(m, n)
    return m


def mul(m, n):
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
            m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
            m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5])


def shape(tag, g):
    """Фигура SVG → запись пути."""
    f = lambda k, d=0.0: float(re.match(r"[-+.\deE]+", g.get(k) or str(d)).group())
    if tag == "path":
        return g.get("d", "")
    if tag == "line":
        return "M%r %rL%r %r" % (f("x1"), f("y1"), f("x2"), f("y2"))
    if tag in ("polyline", "polygon"):
        return "M" + g.get("points", "") + ("z" if tag == "polygon" else "")
    if tag in ("circle", "ellipse"):
        rx, ry = (f("r"), f("r")) if tag == "circle" else (f("rx"), f("ry"))
        return "M%r %ra%r %r 0 1 0 %r 0a%r %r 0 1 0 %r 0z" % (
            f("cx") - rx, f("cy"), rx, ry, 2 * rx, rx, ry, -2 * rx)
    if tag == "rect":
        x, y, w, h = f("x"), f("y"), f("width"), f("height")
        r = min(f("rx", f("ry")), w / 2, h / 2)
        if not r:
            return "M%r %rh%rv%rh%rz" % (x, y, w, h, -w)
        a = "a%r %r 0 0 1 " % (r, r)
        return "M%r %rh%r%s%r %rv%r%s%r %rh%r%s%r %rv%r%s%r %rz" % (
            x + r, y, w - 2 * r, a, r, r, h - 2 * r, a, -r, r, 2 * r - w, a, -r, -r, 2 * r - h, a, r, -r)
    raise ValueError("элемент <%s>" % tag)


def walk(el, m, line, out):
    tag = el.tag.split("}")[-1]
    if tag in ("title", "desc", "defs", "metadata", "style", "namedview",
               "linearGradient", "radialGradient", "clipPath", "mask"):
        return
    if line and el.get("fill") == "none" and el.get("stroke") == "none":
        return  # невидимая рамка поля у tabler
    m = mul(m, transform(el.get("transform")))
    if tag in ("svg", "g"):
        for c in el:
            walk(c, m, line, out)
        return
    if line and el.get("fill", "none") not in ("none", "") and el.get("stroke") in (None, "none"):
        # Точка-заливка внутри линейного знака (зрачок, лампочка): обводим её нулевым отрезком.
        if tag == "circle":
            c = "M%s %sh0" % (el.get("cx", "0"), el.get("cy", "0"))
            out.append(moved(segments(c), m))
            return
    out.append(moved(segments(shape(tag, el.attrib)), m))


def inside(segs, box):
    """Только контуры, которые хоть точкой попадают в box."""
    out, part = [], []
    for s in segs + [("M", [0, 0])]:
        if s[0] == "M" and part:
            pts = [p[1][-2:] for p in part if p[1]]
            if any(box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3] for x, y in pts):
                out += part
            part = []
        part.append(s)
    return out


CACHE = {}


def get(url):
    if url not in CACHE:
        req = urllib.request.Request(url, headers={"User-Agent": "splify2-lists icons"})
        for n in range(5):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    CACHE[url] = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code != 429 or n == 4:
                    raise
                time.sleep(20 * (n + 1))  # источник просит не частить
    return CACHE[url]


def fetch(icon):
    url, _, name = icon["source"].partition("#")
    if not url.startswith("https://"):
        raise ValueError("source не https://")
    if name:
        s = json.loads(get(url).decode("utf-8"))
        i = s["icons"][s.get("aliases", {}).get(name, {}).get("parent", name)]
        view = [i.get("left", 0), i.get("top", 0),
                i.get("width", s.get("width", 16)), i.get("height", s.get("height", 16))]
        svg = ET.fromstring('<svg xmlns:xlink="http://www.w3.org/1999/xlink">%s</svg>' % i["body"])
    else:
        svg = ET.fromstring(get(url))
        view = [float(t) for t in NUM.findall(svg.get("viewBox") or "0 0 %s %s" % (svg.get("width"), svg.get("height")))]
    shapes = []
    walk(svg, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), "w" in icon, shapes)
    segs = sum([shapes[n] for n in icon.get("pick", range(len(shapes)))], [])
    if "box" in icon:
        view = [float(t) for t in icon["box"].split()]
        segs = inside(segs, view)
    side = max(view[2], view[3])
    x, y = view[0] - (side - view[2]) / 2, view[1] - (side - view[3]) / 2
    k = 24 / side
    return compact(moved(segs, (k, 0, 0, k, -x * k, -y * k)))


# ---- файл ----------------------------------------------------------------------------

def version(doc):
    """Отпечаток содержимого: по нему панель видит, что её вшитый набор — тот же самый."""
    body = json.dumps([doc["icons"], doc["lists"]], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def save(doc):
    doc["version"] = version(doc)
    line = lambda o: json.dumps(o, ensure_ascii=False)
    rows = lambda o: ",\n".join("    %s: %s" % (line(k), line(o[k])) for k in o)
    text = '{\n  "schema": 1,\n  "version": %s,\n  "icons": {\n%s\n  },\n  "lists": {\n%s\n  },\n  "without": {\n%s\n  }\n}\n' % (
        line(doc["version"]), rows(doc["icons"]), rows(doc["lists"]), rows(doc["without"]))
    with open(FILE, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def problems(doc, size):
    bad = []
    if size > MAX_FILE:
        bad.append("файл больше %d байт" % MAX_FILE)
    if doc.get("schema") != 1:
        return bad + ["schema не 1"]
    icons, lists, without = (doc.get(k) for k in ("icons", "lists", "without"))
    if not all(isinstance(t, dict) for t in (icons, lists, without)):
        return bad + ["icons, lists и without должны быть объектами"]
    if len(icons) > MAX_ICONS or len(lists) > MAX_LISTS:
        bad.append("слишком много записей")
    for k, i in icons.items():
        if not KEY_RE.fullmatch(k):
            bad.append("%s: ключ — строчная латиница, цифры и дефис" % k)
        if not isinstance(i, dict):
            bad.append("%s: не объект" % k)
            continue
        d = i.get("d")
        if not isinstance(d, str) or len(d) > MAX_PATH or not PATH_RE.fullmatch(d):
            bad.append("%s: d — не путь или длиннее %d" % (k, MAX_PATH))
        else:
            try:
                segments(d)
            except (ValueError, IndexError) as e:
                bad.append("%s: %s" % (k, e))
        if not isinstance(i.get("color"), str) or not COLOR_RE.fullmatch(i["color"]):
            bad.append("%s: color — не #rrggbb" % k)
        if "w" in i and (isinstance(i["w"], bool) or not isinstance(i["w"], (int, float)) or not 0.5 <= i["w"] <= 4):
            bad.append("%s: w — число от 0.5 до 4" % k)
        if i.get("evenodd", True) is not True:
            bad.append("%s: evenodd — только true" % k)
        for f in ("source", "license"):
            if not isinstance(i.get(f), str) or not i[f].strip():
                bad.append("%s: нет %s" % (k, f))
    for lid, k in lists.items():
        if not ID_RE.fullmatch(lid):
            bad.append("%s: недопустимый id" % lid)
        if k not in icons:
            bad.append("%s: нет значка %s" % (lid, k))
        if lid in without:
            bad.append("%s: и в lists, и в without" % lid)
    if not bad and doc.get("version") != version(doc):
        bad.append("version устарела — запустите python3 icons.py stamp")
    return bad


def uncovered(doc, manifest):
    known = set(doc["lists"]) | set(doc["without"])
    return [(e["id"], e.get("name_ru", e["id"])) for s in ("domain_lists", "categories")
            for e in manifest[s] if e["id"] not in known]


def main(argv):
    cmd = argv[0] if argv else "check"
    ci = os.environ.get("GITHUB_ACTIONS") == "true"
    say = lambda kind, msg: print("::%s file=icons.json::%s" % (kind, msg) if ci else "%s: %s" % (kind, msg), flush=True)
    try:
        raw = open(FILE, "rb").read()
        doc = json.loads(raw.decode("utf-8"))
        if cmd == "refresh":
            for k in argv[1:] or list(doc["icons"]):
                i = doc["icons"][k]
                doc["icons"][k] = dict([("d", fetch(i))] + [(f, v) for f, v in i.items() if f != "d"])
                print("%s: %d" % (k, len(doc["icons"][k]["d"])), flush=True)
        if cmd in ("refresh", "stamp"):
            save(doc)
            raw = open(FILE, "rb").read()
        elif cmd != "check":
            print(__doc__)
            return 2
        bad = problems(doc, len(raw))
    except Exception as e:  # noqa: BLE001 — причина уходит человеку строкой ниже
        bad = ["не разобран: %s: %s" % (type(e).__name__, e)]
    for b in bad:
        say("error", b)
    if bad:
        return 1
    # Список без значка — предупреждение: ежедневная публикация каталога из-за картинки не встаёт.
    left = uncovered(doc, json.load(open(LISTS, encoding="utf-8")))
    for lid, name in left:
        say("warning", "у списка %s (%s) нет значка — добавьте в lists или в without" % (lid, name))
    print("icons.json %s: значков %d, списков со значком %d, без значка намеренно %d, не описано %d, байт %d" %
          (doc["version"], len(doc["icons"]), len(doc["lists"]), len(doc["without"]), len(left), len(raw)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
