"""숫자 조건·최대최소·목록 질문 → Qwen이 SQL을 써서 spec_view를 조회 → 조회 결과로 답함 (docs/decisions.md 7번).

벡터 검색은 상위 5개 문서만 Qwen에게 보여주므로 "브랜드 전체에서 가장 넓은 것", "43mm 이상 모두" 같은
질문을 풀 수 없다. 그런 질문만 골라 이 경로로 보낸다. 나머지는 지금처럼 검색 → 답변.

  needs_sql(q)        질문을 보고 SQL 경로로 보낼지 정함 (규칙 기반, 빠르고 결과가 늘 같음)
  extreme_sql(q, db)  '가장 ~한' 질문은 Qwen 대신 규칙으로 SQL을 만듦 (방향 실수 방지)
  answer_sql(q)       SQL 만들기 → 읽기 전용 실행 → 틀리면 한 번 고쳐 쓰기 → 결과 표를 코드로 답변(render)
                      실패하면 None을 돌려주고 호출한 쪽이 검색 경로로 넘어감
"""
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C

MAX_ROWS = 60
LAST_SQL = ""          # 마지막으로 실행한 SQL (평가 기록용)

# ---------- 경로 고르기 ----------
SUPERLATIVE = re.compile(r"가장|제일|최대|최소|최고|최저|젤(?!리)")
THRESHOLD = re.compile(r"\d+(?:\.\d+)?\s*(?:mm|cm|인치|in|\"|”|″|프렛|현)?\s*(?:이상|이하|초과|미만|넘는|넘어|보다\s*(?:큰|작은|넓은|좁은|긴|짧은|두꺼운|얇은|많은|적은))")
LISTING = re.compile(r"모두|전부|목록|리스트|몇\s*개|몇\s*종|어떤\s*모델들|모델들")


# ---------- 최대·최소 질문: SQL을 Qwen에게 맡기지 않고 규칙으로 만든다 ----------
# v2 평가에서 "가장 두꺼운"을 Qwen이 MIN(가장 얇은)으로 짠 일이 있었다. 이 유형은 구조가 늘 같아서
# 브랜드·종류·항목·방향만 규칙으로 뽑아 템플릿에 넣는 게 더 안전하다. 규칙으로 못 뽑으면 예전처럼 Qwen이 쓴다.
FIELD_WORDS = [                                  # 위에서부터 확인 (12프렛을 1프렛보다 먼저)
    ("neck_depth_12th", r"12\s*프렛[^?]*두께"),
    ("neck_depth_1st", r"넥\s*두께|1\s*프렛[^?]*두께|넥[^?]{0,8}?(?:두꺼|두껍|얇)"),   # '넥 젤 두꺼운'처럼 '두께' 없이도
    ("nut_width", r"너트"),
    ("scale_length", r"스케일"),
    ("fingerboard_radius", r"곡률|라디우스|래디어스|R\s*값|반지름"),
]
# 동점 여유: 25.5" = 647.7mm / 648mm 같은 표기 차이(0.3mm)는 같은 값으로 보되, 넥 두께 21.0 vs 21.5mm처럼
# 실제로 다른 값은 가르도록 0.35mm. (v5 평가: 0.5mm로 두면 21.0mm 모델까지 '가장 두꺼운'에 섞임)
TIE_MM = 0.35
FIELD_LABEL = {"neck_depth_12th": "12프렛 넥 두께", "neck_depth_1st": "1프렛 넥 두께", "nut_width": "너트 폭",
               "scale_length": "스케일", "fingerboard_radius": "지판 곡률"}
MAX_WORDS = r"두꺼|두껍|넓|긴|길|크|큰|많|평평|높"
MIN_WORDS = r"얇|좁|짧|작|적|둥근|낮"
TYPE_WORDS = {"일렉": "Electric", "베이스": "Bass", "어쿠스틱": "Acoustic", "통기타": "Acoustic", "클래식": "Classical"}


def direction(q):
    """'가장 두꺼운' → 'max', '제일 짧은' → 'min', 모르겠으면 None"""
    if re.search(r"최대|최고", q):
        return "max"
    if re.search(r"최소|최저", q):
        return "min"
    m = re.search(r"(?:가장|제일|젤)\s*(\S+)", q)
    for text in ([m.group(1)] if m else []) + [q.replace("길이", "")]:   # '가장' 바로 뒤 단어 먼저
        big, small = re.search(MAX_WORDS, text), re.search(MIN_WORDS, text)
        if big and not small:
            return "max"
        if small and not big:
            return "min"
    return None


