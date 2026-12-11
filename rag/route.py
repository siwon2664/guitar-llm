"""답하기 전에 질문 종류를 나눈다 (3-B 평가에서 '답하는 태도'가 틀린 문제들 때문에 추가).

  spec     스펙 질문 → 지금처럼 SQL 또는 검색으로 답함
  clarify  후보가 너무 많아 하나로 정할 수 없음 ("PRS 넥 두께?", "스트랫 너트폭") → 후보 범위를 보여주고 되물음
  out      수집한 스펙으로 답할 수 없음 (연주감·음색·관리·수리·가격) → 범위 밖 안내
  mixed    스펙 + 범위 밖이 섞임 ("넥 두께 차이 있나요? 소리도 다른지") → 스펙만 답하고 나머지는 선 긋기

되묻기와 범위 밖 안내는 Qwen 없이 코드가 답을 쓴다. 판단 근거가 데이터(후보 수·값 분포)라서 결과가 늘 같다.
"""
import re
import sqlite3
from collections import Counter, defaultdict
from functools import lru_cache

import config as C

# ---------- 범위 밖 ----------
OUT_WORDS = [
    ("연주감", r"손\s*(?:이\s*)?(?:덜|안|더)?\s*(?:아프|아픈|아파)|편한|편해|편하|불편|연주감|그립감|손맛|잡기\s*편"),
    ("음색·사운드", r"소리|음색|사운드|톤이|톤\s*차이|울림"),
    ("관리", r"관리|청소|오일|레몬\s*오일|닦"),
    ("수리·개조", r"수리|교체|바꾸면|바꿔도|개조|가공|조정\s*가능|리프렛|셋업|세팅"),
    ("가격·시세", r"가격|시세|얼마\s*(?:에|정도에)\s*(?:사|팔|샀)|비용|중고|매물|만\s*원"),
]
# 스펙을 묻는 말 (섞인 질문 판단용)
SPEC_ASK = r"두께|폭|너비|스케일|곡률|R\s*값|쉐입|모양|재질|목재|원목|프렛|픽업|브릿지|헤드머신|튜너|Tuning|무게|넥\s*차이"

# ---------- 추천 ----------
RECOMMEND = re.compile(r"추천|ㅊㅊ|뭐\s*사|살까|골라|어떤\s*게\s*(?:좋|나)")

# ---------- 항목 ----------
FIELDS = [                                         # 위에서부터 확인
    ("neck_depth_12th", r"12\s*프렛[^?]*두께", "12프렛 넥 두께"),
    ("neck_depth_1st", r"넥\s*두께|1\s*프렛[^?]*두께|넥[^?]{0,8}?(?:두꺼|두껍|얇)", "1프렛 넥 두께"),
    ("neck_shape", r"넥\s*(?:쉐입|모양|셰입)|쉐입", "넥 쉐입"),
    ("nut_width", r"너트\s*(?:폭|너비|넓|좁)|너트폭", "너트 폭"),
    ("scale_length", r"스케일", "스케일"),
    ("fingerboard_radius", r"곡률|R\s*값|라디우스|래디어스", "지판 곡률"),
    ("fret_size", r"프렛\s*(?:사이즈|크기)", "프렛 사이즈"),
    ("number_of_frets", r"프렛\s*(?:수|개수|몇\s*개)", "프렛 수"),
    ("body_material", r"바디[^?]{0,6}?(?:재질|목재|원목|나무)", "바디 재질"),
    ("neck_material", r"넥[^?]{0,4}?(?:재질|목재|나무)", "넥 재질"),
    ("fingerboard_material", r"지판[^?]{0,4}?(?:재질|목재|나무)", "지판 재질"),
    ("bridge", r"브릿지(?!\s*픽업)", "브릿지"),
    ("tuning_machines", r"헤드\s*머신|튜너|Tuning Machines", "헤드머신"),
]

# 모델을 가리키지 않는 영문 토큰 (단위, 픽업 구성 약어 등)
NOT_MODEL = {"mm", "in", "inch", "r", "hh", "hss", "sss", "hsh", "ss", "vs", "usa", "tuning", "machines",
             "humbucker", "single-coil", "relic", "aged", "floyd", "rose", "locking"}

MAX_CANDIDATES = 6            # 이보다 많고 값이 서로 다르면 되묻기
TIE_MM = 0.35


def out_topics(q):
    return [name for name, pat in OUT_WORDS if re.search(pat, q)]


def field_of(q):
    for f, pat, label in FIELDS:
        if re.search(pat, q):
            return f, label
    return None, None


