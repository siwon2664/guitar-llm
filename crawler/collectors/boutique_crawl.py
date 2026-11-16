"""부티크 브랜드(Squarespace 사이트) 스펙 수집 — James Tyler, Don Grosh, Chapman.

세 사이트 모두 스펙이 표가 아니라 본문 글에 '<strong>라벨</strong> 값' 형태로 적혀 있음.
  Tyler  : <strong>NECK: </strong>Quartersawn Maple ...<br>Optional: ...
  Grosh  : <strong>Neck Wood</strong>: Maple/Indian Rosewood<br> ...  ('Custom Options' 앞까지만 = 기본 사양)
  Chapman: <strong>SCALE LENGTH</strong> 648mm (~25.5”)<br><br> ...
'Optional:'로 시작하는 줄은 옵션 → <필드>_optional 로 따로 저장.

robots.txt(Squarespace 기본값): 모델 페이지 허용, AI 봇도 일반 규칙과 같음. 6~9초 간격.
사용:  python boutique_crawl.py tyler|grosh|chapman
"""
# 이 파일은 crawler/collectors/ 안에 있음 → crawler/ 를 import 경로에 넣고, 상대 경로(data/, saved_html/ …)는 crawler/ 기준으로 맞춤
import os as _os, sys as _sys
from pathlib import Path as _Path
CRAWLER_DIR = _Path(__file__).resolve().parents[1]
_sys.path.insert(0, str(CRAWLER_DIR))
import csv
import datetime as dt
import hashlib
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString, Tag

import spec_crawler as sc

SITES = {
    "tyler": ("James Tyler", "https://www.tylerguitars.com", [
        "classic", "tylerbastar", "ultimate-weapon", "studio-elite2", "studio-elite-hd", "studio-elite-hdp",
        "mongoose-special", "mongoose-retro", "burning-water", "burning-water-2k", "ultimate-weapon-hd",
        "black-classic", "black-classic-level-2", "dann-huff-black-classic", "anniversary-guitar",
        "classic-japan", "studio-elite-hd-japan", "studio-elite-hdp-japan", "tylerbastar-japan",
        "jtg", "jtg-mk1", "jtg-mk1-fr", "jtg-m1"]),
    "grosh": ("Don Grosh", "https://www.groshguitars.com", [
        "retro-classic", "nos-retro", "retroclassicvt", "retro-classic-hollow-vt", "nos-vintage-t", "nos-hollow-t",
        "electrojet", "electrojet-vt", "sunset-79", "bent-top-custom", "hollow-bent-top-custom", "nos-maple-top",
        "super-jet", "turbo-jet", "turbo-jet-hollow", "baritone-1", "roasted-pine-nos-retro",
        "roasted-pine-nos-vintage-t", "roasted-pine-deltajet", "mark-lettieri",
        "t4bass", "p4bass", "j4bass", "j5bass"]),
    "chapman": ("Chapman", "https://www.chapmanguitars.com", [
        "chris-robertson", "law-maker-legacy", "peter-honore-dpt", "pegasus", "law-maker-baritone-legacy",
        "ghost-fret-classic", "ghost-fret-modern", "ml1-pro-modern", "ml1-pro-baritone-modern",
        "ml1-pro-7-string-modern", "ml2-pro", "ml3-pro-traditional", "ml1-pro-x", "ml3-pro-x",
        "ml3-pro-semi-hollow", "ml3-pro-thin-line-classic", "ml3-pro-modern", "diego-cavallotti-red-mist",
        "ml1-modern", "ml1-modern-baritone", "ml3-modern", "ml2", "ml3-traditional", "ml1-x", "guardian",
        "law-maker-classic", "law-maker-traditional", "scout-legacy", "law-maker-legacy-2026",
        "scout-traditional", "peter-honore-dpt-ii"]),
}
STOP = re.compile(r"^(custom options|view all guitars|find a dealer|wiring diagram|pickup switching)\b", re.I)