def fields_in(q):
    found = [f for f, pat in FIELD_WORDS if re.search(pat, q)]
    if "neck_depth_12th" in found and "neck_depth_1st" in found:
        found.remove("neck_depth_1st")           # '12프렛 넥 두께'는 1프렛 패턴에도 걸림
    return found


def brands_in(q, db):
    """질문 속 브랜드 → DB에 적힌 브랜드명 목록 ('뮤직맨' → 'Ernie Ball Music Man')"""
    ql = q.lower()
    keys = {k for k, al in C.BRAND_ALIASES.items() if k.lower() in ql or any(a in ql for a in al)}
    out = []
    for (b,) in db.execute("SELECT DISTINCT brand FROM models"):
        bl = b.lower()
        if any(k.lower() in bl or any(a in bl for a in C.BRAND_ALIASES[k] if a.isascii()) for k in keys):
            out.append(b)
    return out


def extreme_sql(q, db):
    """'○○ 중에서 △△가 가장 □□한 모델' → 템플릿 SQL. 규칙으로 확실히 못 뽑으면 None"""
    if not SUPERLATIVE.search(q) or THRESHOLD.search(q):
        return None
    d, fields = direction(q), fields_in(q)
    if not d or len(fields) != 1:
        return None
    lit = lambda v: "'" + v.replace("'", "''") + "'"
    where = [f"field = {lit(fields[0])}"]
    brands = brands_in(q, db)
    if brands:
        where.append(f"brand IN ({', '.join(lit(b) for b in brands)})")
    types = {t for w, t in TYPE_WORDS.items() if w in q}
    if len(types) == 1:
        where.append(f"guitar_type = {lit(types.pop())}")
    w = " AND ".join(where)
    agg, op, sign, order = ("MAX", ">=", "-", " DESC") if d == "max" else ("MIN", "<=", "+", "")
    return (f"SELECT brand, model, value_raw, value_mm, source_url FROM spec_view WHERE {w} AND value_mm {op} "
            f"(SELECT {agg}(value_mm) FROM spec_view WHERE {w}) {sign} {TIE_MM} ORDER BY value_mm{order}, model LIMIT {MAX_ROWS}")


def wrong_direction(q, sql):
    """Qwen이 쓴 SQL이 질문과 반대 방향(MAX↔MIN)이면 True"""
    d, u = direction(q), sql.upper()
    if not SUPERLATIVE.search(q) or not d:
        return False
    has_max, has_min = "MAX(" in u, "MIN(" in u
    return (d == "max" and has_min and not has_max) or (d == "min" and has_max and not has_min)


# '잭슨 지판 R값 20인치 모델', 'PRS 24.6인치짜리 뭐있음' — 이상·이하 없이 값이 같은 모델을 찾는 질문
EQUALS = re.compile(r"(\d+(?:\.\d+)?)\s*(mm|밀리|인치|in|\"|”|″)(?!\s*(?:이상|이하|초과|미만|넘|보다))")
LIST_CUE = re.compile(r"모델|뭐\s*있|뭐뭐|어떤|짜리|있어|있나|있음|찾아")


def equals_sql(q, db):
    """'○○ 중 △△가 N인치(mm)인 모델' → 값이 같은(오차 0.5% 또는 0.6mm 이내) 모델 템플릿 SQL. 못 뽑으면 None"""
    if THRESHOLD.search(q) or SUPERLATIVE.search(q) or not LIST_CUE.search(q):
        return None
    m, fields = EQUALS.search(q), fields_in(q)
    if not m or len(fields) != 1:
        return None
    num, unit = float(m.group(1)), m.group(2)
    mm = num if unit in ("mm", "밀리") else num * 25.4
    tol = max(0.6, mm * 0.005)
    lit = lambda v: "'" + v.replace("'", "''") + "'"
    where = [f"field = {lit(fields[0])}", f"(ABS(value_mm - {mm:.2f}) <= {tol:.2f} OR ABS(value_mm_max - {mm:.2f}) <= {tol:.2f})"]
    brands = brands_in(q, db)
    if brands:
        where.append(f"brand IN ({', '.join(lit(b) for b in brands)})")
    types = {t for w, t in TYPE_WORDS.items() if w in q}
    if len(types) == 1:
        where.append(f"guitar_type = {lit(types.pop())}")
    return (f"SELECT brand, model, value_raw, value_mm, source_url FROM spec_view WHERE {' AND '.join(where)} "
            f"ORDER BY brand, model LIMIT {MAX_ROWS}")