# ---------- 데이터 ----------
@lru_cache(maxsize=1)
def models():
    con = sqlite3.connect(f"file:{C.DB_FILE.as_posix()}?mode=ro", uri=True)
    rows = con.execute("SELECT id, brand, model FROM models").fetchall()
    con.close()
    return rows


def _norm(s):
    return " " + re.sub(r"[^0-9a-z]+", " ", s.lower()).strip() + " "


def _brands(q, db):
    import sql_route
    return sql_route.brands_in(q, db)


def model_tokens(qx, brands):
    """질문에서 모델을 가리키는 영문·숫자 토큰 (브랜드 이름, 단위, 픽업 구성 약어는 뺌)"""
    brand_words = {w for b in brands for w in _norm(b).split()}
    for al in C.BRAND_ALIASES.values():
        brand_words |= {a.lower() for a in al if a.isascii()}
    qx = re.sub(r"\d+(?:\.\d+)?\s*(?:mm|밀리|인치|in\b|\"|”|″|프렛|번\s*프렛|현)", " ", qx)   # 값·프렛 번호는 모델 이름이 아님
    toks = re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-\.]*", qx)
    out = []
    for t in toks:
        tl = t.lower().strip(".")
        if tl in NOT_MODEL or tl in brand_words:
            continue
        out.append(t.strip("."))                     # 원래 대소문자 유지 (안내 문구에 씀). 비교는 소문자로
    return out


def candidates(qx, brands):
    """토큰이 모델명에 모두 (단어 단위로) 들어 있는 모델들. 브랜드가 있으면 그 안에서만"""
    toks = model_tokens(qx, brands)
    out = []
    for mid, b, m in models():
        if brands and b not in brands:
            continue
        name = _norm(m)
        if all(f" {_norm(t).strip()} " in name for t in toks):
            out.append((mid, b, m))
    return toks, out


def value_groups(ids, field):
    """후보들의 해당 항목 값 → [(대표 값, 개수, 예시 모델들)] 개수 많은 순"""
    if not ids:
        return []
    con = sqlite3.connect(f"file:{C.DB_FILE.as_posix()}?mode=ro", uri=True)
    q = f"""SELECT m.model, s.value_raw, s.value_mm FROM specs s JOIN models m ON m.id = s.model_id
            WHERE s.field = ? AND s.model_id IN ({','.join('?' * len(ids))})"""
    rows = con.execute(q, [field, *ids]).fetchall()
    con.close()
    groups = []                                  # [[key_mm or text, raw, [models]]]
    for model, raw, mm in rows:
        key = round(mm, 1) if mm is not None else re.sub(r"\s+", " ", (raw or "").strip().lower())
        for g in groups:
            same = (abs(g[0] - key) <= TIE_MM) if isinstance(key, float) and isinstance(g[0], float) else g[0] == key
            if same:
                g[2].append(model)
                break
        else:
            groups.append([key, raw, [model]])
    groups.sort(key=lambda g: -len(g[2]))
    return [(raw, len(ms), ms) for _, raw, ms in groups]


def exact_name(toks, cands):
    """질문 토큰이 어떤 모델의 이름(색상·브랜드 뗀 것)과 정확히 같으면 True — 'Custom 24', 'Casino', 'Classic S'"""
    want = " ".join(_norm(t).strip() for t in toks).strip()
    if not want:
        return False
    for _, b, m in cands:
        n = _norm(base(m)).strip()
        for bw in [_norm(b).strip()] + [w for w in _norm(b).split()]:
            if n.startswith(bw + " "):
                n = n[len(bw) + 1:]
        if n == want:
            return True
    return False


def base(m):
    return m.split(",")[0].strip()