def lines_of(p):
    """<p> → [(라벨, 값)] — <br> 기준으로 줄을 나누고, 줄 앞쪽 <strong>들을 라벨로."""
    lines, cur = [], []

    def walk(node, strong):
        for ch in node.children:
            if isinstance(ch, NavigableString):
                if str(ch).strip():
                    cur.append((str(ch), strong))
            elif isinstance(ch, Tag):
                if ch.name == "br":
                    lines.append(cur[:]); cur.clear()
                else:
                    walk(ch, strong or ch.name in ("strong", "b"))
    walk(p, False)
    lines.append(cur)
    out = []
    for ln in lines:
        if not ln:
            continue
        label, i = [], 0
        while i < len(ln) and ln[i][1]:
            label.append(ln[i][0]); i += 1
        value = " ".join(t for t, _ in ln[i:])
        label = sc.clean(" ".join(label))
        value = sc.clean(value).lstrip(":").strip()
        if label.endswith(":") and not value and i < len(ln):
            pass
        out.append((label, value))
    return out


def extract(html):
    s = BeautifulSoup(html, "html.parser")
    for x in s(["script", "style", "noscript", "nav", "header", "footer"]):
        x.decompose()
    specs, last = {}, None
    for p in s.find_all(["p", "h1", "h2", "h3", "h4"]):
        if STOP.match(p.get_text(" ", strip=True)):
            break
        if p.name != "p":
            continue
        for label, value in lines_of(p):
            if label and STOP.match(label):
                return specs
            if label:
                lab = label.rstrip(":").strip()
                if ":" in lab and not value:            # '<strong>Base Price: $4100</strong>'
                    lab, value = [x.strip() for x in lab.split(":", 1)]
                f = sc.to_field(lab)
                if not f or len(f) > 40 or not value or len(value) > 300:
                    last = None
                    continue
                if f in specs:
                    continue
                specs[f] = value
                last = f
            elif last and value:
                if value.lower().startswith("optional"):
                    k = last + "_optional"
                    specs[k] = (specs.get(k, "") + " / " if k in specs else "") + value.split(":", 1)[-1].strip()
                # 그 밖의 이어지는 줄은 설명문이라 버림
    return tidy(specs)


ALIAS = {"neck": "neck_material", "fretboard": "fingerboard_material", "pickups": "pickup_configuration",
         "control_system": "controls", "hardware": "hardware_finish", "fret_markers": "side_dots",
         "pickup_config_controls": "pickup_configuration", "body_type": "body_construction",
         # Chapman 구형 페이지 표기
         "scale": "scale_length", "neck_radius": "fingerboard_radius", "bridge_pu": "bridge_pickup",
         "neck_pu": "neck_pickup", "middle_pu": "middle_pickup", "pick_config": "pickup_configuration",
         "switch_type": "switching", "side_inlays": "side_dots", "fret_inlays": "position_inlays",
         "hw_colour": "hardware_finish", "neckthickness": "neck_thickness"}
DROP = re.compile(r"^(gig_bag|available_in|base_price|price|case|colors?|finishes|position_\d|magnet|dc_resistance|.*_price)$")
IN = r'(\d*\.\d+|\d+(?:[\s-]+\d+/\d+)?)\s*["”″]'