def needs_sql(q):
    if SUPERLATIVE.search(q) or THRESHOLD.search(q):
        return True
    if EQUALS.search(q) and LIST_CUE.search(q) and fields_in(q):
        return True
    return bool(LISTING.search(q)) and not re.search(r"(와|과)\s.+\s중에", q)   # 'A와 B 중' 비교는 검색 경로


# ---------- SQL 만들기 ----------
def schema_prompt(db):
    brands = ", ".join(f"'{b}'" for (b,) in db.execute("SELECT DISTINCT brand FROM models ORDER BY brand"))
    return f"""너는 기타 스펙 SQLite DB에 SQL을 쓰는 도우미야. 질문에 답하는 SELECT 문 하나만 출력해. 설명·코드블록·세미콜론 없이 SQL만.

테이블 spec_view(brand, series, guitar_type, model, field, value_raw, value_mm, value_mm_max, source_url)
  모델 하나의 스펙 항목 하나가 한 행이다. 같은 모델의 다른 항목은 source_url이 같다.
- brand: {brands}
  (한글 표기: 펜더=Fender, 깁슨=Gibson, 에피폰=Epiphone, 쉑터=Schecter, 잭슨=Jackson, 샤벨=Charvel, 그레치=Gretsch,
   뮤직맨=Ernie Ball Music Man, 테일러=Taylor, 야마하=Yamaha, 써=Suhr, 그로쉬=Don Grosh, 타일러=James Tyler, 채프먼=Chapman)
- guitar_type: 'Electric'(일렉), 'Bass'(베이스), 'Acoustic'(어쿠스틱), 'Classical'(클래식)
- 숫자 항목 (value_mm에 mm 단위 숫자. 인치는 ×25.4 해서 비교):
  scale_length 스케일, nut_width 너트 폭, fingerboard_radius 지판 곡률(반지름 — 클수록 평평),
  neck_depth_1st 1프렛 넥 두께, neck_depth_12th 12프렛 넥 두께
  컴파운드 지판·멀티스케일처럼 범위인 값은 value_mm=작은 값, value_mm_max=큰 값.
- 글자 항목 (value_raw를 LIKE로 찾기, 값은 영어): number_of_frets 프렛 수(예 '22', '24 Jumbo' → CAST(value_raw AS INTEGER)),
  neck_shape 넥 쉐입, fingerboard_material 지판 목재, body_material 바디 목재, neck_material 넥 목재, body_top 탑,
  fret_size 프렛 크기, bridge 브릿지, bridge_pickup/neck_pickup/middle_pickup 픽업, pickup_configuration 픽업 구성(HH, HSS 등),
  tuning_machines 튜너, body_shape 바디 모양, number_of_strings 현 수(없는 브랜드도 있음)

규칙
- SELECT에 brand, model, value_raw, value_mm, source_url 을 꼭 넣고 ORDER BY 를 붙이고 LIMIT {MAX_ROWS} 이하로.
- '가장/제일' 질문은 동점이 모두 나오게, 표기 차이(25.5" = 647.7mm 또는 648mm)도 같은 값으로 보도록 0.35mm 여유를 둔다:
  value_mm >= (SELECT MAX(value_mm) FROM spec_view WHERE 같은 조건) - 0.35   (가장 작은 것은 <= MIN + 0.35)
- 조건이 두 항목 이상이면 source_url로 묶는다: AND source_url IN (SELECT source_url FROM spec_view WHERE field=... AND ...)

예시
질문: 잭슨 일렉 중에서 너트 폭 43mm 이상인 모델 모두
SELECT brand, model, value_raw, value_mm, source_url FROM spec_view WHERE brand='Jackson' AND guitar_type='Electric' AND field='nut_width' AND value_mm >= 43 ORDER BY value_mm DESC, model LIMIT 60
질문: 스케일이 가장 짧은 깁슨 일렉은?
SELECT brand, model, value_raw, value_mm, source_url FROM spec_view WHERE brand='Gibson' AND guitar_type='Electric' AND field='scale_length' AND value_mm <= (SELECT MIN(value_mm) FROM spec_view WHERE brand='Gibson' AND guitar_type='Electric' AND field='scale_length') + 0.35 ORDER BY value_mm, model LIMIT 60
질문: 24프렛이고 스케일 25.5인치인 쉑터 모델
SELECT brand, model, value_raw, value_mm, source_url FROM spec_view WHERE brand='Schecter' AND field='scale_length' AND value_mm BETWEEN 647 AND 649 AND source_url IN (SELECT source_url FROM spec_view WHERE field='number_of_frets' AND CAST(value_raw AS INTEGER)=24) ORDER BY model LIMIT 60"""


