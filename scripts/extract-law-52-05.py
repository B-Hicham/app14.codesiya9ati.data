"""Law 52.05 (Adala consolidated PDF, updated 11 Aug 2016) -> structured JSON.

Rebuilds each visual line from glyph positions (right-to-left), fixes
ligatures (zero-width glyphs stored in reverse), keeps body text only
(footnotes / amendment notes are size 13 and dropped), then splits into
books / titles / chapters / sections and articles.

usage: python -I extract_law2.py <pylib> <pdf> <out.json> <debug.txt>
"""
import json
import re
import sys

sys.path.insert(0, sys.argv[1])
sys.stdout.reconfigure(encoding="utf-8")
import pymupdf  # noqa: E402

BODY_MIN = 15.5  # body 16, headings 19-22; footnotes 13, markers 10.6-11
LTR = re.compile(r"[0-9A-Za-z]")
LTR_JOIN = set(".,/-:() ")


def units_of_span(span):
    """Yield (text, x_right, baseline) units with ligatures restored."""
    chars = span["chars"]
    i = 0
    while i < len(chars):
        j = i
        while (
            j < len(chars) - 1
            and not chars[j]["c"].isspace()
            and chars[j]["bbox"][2] - chars[j]["bbox"][0] < 0.01
        ):
            j += 1
        grp = chars[i : j + 1]
        text = "".join(c["c"] for c in grp)
        if len(grp) > 1:
            text = text[::-1]
        last = grp[-1]
        yield text, max(c["bbox"][2] for c in grp), last["origin"][1], last["bbox"][0]
        i = j + 1


def fix_ltr_runs(units):
    """Units are in RTL visual order; put digit/Latin runs back in LTR order."""
    out, k = [], 0
    while k < len(units):
        if LTR.search(units[k]):
            m = k
            while m + 1 < len(units) and (
                LTR.search(units[m + 1])
                or (units[m + 1] in LTR_JOIN and m + 2 < len(units) and LTR.search(units[m + 2]))
            ):
                m += 1
            out.extend(reversed(units[k : m + 1]))
            k = m + 1
        else:
            out.append(units[k])
            k += 1
    return out


MIRROR = str.maketrans({"(": ")", ")": "(", "[": "]", "]": "["})


def page_lines(page):
    items = []  # (baseline, x_right, text, size, bold)
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["size"] < BODY_MIN:
                    continue
                bold = bool(s["flags"] & 16)
                for text, xr, y, xl in units_of_span(s):
                    items.append((y, xr, text, s["size"], bold, xl))
    items.sort(key=lambda t: t[0])
    lines, cur = [], []
    for it in items:
        if cur and abs(it[0] - cur[-1][0]) > 4:
            lines.append(cur)
            cur = []
        cur.append(it)
    if cur:
        lines.append(cur)
    result = []
    for ln in lines:
        ln.sort(key=lambda t: -t[1])
        # explicit gap -> space (glyphs far apart with no space char)
        texts = []
        for a, b in zip(ln, ln[1:] + [None]):
            texts.append(a[2])
            if b is not None and a[5] - b[1] > 2.5 and not a[2].isspace() and not b[2].isspace():
                texts.append(" ")
        texts = fix_ltr_runs(texts)
        t = "".join(texts)
        # mirror brackets in Arabic text (not inside Latin runs like E(B))
        if not re.fullmatch(r"[\x00-\x7f\s]*", t):
            t = t.translate(MIRROR)
        t = re.sub(r"[-]", "•", t)
        t = re.sub(r"\s+", " ", t).strip()
        if not t or re.fullmatch(r"-\s*\d+\s*-", t):  # page number
            continue
        size = max(x[3] for x in ln)
        bold = any(x[4] for x in ln)
        result.append((t, size, bold))
    return result


HEAD_RE = re.compile(r"^(الكتاب|القسم|الباب|الفرع|الجزء)\s")
ART_RE = re.compile(r"^المادة\s*(\d+(?:\s*-\s*\d+)?(?:\s*(?:مكررة|المكررة)(?:\s*\d+)?)?)\s*(.*)$")


def norm_number(n):
    n = re.sub(r"\s+", "", n)
    m = re.fullmatch(r"(\d+)-(\d+)", n)
    if m:  # shown as 1-61 in RTL -> article 61-1
        a, b = int(m.group(1)), int(m.group(2))
        n = f"{max(a, b)}-{min(a, b)}"
    return n


def build(lines):
    articles, heads, cur = [], {}, None
    level = {"الكتاب": 0, "القسم": 1, "الباب": 2, "الفرع": 3, "الجزء": 0}
    started = False
    for t, size, bold in lines:
        m = ART_RE.match(t)
        if bold and m and not m.group(2).strip():
            started = True
            cur = {
                "number": norm_number(m.group(1)),
                "path": [heads[k] for k in sorted(heads)],
                "lines": [m.group(2)] if m.group(2).strip() else [],
            }
            articles.append(cur)
            continue
        hm = HEAD_RE.match(t)
        if bold and hm and size >= 18:
            started = True
            lv = level[hm.group(1)]
            heads = {k: v for k, v in heads.items() if k < lv}
            heads[lv] = t
            cur = None
            continue
        if started and cur is not None:
            cur["lines"].append(t)
    return articles


