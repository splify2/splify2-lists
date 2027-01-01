#!/usr/bin/env python3
"""Индекс поиска по спискам каталога (schema 2, только домены).

Сборка `build.py` и так знает про каждый список только имя и ссылку. Для поиска
этого мало: нужно, что именно перечислено в файле. Модуль собирает отдельный
документ schema 2: уникальные домены хранятся с перевёрнутыми метками
(`com.google.adservice`) и фронт-кодированием в общем отсортированном словаре,
а каждая запись ссылается на них номерами (дельта-varint в base64). В `lists.json`
остаётся только имя файла индекса. IP-подсети в индекс не попадают: поиск по
адресам не поддерживается.

Свои списки читаются из `lists/`; чужие `.srs` скачиваются по закреплённой в
записи ссылке и разбираются встроенным парсером sing-box SRS v1..v5. Внешних
зависимостей нет — только стандартная библиотека Python 3.8+.
"""

import base64
import ipaddress
import re
import zlib

# IPv4, IPv4/len или диапазон IPv4-IPv4 — тот же разбор, что в build.ADDR_RE.
ADDR_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(/\d{1,2})?$|^\d{1,3}(\.\d{1,3}){3}-\d{1,3}(\.\d{1,3}){3}$")


# ---------------------------------------------------------------------------
# Парсер sing-box SRS (те же версии 1..5, что понимает steer srs-read).

class _Rd:
    def __init__(self, b):
        self.b = b
        self.p = 0

    def u8(self):
        if self.p >= len(self.b):
            raise ValueError("EOF")
        v = self.b[self.p]
        self.p += 1
        return v

    def take(self, n):
        if n < 0 or self.p + n > len(self.b):
            raise ValueError("EOF bytes")
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def uvarint(self):
        x = s = 0
        while True:
            c = self.u8()
            x |= (c & 0x7F) << s
            if not (c & 0x80):
                return x
            s += 7
            if s > 63:
                raise ValueError("varint too big")

    def u64be(self):
        v = 0
        for _ in range(8):
            v = (v << 8) | self.u8()
        return v

    def string(self):
        return self.take(self.uvarint()).decode("utf-8", "strict")

    def strings(self):
        return [self.string() for _ in range(self.uvarint())]


def _bit(words, i):
    if i >> 6 >= len(words):
        return 0
    return (words[i >> 6] >> (i & 63)) & 1


def _u64_array(r):
    n = r.uvarint()
    if n > 1_000_000:
        raise ValueError("u64 array too big")
    return [r.u64be() for _ in range(n)]


def _unreverse(b):
    return "".join(reversed(b.decode("utf-8", "replace")))


def _walk_domain_matcher(r):
    r.u8()  # reserved
    leaves = _u64_array(r)
    bitmap = _u64_array(r)
    nlab = r.uvarint()
    labels = r.take(nlab)
    nbits = len(bitmap) * 64
    ones = []
    for wi, w in enumerate(bitmap):
        while w:
            low = w & -w
            ones.append((wi << 6) + low.bit_length() - 1)
            w ^= low
    out = []
    stack = [(0, 0, 0, 0)]  # node, bitmap index, key length, last label
    key = bytearray()
    while stack:
        node, bm, plen, label = stack.pop()
        if plen > 0:
            if len(key) < plen:
                key.extend(b"\0" * (plen - len(key)))
            key[plen - 1] = label
        if _bit(leaves, node):
            raw = bytes(key[:plen])
            if raw:
                term = raw[-1]
                if term == 0x0A:      # root label — суффикс
                    out.append(("suffix", _unreverse(raw[:-1])))
                elif term == 0x0D:    # префикс — шаблон *.domain
                    out.append(("wildcard", _unreverse(raw[:-1])))
                else:
                    out.append(("exact", _unreverse(raw)))
        zeros = bm - node
        i = bm
        while i < nbits and _bit(bitmap, i) == 0:
            if zeros >= nlab:
                raise ValueError("matcher labels")
            child = zeros + 1
            if child > len(ones):
                raise ValueError("matcher select1")
            pos = ones[child - 1]
            if plen + 1 > len(key):
                key.extend(b"\0" * (plen + 1 - len(key)))
            stack.append((child, pos + 1, plen + 1, labels[zeros]))
            zeros += 1
            i += 1
    return out