def clean_sql(text):
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = re.search(r"```(?:sql)?\s*(.*?)```", t, re.S)
    t = (m.group(1) if m else t).strip().rstrip(";").strip()
    m = re.search(r"\b(SELECT|WITH)\b.*", t, re.S | re.I)          # 앞에 붙은 설명 문장 제거
    return m.group(0).strip() if m else t


def run_sql(sql):
    """읽기 전용 연결 + SELECT 하나만 + 시간 제한"""
    if not re.match(r"(?is)^\s*(select|with)\b", sql) or ";" in sql:
        raise ValueError("SELECT 문 하나만 쓸 수 있어")
    con = sqlite3.connect(f"file:{C.DB_FILE.as_posix()}?mode=ro", uri=True)
    steps = [0]

    def guard():
        steps[0] += 1
        return 1 if steps[0] > 2000 else 0          # 약 2000만 단계 넘으면 중단
    con.set_progress_handler(guard, 10000)
    try:
        cur = con.execute(sql)
        cols = [c[0] for c in cur.description]
        rows = cur.fetchmany(MAX_ROWS)
    finally:
        con.close()
    return cols, rows


def make_sql(q, llm):
    db = sqlite3.connect(f"file:{C.DB_FILE.as_posix()}?mode=ro", uri=True)
    system = schema_prompt(db)
    tpl = extreme_sql(q, db) or equals_sql(q, db)
    db.close()
    if tpl:                                          # 최대·최소, 같은 값 질문은 규칙으로 만든 SQL
        return tpl, run_sql(tpl)
    sql = clean_sql(llm(system, f"질문: {q}", temperature=0))
    if wrong_direction(q, sql):                      # 방향이 반대면 힌트를 주고 다시 쓰게 함
        want = "가장 큰 값(MAX)" if direction(q) == "max" else "가장 작은 값(MIN)"
        sql = clean_sql(llm(system, f"질문: {q}\n\n이전 SQL:\n{sql}\n\n이 질문은 {want}을 찾는 질문인데 "
                                    f"이전 SQL은 반대 방향이다. 고친 SQL만 다시 써.", temperature=0))
    try:
        return sql, run_sql(sql)
    except Exception as e:                           # 한 번만 고쳐 쓰기
        sql2 = clean_sql(llm(system, f"질문: {q}\n\n이전 SQL:\n{sql}\n\n오류: {e}\n\n고친 SQL만 다시 써.",
                             temperature=0))
        return sql2, run_sql(sql2)


# ---------- 답변 ----------
ANSWER_PROMPT = """너는 기타 스펙 도우미야. 아래 [조회 결과]는 질문을 SQL로 바꿔 수집 데이터에서 찾은 결과다.
이 결과만 근거로 한국어로 답해.
- 결론부터: 해당 모델들을 빠짐없이 적어. 같은 이름에 색상만 다른 모델은 한 줄로 묶어도 된다.
- 값은 value_raw 원문 그대로 (영어 스펙 값은 번역하지 마).
- 결과가 0행이면 "조건에 맞는 모델이 수집한 데이터에 없음"이라고 말해. 결과에 없는 모델·숫자를 지어내지 마.
- 결과가 {max_rows}행이면 일부만 보여준 것일 수 있다고 덧붙여.
- 끝에 "출처: 제조사 공식 페이지 (N개 모델)"처럼 짧게 적어."""


NEED_COLS = ("model", "value_raw")


def count_total(sql):
    """LIMIT에 걸려 잘렸을 때 전체 행 수와 브랜드별 개수. 실패하면 (None, [])"""
    inner = re.sub(r"(?is)\s+limit\s+\d+\s*$", "", sql.strip())
    try:
        total = run_sql(f"SELECT COUNT(*) FROM ({inner})")[1][0][0]
        try:
            by = run_sql(f"SELECT brand, COUNT(*) FROM ({inner}) GROUP BY brand ORDER BY 2 DESC")[1]
        except Exception:
            by = []
        return total, by
    except Exception:
        return None, []