def tidy(specs):
    out = {}
    for f, v in specs.items():
        base = f[:-9] if f.endswith("_optional") else ""
        f = ALIAS.get(f, f) if not base else ALIAS.get(base, base) + "_optional"
        if DROP.match(f):
            continue
        out.setdefault(f, v)
    # Grosh: '10"Nut Width: 1 5/8"'처럼 두 항목이 붙은 경우
    for f in list(out):
        m = re.match(r'(.*?)\s*Nut Width\s*:\s*(.+)$', out[f])
        if m:
            out[f] = m.group(1); out.setdefault("nut_width", m.group(2))
    # Chapman: 'NUT 42mm, 22F 57mm' / '1F 22.5mm 12F 23mm' / 너트 재질 앞의 폭
    # Chapman 구형: 'neck_width': '1st 43mm, 12th 52mm'
    m = re.match(r"\s*1st\s*([\d.]+)\s*mm,?\s*12th\s*([\d.]+)\s*mm", out.get("neck_width", ""))
    if m:
        out.pop("neck_width"); out.setdefault("nut_width", m.group(1) + " mm (1st fret)")
        out["neck_width_12th"] = m.group(2) + " mm"
    out.pop("gig_bag", None); out.pop("available_in", None)
    v = out.pop("neck_size_width", "")
    m = re.search(r"NUT\s*([\d.]+)\s*mm", v)
    if m: out.setdefault("nut_width", m.group(1) + " mm")
    m = re.search(r"(\d+)F\s*([\d.]+)\s*mm", v)
    if m: out["neck_width_at_body"] = f"{m.group(2)} mm ({m.group(1)}th fret)"
    v = out.pop("neck_thickness", "")
    for fr, key in (("1F", "neck_depth_1st"), ("12F", "neck_depth_12th")):
        m = re.search(rf"\b{fr}\s*([\d.]+)\s*mm", v)
        if m: out[key] = m.group(1) + " mm (fret 포함)"
    m = re.match(r"\s*([\d.]+)\s*mm\s+(.+)", out.get("nut_material", ""))
    if m:
        out.setdefault("nut_width", m.group(1) + " mm"); out["nut_material"] = m.group(2)
    # Grosh 넥 셰이프 '(.850"/.950")' → 1·12프렛 두께
    m = re.search(r'\(?\s*(\.\d{3})"?\s*/\s*(\.\d{3})"?', out.get("neck_shape", ""))
    if m:
        out.setdefault("neck_depth_1st", m.group(1) + '"'); out.setdefault("neck_depth_12th", m.group(2) + '"')
    return out


def main(key):
    name, base, slugs = SITES[key]
    sc.BRANDS[key] = {"name": name, "base": base, "url_keywords": [], "url_exclude": [], "other_brands": [],
                      "model_re": r"(?!)", "url_model_re": r"\.com/([a-z0-9-]+)", "spec_css": None}
    sc.set_brand(key)
    sc.MM_FIELDS.update({"neck_depth_1st", "neck_depth_12th"})
    sc.RAW_DIR.mkdir(parents=True, exist_ok=True)
    sess = sc.PoliteSession()
    today = dt.date.today().isoformat()
    rows, n = [], 0
    for slug in slugs:
        url = f"{base}/{slug}"
        cache = sc.RAW_DIR / (hashlib.md5(url.encode()).hexdigest() + ".html")
        try:
            html = cache.read_text(encoding="utf-8") if cache.exists() else sess.get(url)
            cache.write_text(html, encoding="utf-8")
        except Exception as e:
            sc.log(f"실패 {url}: {e}")
            continue
        specs = extract(html)
        specs = {k: v for k, v in specs.items() if k not in sc.SKIP_LABELS}
        title = BeautifulSoup(html, "html.parser").title
        model = sc.clean(title.get_text().split("—")[0].split("|")[0]) if title else slug
        if len(specs) < 5:
            sc.log(f"  건너뜀 (스펙 {len(specs)}개): {slug}")
            continue
        p = {"name": model, "model_number": slug, "series": "", "specs": specs, "url": url}
        r = sc.product_to_rows(p, today)
        rows += r; n += 1
        sc.log(f"  {model}: {len(r)}개 항목")
    with open(sc.OUT_CSV, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=sc.FIELDS, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)
    sc.log(f"끝. {name} 모델 {n}개, {len(rows)}행 → {sc.OUT_CSV}")


if __name__ == "__main__":
    main(sys.argv[1])