# ---------- 분류 ----------
def classify(q, qx, protected=()):
    """(종류, 정보 dict). qx는 용어 사전으로 바꾼 질문, protected는 검색 확장이 없는 용어(슈퍼스트랫 등)"""
    import ask
    import sql_route
    topics = out_topics(q)
    con = sqlite3.connect(f"file:{C.DB_FILE.as_posix()}?mode=ro", uri=True)
    brands = _brands(q, con)
    con.close()
    toks = model_tokens(qx, brands)
    asks_spec = bool(re.search(SPEC_ASK, qx))
    has_model = bool(toks) or bool(brands)

    if topics:
        if has_model and asks_spec and toks:
            return "mixed", {"topics": topics}
        return "out", {"topics": topics, "q": q}

    year = asked_year(q)
    if year:
        qy = re.sub(rf"(?:{year[:2]})?{year[2:]}\s*(?:년식|년형|년도|년|식)?", " ", qx)
        _, cands = candidates(qy, brands)
        if not any(year in m for _, _, m in cands):          # 해당 모델명에 그 연도가 있으면('S2 Custom 24 - 2022') 스펙 질문
            return "nodata", {"reason": "year", "year": year, "cands": cands}

    if ask.split_compare(qx) or sql_route.needs_sql(qx):
        if protected:                                        # '슈퍼스트랫 중에 넥 제일 얇은 거'
            return "clarify", {"reason": "category", "term": protected[0]}
        return "spec", {}

    if RECOMMEND.search(q):
        return "clarify", {"reason": "recommend"}

    field, label = field_of(qx)
    if not field or (not toks and not brands):
        return "spec", {}
    toks, cands = candidates(qx, brands)
    if len(cands) <= MAX_CANDIDATES or exact_name(toks, cands):
        return "spec", {}
    groups = value_groups([c[0] for c in cands], field)
    if len(groups) <= 1:                                     # 후보는 많아도 값이 다 같으면 그냥 답함 (색상 차이 등)
        return "spec", {}
    return "clarify", {"reason": "many", "brands": brands, "toks": toks, "cands": cands,
                       "field": field, "label": label, "groups": groups}


def asked_year(q):
    """'2015년식', '19년형', '2019년 이후' → '2015'/'2019'. 연식을 묻지 않으면 None"""
    m = re.search(r"(?<!\d)((?:19|20)\d{2}|\d{2})\s*(?:년식|년형|년도|년\s*(?:이후|이전|부터|까지|생산|제조)|식)", q)
    if not m:
        return None
    y = m.group(1)
    return y if len(y) == 4 else ("20" + y if int(y) <= 30 else "19" + y)


# ---------- 답 쓰기 (코드) ----------
def josa(word, a, b):
    c = word[-1]
    return a if "가" <= c <= "힣" and (ord(c) - 0xAC00) % 28 else b


def answer_out(info):
    t = " / ".join(info["topics"])
    lines = [f"이 질문은 {t}에 관한 거라, 제가 가진 제조사 공식 스펙만으로는 답할 수 없어요.",
             "사람마다 느낌이 다르거나(연주감·음색) 스펙에 없는 정보(관리법·수리·가격)라서, 추측해서 답하지 않을게요."]
    q = info.get("q", "")
    offers = []
    if re.search(r"넥", q):
        offers.append("모델별 넥 쉐입이나 1프렛·12프렛 넥 두께 비교")
    if re.search(r"픽업|험버커|싱글", q):
        offers.append("모델별 픽업 구성(SSS, HSS, HH 등)과 픽업 이름")
    if re.search(r"지판|로즈|메이플|에보니", q):
        offers.append("모델별 지판 재질과 지판 곡률")
    if re.search(r"프렛", q):
        offers.append("모델별 프렛 사이즈와 프렛 수")
    if offers:
        lines.append("")
        lines.append("대신 이런 건 찾아드릴 수 있어요: " + ", ".join(offers) + ".")
    return "\n".join(lines)


def answer_clarify(info):
    r = info["reason"]
    if r == "recommend":
        return ("추천은 취향과 상황에 따라 달라서 조건을 조금 더 알려주세요.\n"
                "- 브랜드나 모델 계열 (예: 펜더 스트랫, 잭슨 딩키)\n- 원하는 스펙 (예: 1프렛 넥 두께 20mm 이하, 너트 폭 42mm)\n"
                "- 종류 (일렉·베이스·어쿠스틱)\n\n"
                "예를 들어 \"잭슨 일렉 중에 넥 제일 얇은 거\"처럼 물어보면 수집한 스펙으로 바로 찾아드릴게요.")
    if r == "category":
        return (f"'{info['term']}'는 제가 가진 데이터에 따로 분류된 항목이 아니라서 하나로 정할 수 없어요.\n"
                "브랜드나 모델 계열을 붙여서 물어봐 주세요. 예: \"잭슨 일렉 중에 넥 제일 얇은 거\", \"샤벨 프로모드 넥 두께\"")
    scope = " ".join(info["brands"] + [t for t in info["toks"]]) or "해당"
    n = len(info["cands"])
    label = info["label"]
    lines = [f"'{scope}'에 해당하는 모델이 {n}종이라 하나로 정하기 어려워요. "
             f"{label}{josa(label, '은', '는')} 모델마다 달라요:", ""]
    total = sum(c for _, c, _ in info["groups"])
    for raw, cnt, ms in info["groups"][:4]:
        ex = ", ".join(sorted({base(m) for m in ms})[:2])
        lines.append(f"- **{raw}** — {cnt}종 (예: {ex})")
    rest = len(info["groups"]) - 4
    if rest > 0:
        lines.append(f"- 그 외 {rest}가지 값")
    note = f"값이 적힌 {total}종 기준, " if total < n else ""
    lines += ["", f"({note}색상·버전 포함) 어떤 모델인지 알려주면 정확히 찾아볼게요."]
    return "\n".join(lines)