def _ipset_ranges(r):
    if r.u8() != 1:
        raise ValueError("ipset version")
    n = r.u64be()
    if n > 10_000_000:
        raise ValueError("ipset too big")
    out = []
    for _ in range(n):
        la = r.uvarint()
        a = r.take(la)
        lb = r.uvarint()
        b = r.take(lb)
        if la != lb or la not in (4, 16):
            raise ValueError("ipset addr length")
        out.append((ipaddress.ip_address(a), ipaddress.ip_address(b)))
    return out


def _ranges_to_cidrs(ranges):
    out = []
    for group in ([(a, b) for a, b in ranges if a.version == 4],
                  [(a, b) for a, b in ranges if a.version == 6]):
        for a, b in group:
            if int(b) < int(a):
                raise ValueError("reversed ip range")
            out.extend(str(net) for net in ipaddress.summarize_address_range(a, b))
    return out


def _skip_u16_list(r):
    r.take(r.uvarint() * 2)


def _skip_iface_addr(r):
    for _ in range(r.uvarint()):
        r.u8()
        for _ in range(r.uvarint()):
            r.take(r.uvarint())
            r.take(1)


def _parse_rule(r, res, depth=0):
    if depth > 100:
        raise ValueError("rule depth")
    kind = r.u8()
    if kind == 0:
        while True:
            t = r.u8()
            if t == 0xFF:
                if r.u8():
                    res["restricted"] = True
                return
            if t == 2:
                res["domains"].extend(_walk_domain_matcher(r))
            elif t == 3:
                res["keywords"].extend(r.strings())
            elif t == 4:
                res["regexes"].extend(r.strings())
            elif t == 6:
                res["cidrs"].extend(_ranges_to_cidrs(_ipset_ranges(r)))
            elif t == 1 or t in (8, 10, 11, 12, 13, 14, 15, 17, 18, 23):
                res["restricted"] = True
                r.strings()
            elif t == 0 or t == 7 or t == 9:
                res["restricted"] = True
                _skip_u16_list(r)
            elif t == 5:
                res["restricted"] = True
                _ipset_ranges(r)
            elif t in (19, 20):
                res["restricted"] = True
            elif t == 16:
                res["restricted"] = True
                _walk_domain_matcher(r)
            elif t == 21:
                res["restricted"] = True
                _skip_iface_addr(r)
            elif t == 22:
                res["restricted"] = True
                for _ in range(r.uvarint()):
                    r.take(r.uvarint())
                    r.take(1)
            else:
                raise ValueError("unknown SRS rule item %d" % t)
    elif kind == 1:
        res["restricted"] = True
        if r.u8() > 1:
            raise ValueError("logical mode")
        for _ in range(r.uvarint()):
            _parse_rule(r, res, depth + 1)
        if r.u8():
            res["restricted"] = True
    else:
        raise ValueError("unknown SRS rule kind %d" % kind)


def parse_srs(data):
    """Возвращает domains[(kind, value)], cidrs[], keywords[], regexes[], restricted."""
    if data[:3] != b"SRS":
        raise ValueError("not SRS")
    ver = data[3]
    if not 1 <= ver <= 5:
        raise ValueError("SRS version %d" % ver)
    raw = zlib.decompress(data[4:])
    r = _Rd(raw)
    res = {"domains": [], "cidrs": [], "keywords": [], "regexes": [], "restricted": False}
    for _ in range(r.uvarint()):
        _parse_rule(r, res)
    if r.p != len(raw):
        raise ValueError("SRS trailing bytes")
    out = []
    for typ, val in res["domains"]:
        v = val.lower().strip()
        if typ == "suffix":
            v = v.lstrip(".")
        elif typ == "wildcard":
            v = "." + v.lstrip(".")
        if v and v != ".":
            out.append((typ, v))
    return {"domains": out, "cidrs": sorted(set(res["cidrs"])),
            "keywords": sorted(set(x.lower() for x in res["keywords"])),
            "regexes": sorted(set(res["regexes"])), "restricted": res["restricted"]}


# ---------------------------------------------------------------------------
# Извлечение значений для поиска (только домены).

def index_own(path, section=None):
    """Свой плоский список (lists/<file>): только домены, адресные строки пропускаются."""
    lines = []
    for ln in open(path, encoding="utf-8", errors="replace").read().splitlines():
        s = ln.strip()
        if s and not s.startswith("#"):
            lines.append(s)
    return sorted({x.lower().rstrip(".") for x in lines if not ADDR_RE.match(x)})


