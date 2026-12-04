"""두 값이 한 칸에 들어 있는 항목을 SQL에서 쓸 수 있게 나눔 (DB에만 추가, 원문은 그대로).

  Schecter neck_thickness            '.785" 1st fret- .835" 12th fret'          → neck_depth_1st 19.9, neck_depth_12th 21.2
  Schecter neck_thickness            '@ 1st Fret- .82" (20.8mm)/ @ 12th Fret- …' → mm 값 우선
  Yamaha thickness_at_1st_fret_12th_fret  '0.76 / 0.84" (19.5 / 21.5 mm)'      → neck_depth_1st 19.5, neck_depth_12th 21.5
  Yamaha width_0_fret_12th_fret      '1.5 / 2.22" (38.0 / 56.4 mm)'              → nut_width 38.0, neck_width_12th 56.4
  Jackson neck_thickness_12th_fret   '.850"'                                     → neck_depth_12th 21.6

이미 그 모델에 neck_depth_1st 등이 있으면 덧붙이지 않는다. 3프렛처럼 1·12프렛이 아닌 값은 버린다.
"""
import re

SOURCES = {"neck_thickness", "thickness_at_1st_fret_12th_fret", "neck_thickness_12th_fret", "width_0_fret_12th_fret"}
DEPTH = {1: "neck_depth_1st", 12: "neck_depth_12th"}
WIDTH = {0: "nut_width", 12: "neck_width_12th"}
NUM = r"(\d*\.\d+|\d+)"
INCH = r"(?:\"|”|″|â€\S?|in\b)"


def to_mm(v, unit, mm_in_paren):
    if mm_in_paren:
        return float(mm_in_paren)
    v = float(v)
    if unit and unit.lower() == "mm":
        return v
    return round(v * 25.4, 1) if v < 3 else v          # 1.0 미만·3 미만은 인치, 그 이상은 mm로 봄


def split(field, raw):
    """→ [(새 field, mm)] (못 읽으면 빈 목록)"""
    t = raw.replace("\u00a0", " ")
    target = WIDTH if field == "width_0_fret_12th_fret" else DEPTH
    # 1) 'a / b" (x / y mm)' 또는 'a/b mm' — 항목 이름에 프렛 두 개가 정해져 있는 Yamaha
    if field in ("thickness_at_1st_fret_12th_fret", "width_0_fret_12th_fret"):
        m = re.search(rf"\(\s*{NUM}\s*/\s*{NUM}\s*mm\s*\)", t, re.I) or re.search(rf"{NUM}\s*/\s*{NUM}\s*mm", t, re.I)
        if m:
            a, b = (float(x) for x in m.groups())
            k = sorted(target)
            return [(target[k[0]], a), (target[k[1]], b)]
        m = re.search(rf"{NUM}\s*/\s*{NUM}", t)
        if m:
            k = sorted(target)
            return [(target[k[0]], to_mm(m.group(1), "", None)), (target[k[1]], to_mm(m.group(2), "", None))]
        return []
    if field == "neck_thickness_12th_fret":
        m = re.search(rf"{NUM}\s*({INCH}|mm)?", t, re.I)
        return [("neck_depth_12th", to_mm(m.group(1), m.group(2), None))] if m else []
    # 2) neck_thickness: 프렛 번호와 값이 짝지어진 형태들
    out = {}
    # '.785" 1st fret- …' 처럼 값이 먼저 나오는 형식 ('1st Fret …'은 프렛 이름이 먼저)
    value_first = bool(re.match(r"\s*(\d*\.\d+|\d+)(?!\d|\s*(?:st|nd|rd|th)\b)", t, re.I))
    # 'Nst Fret[- :]* v["/mm] (x mm)?'  (프렛 이름이 먼저)
    for m in [] if value_first else re.finditer(rf"(\d+)\s*(?:st|nd|rd|th)\s*fret[\s:\-–]*{NUM}\s*({INCH}|mm)?\s*(?:\(\s*{NUM}\s*mm\s*\))?", t, re.I):
        fret = int(m.group(1))
        if fret in DEPTH:
            out.setdefault(DEPTH[fret], to_mm(m.group(2), m.group(3), m.group(4)))
    # 'v" Nst fret' / 'v@Nrd' (값이 앞)
    for m in [] if not value_first else re.finditer(rf"{NUM}\s*({INCH}|mm)?\s*(?:@|at)?\s*(\d+)\s*(?:st|nd|rd|th)\b", t, re.I):
        fret = int(m.group(3))
        if fret in DEPTH and DEPTH[fret] not in out:
            out[DEPTH[fret]] = to_mm(m.group(1), m.group(2), None)
    if not out:
        m = re.search(rf"^\s*{NUM}\s*({INCH}|mm)?\s*$", t, re.I)       # 값 하나만 → 1프렛으로 보지 않고 버림
        return []
    return list(out.items())


def derive(rows_by_model):
    """{model_key: {field: value_raw}} → [(model_key, 새 field, value_raw 원문, mm)]"""
    out = []
    for key, specs in rows_by_model.items():
        for f, raw in specs.items():
            if f not in SOURCES:
                continue
            for nf, mm in split(f, raw):
                if nf not in specs and 5 < mm < 80:
                    out.append((key, nf, raw, mm))
    return out