MIXED_NOTE = ("질문에 {topics}에 관한 부분이 있는데 이건 수집한 스펙으로 답할 수 없는 범위다. "
              "스펙 부분만 답하고, 그 부분은 '수집한 스펙으로는 알 수 없음' 한 줄로만 말해. "
              "'~라서 다를 수 있다' 같은 추측도 하지 마.")

# ---------- 숫자 항목 비교 (코드가 결론) ----------
# v8 평가에서 Qwen이 두 값을 정확히 받고도 "같습니다"라고 했다가 표에는 다른 값을 적거나, 첫 문장과 결론을 반대로 씀.
# 숫자 비교 결론은 계산할 수 있으니 코드가 쓴다. 항목을 못 정하거나 값이 하나라도 없으면 None → Qwen이 답함.
COMPARE_FIELDS = {"neck_depth_12th", "neck_depth_1st", "nut_width", "scale_length", "fingerboard_radius", "number_of_frets"}
BIGGER = {"neck_depth_12th": ("두꺼워요", "얇아요"), "neck_depth_1st": ("두꺼워요", "얇아요"),
          "nut_width": ("넓어요", "좁아요"), "scale_length": ("길어요", "짧아요"),
          "fingerboard_radius": ("평평해요 (곡률 반지름이 커요)", "둥글어요 (곡률 반지름이 작아요)"),
          "number_of_frets": ("많아요", "적어요")}


def spec_value(model_id, field):
    con = sqlite3.connect(f"file:{C.DB_FILE.as_posix()}?mode=ro", uri=True)
    row = con.execute("SELECT value_raw, value_mm FROM specs WHERE model_id = ? AND field = ? LIMIT 1",
                      (model_id, field)).fetchone()
    con.close()
    return row


def answer_compare(qx, tops, out_topics_=None):
    field, label = field_of(qx)
    if field not in COMPARE_FIELDS or tops[0]["id"] == tops[1]["id"]:
        return None
    vals = [spec_value(d["id"], field) for d in tops]
    if any(v is None or v[1] is None for v in vals):
        return None
    (ra, a), (rb, b) = vals
    na, nb = (f"{d['brand']} {d['model']}" if not d["model"].lower().startswith(d["brand"].split()[-1].lower())
              else d["model"] for d in tops)
    big, small = BIGGER[field]
    ga = josa(label, "이", "가")
    if abs(a - b) <= TIE_MM:
        head = f"두 모델의 {label}{ga} 같아요" + (f" (차이 {abs(a - b):.2f}mm)." if a != b else ".")
    else:
        win, lose = (na, nb) if a > b else (nb, na)
        head = f"**{win}**의 {label}{ga} {abs(a - b):.1f}mm 더 {big} ({lose}보다)."
    lines = [head, "", f"| 모델 | {label} |", "|---|---|", f"| {na} | {ra} |", f"| {nb} | {rb} |"]
    if out_topics_:
        lines += ["", f"{'·'.join(out_topics_)} 차이는 수집한 제조사 스펙으로는 알 수 없어요."]
    lines += ["", "출처:", f"- {tops[0]['source_url']}", f"- {tops[1]['source_url']}"]
    return "\n".join(lines)


def answer_nodata(info):
    """연식별 스펙 질문 → 데이터 한계 안내. v9: Qwen이 '제공할 수 없다'고 한 뒤 현행 SG 5종(베이스 포함) 표를 붙임"""
    lines = [f"{info['year']}년식 같은 연식별 스펙은 수집한 데이터에 없어요.",
             "제조사 사이트에 지금 올라와 있는 모델 스펙만 모았고, 연식에 따라 스펙이 바뀌기도 해서 현행 모델 값으로 대신 답하지 않을게요."]
    names = []
    for _, b, m in info.get("cands", []):
        n = base(m)
        if n not in names:
            names.append(n)
    if names and len(names) <= 20:
        lines += ["", "참고로 지금 데이터에 있는 비슷한 현행 모델: " + ", ".join(names[:4]) + (f" 외 {len(names) - 4}종" if len(names) > 4 else ""),
                  "현행 모델 스펙이 필요하면 모델명을 알려주세요."]
    return "\n".join(lines)