def render(q, cols, rows, total=None, by_brand=()):
    """SQL 결과 → 답변을 코드로 만든다 (Qwen을 거치지 않음).
    v3 평가에서 Qwen이 4행을 받고도 "조건에 맞는 모델이 없다"고 답한 일이 있었다. 목록·최대최소 답은
    결과 행을 그대로 나열하는 것이라, 코드가 쓰면 SQL 결과와 답이 항상 일치하고 몇 초 빨라진다.
    필요한 열(model, value_raw)이 없으면 None → Qwen이 답한다."""
    if not all(c in cols for c in NEED_COLS):
        return None
    if not rows:
        return "조건에 맞는 모델이 수집한 데이터에 없음."
    i = {c: cols.index(c) for c in cols}
    groups = {}                                       # 색상만 다른 모델은 한 줄로 (SQL 정렬 순서 유지)
    for r in rows:
        model = str(r[i["model"]])
        brand = str(r[i["brand"]]) if "brand" in i else ""
        key = (brand, model.split(",")[0].strip())
        g = groups.setdefault(key, {"values": [], "n": 0, "url": r[i["source_url"]] if "source_url" in i else ""})
        g["n"] += 1
        v = str(r[i["value_raw"]] or "").strip()
        if v and v not in g["values"]:
            g["values"].append(v)
    m = re.search(r"(?:가장|제일|젤)\s*(\S+?)(?:\s|$)", q)
    fields = fields_in(q)
    if SUPERLATIVE.search(q) and direction(q) and m and len(fields) == 1:
        label = FIELD_LABEL[fields[0]]
        ga = "이" if (ord(label[-1]) - 0xAC00) % 28 else "가"
        adj = re.sub(r"(?:거|것|게|애|놈)$", "", m.group(1)) or m.group(1)        # '얇은거' → '얇은'
        head = f"{label}{ga} 가장 {adj} 모델이에요"
        if total and total > len(rows):
            head += f" (동점 총 {total}개, 앞의 {len(rows)}개만 표시):"
        else:
            head += f" (동점 {len(groups)}개):" if len(groups) > 1 else ":"
    elif total and total > len(rows):
        head = f"조건에 맞는 모델이 총 {total}개(색상·버전 포함)예요. 많아서 앞의 {len(rows)}개만 보여줄게요:"
    else:
        head = f"조건에 맞는 모델은 {len(groups)}개예요" + (" (색상만 다른 모델은 한 줄로 묶음):" if len(groups) < len(rows) else ":")
    lines = [head, ""]
    if total and total > len(rows) and len(by_brand) > 1:
        lines += ["브랜드별: " + ", ".join(f"{b} {n}" for b, n in by_brand), ""]
    for (brand, base), g in groups.items():
        name = base if not brand or base.lower().startswith(brand.split()[-1].lower()) else f"{brand} {base}"
        extra = f" (색상·버전 {g['n']}종)" if g["n"] > 1 else ""
        lines.append(f"- **{name}**{extra} — {' / '.join(g['values'])}")
    lines.append("")
    if len(rows) >= MAX_ROWS:
        lines.append("브랜드나 종류(일렉·베이스·어쿠스틱)를 붙여서 다시 물어보면 좁혀서 보여줄게요.")
    lines.append(f"출처: 제조사 공식 페이지 ({len(rows)}개 모델 표시)")
    return "\n".join(lines)


def answer_sql(q, llm):
    """(답변, sql) 또는 실패하면 None"""
    global LAST_SQL
    LAST_SQL = ""
    try:
        sql, (cols, rows) = make_sql(q, llm)
    except Exception as e:
        print(f"  (SQL 경로 실패 → 검색 경로로: {e})")
        return None
    LAST_SQL = sql
    total, by = count_total(sql) if len(rows) >= MAX_ROWS else (None, [])
    ans = render(q, cols, rows, total, by)
    if ans is not None:
        return ans, sql
    table = "\n".join([" | ".join(cols)] + [" | ".join("" if v is None else str(v) for v in r) for r in rows])
    user = f"[질문]\n{q}\n\n[조회 결과] {len(rows)}행\n{table if rows else '(0행)'}"
    ans = llm(ANSWER_PROMPT.format(max_rows=MAX_ROWS), user, temperature=0.1)
    return ans, sql