def _srs_fields(parsed):
    domains = sorted({v for _typ, v in parsed["domains"]})
    partial = bool(parsed["restricted"] or parsed["keywords"] or parsed["regexes"])
    return domains, partial


# ---------------------------------------------------------------------------
# Упаковка схемы 2.
#
# Значения повторяются между списками (itdoginfo и b4geoip делят домены и
# подсети), поэтому хранить их в каждой записи — это платить за дубли и
# JSON-обвязку. Здесь они лежат один раз, отсортированными и фронт-кодированными:
# строка `<длина общего префикса в hex> <остаток>`. Запись списка хранит только
# номера значений в общем словаре — дельта-varint в base64.

def _front_code(values):
    out = []
    prev = ""
    for value in values:
        if not isinstance(value, str) or not value or "\n" in value or "\r" in value:
            raise ValueError("bad index value")
        i = 0
        n = min(len(prev), len(value))
        while i < n and prev[i] == value[i]:
            i += 1
        out.append("%x %s" % (i, value[i:]))
        prev = value
    return "\n".join(out)


def _pack_indices(indices, size):
    out = bytearray()
    prev = -1
    for idx in sorted(set(indices)):
        if not isinstance(idx, int) or idx < 0 or idx >= size:
            raise ValueError("index out of bounds")
        delta = idx - prev - 1
        prev = idx
        while delta >= 0x80:
            out.append((delta & 0x7F) | 0x80)
            delta >>= 7
        out.append(delta)
    return base64.b64encode(bytes(out)).decode("ascii")


def _rev_labels(domain):
    """Домен с перевёрнутыми метками: adservice.google.com -> com.google.adservice."""
    lead = domain.startswith(".")
    core = domain[1:] if lead else domain
    rev = ".".join(reversed(core.split(".")))
    return "." + rev if lead else rev


def encode_index(bags, version):
    """{id: (domains, partial)} -> документ schema 2 (индексируются только домены)."""
    clean = {}
    all_domains = set()
    for id, (domains, partial) in bags.items():
        ds = sorted({d.lower() for d in domains if isinstance(d, str) and d})
        clean[id] = (ds, bool(partial))
        all_domains.update(ds)
    ordered = sorted(all_domains, key=_rev_labels)
    stored = [_rev_labels(d) for d in ordered]
    dpos = {v: i for i, v in enumerate(ordered)}
    entries = {}
    for id, (ds, partial) in clean.items():
        entries[id] = [
            _pack_indices([dpos[d] for d in ds], len(ordered)),
            1 if partial else 0,
        ]
    return {
        "schema": 2,
        "version": version,
        "domains": _front_code(stored),
        "entries": entries,
    }


def build_index(manifest, lists_dir, fetch):
    """Собирает индекс schema 2 по записям manifest.

    Возвращает (doc, stats): doc — {"schema":2,"version":...,"domains":...,
    "entries":{id:[домены, partial]}}, stats — счётчики для журнала сборки.
    В индекс попадают только домены: поиск по IP-адресам не поддерживается.
    fetch(url) -> bytes, обычно build.get. Один и тот же SRS из двух разделов
    (домены и подсети) разбирается один раз.
    """
    cache = {}
    bags = {}
    skipped = []
    for section in ("domain_lists", "categories"):
        for row in manifest.get(section, []):
            if row.get("format") == "srs":
                url = row.get("url")
                if not url:
                    continue
                if url not in cache:
                    # Чужой файл не скачался или не разобрался — каталог из-за поиска не ждёт:
                    # список остаётся в нём и находится по названию.
                    try:
                        cache[url] = parse_srs(fetch(url))
                    except Exception as e:  # noqa: BLE001 — причина уходит в журнал сборки
                        cache[url] = None
                        skipped.append("%s: %s" % (row["id"], e))
                if cache[url] is None:
                    continue
                domains, partial = _srs_fields(cache[url])
            else:
                path = "%s/%s" % (lists_dir.rstrip("/"), row["file"])
                domains = index_own(path, section)
                partial = False
            bags[row["id"]] = (domains, partial)
    doc = encode_index(bags, str(manifest.get("version", "")))
    stats = {
        "domains": sum(len(ds) for ds, _partial in bags.values()),
        "partial": sum(1 for _ds, partial in bags.values() if partial),
        "skipped": skipped,
    }
    return doc, stats