def join_paragraphs(lines):
    paras, buf = [], ""
    for t in lines:
        new_para = t.startswith(("•", "-", "–")) or re.match(r"^\d{1,2}\s*[-–.)]\s*(?!\d)", t)
        if buf and (new_para or buf.endswith((".", "؛", ":", "؟"))):
            paras.append(buf)
            buf = t
        else:
            buf = f"{buf} {t}".strip()
    if buf:
        paras.append(buf)
    return [clean(p) for p in paras]


def clean(p):
    p = re.sub(r"\s+([،؛:.,])", r"\1", p)
    # brackets around short Latin/number codes: )A( (A( )A) -> (A)
    for _ in range(2):
        p = re.sub(r"[()]\s*([A-Za-z0-9][A-Za-z0-9 .]{0,12}?)\s*[()]", r"(\1)", p)
    p = re.sub(r"\(\s*([A-Z])\s+(\d)\s*\)", r"(\1\2)", p)  # (A 1) -> (A1)
    # licence categories E(B) / E(C) / E(D): bidi-garbled in the PDF
    for ar, la in (("ب", "B"), ("ج", "C"), ("د", "D")):
        p = re.sub(
            r'["«»]?\s*هـ?\s*["«»]?\s*[()]\s*' + ar + r'\s*[()]\s*["«»]?\s*'
            r"[()\s]*(?:E[()\s]*" + la + "|" + la + r"[()\s]*E)[()]*",
            f"«هـ ({ar})» (E({la}))",
            p,
        )
    p = p.replace("»ج«", "«ج»").replace("(E(B)) (و", "(E(B)) و")
    p = re.sub(r"\)\)(?=[ء-ي])", ")) ", p)
    for bad, good in FIXES:
        p = p.replace(bad, good)
    p = fix_parens(p)
    p = re.sub(r"^([أبجده])\(\s*", r"\1) ", p)  # list markers أ( -> أ)
    # stretched letters (tatweel) except the category letter هـ
    p = re.sub(r"(?<!ه)ـ+|ـ{2,}", "", p)
    p = re.sub(r"\s{2,}", " ", p).strip()
    for bad, good in POST_FIXES:
        p = p.replace(bad, good)
    return p


POST_FIXES = [
    ("من أ( أعلاه", "من أ) أعلاه"),
    ("وت عويض الظهـير الش ريف الص ادر", "وتعويض الظهير الشريف الصادر"),
    ("ال ظ ه ي ر ال ش ري ف رق م 1.91.109 ب تاري خ 6 ص ف ر1413",
     "الظهير الشريف رقم 1.91.109 بتاريخ 6 صفر 1413"),
]


FIXES = [
    ("«أ1» «(A1)", "«أ1» (A1)"),
    ('"هـ" "د" ((E)D))', "«هـ (د)» (E(D))"),
    ("أشهر الموالية «لانصرام", "أشهر الموالية لانصرام"),
    ("بعلامة قف ) ج.", "بعلامة قف؛\nج."),
    ("من أ( أعلاه", "من أ) أعلاه"),
    ("مصمم ة", "مصممة"),
    ("الإثبا ت", "الإثبات"),
    ("إذ ا كانت", "إذا كانت"),
    ("أجل س نة", "أجل سنة"),
]


def fix_parens(p):
    """Repair brackets the PDF stored mirrored: ')19 يناير 1953(' -> '(...)'."""
    out, depth, rev = [], 0, 0
    for ch in p:
        if ch == ")" and depth == 0:
            out.append("(")
            depth, rev = 1, rev + 1
        elif ch == "(" and rev and depth == 1:
            out.append(")")
            depth, rev = 0, rev - 1
        elif ch == "(":
            depth += 1
            out.append(ch)
        elif ch == ")":
            depth -= 1
            out.append(ch)
        else:
            out.append(ch)
    return "".join(out)




doc = pymupdf.open(sys.argv[2])
all_lines = []
with open(sys.argv[4], "w", encoding="utf-8") as dbg:
    for n, p in enumerate(doc, 1):
        pl = page_lines(p)
        dbg.write(f"\n<<<PAGE {n}>>>\n")
        for t, s, b in pl:
            dbg.write(f"[{s:.0f}{'B' if b else ''}] {t}\n")
        all_lines.extend(pl)

arts = build(all_lines)
out = []
for a in arts:
    out.append({
        "number": a["number"],
        "path": a["path"],
        "text": "\n".join(join_paragraphs(a["lines"]))
        or "نُسخت هذه المادة بمقتضى المادة الأولى من القانون رقم 116.14.",
    })
json.dump(out, open(sys.argv[3], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
nums = [a["number"] for a in out]
print("articles:", len(out), "first:", nums[:5], "last:", nums[-5:])
print("empty texts:", sum(1 for a in out if not a["text"].strip()))
