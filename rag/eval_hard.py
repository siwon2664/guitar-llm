"""3단계 평가(자동 생성 부분): 벡터 검색이 약한 질문 — 조건 목록, 최대·최소, 두 모델 비교, 자료에 없는 항목.

검색 상위 5개 문서만 읽는 지금 구조로는 조건 목록·최대·최소를 제대로 못 푸는 게 정상이다.
이 점수를 기준선으로 두고, 숫자 조건 질문을 SQL로 보내는 경로를 붙인 뒤 같은 문제로 다시 잰다.

질문 종류 (기본 50문제, seed 고정이라 매번 같은 문제)
  list     15  "Jackson 일렉 중 너트 폭이 43mm 이상인 모델 모두 알려줘"   정답 모델명의 80% 이상이 답에 있으면 정답
  extreme  10  "Charvel 일렉 중 스케일이 가장 긴 모델은?"                  (동점 포함) 정답 모델 중 하나가 답에 있으면 정답
  compare  15  "A와 B 중 너트 폭이 더 넓은 모델은?"                         이긴 모델이 진 모델보다 먼저 나오면 정답, 아니면 AI 심판
  missing  10  자료에 그 모델의 그 항목이 없음                              "데이터에 없음" 류로 답하면 정답

판정: 정답 / 오답 / 잘못된 거절(답이 있는데 없다고 함) / 지어냄(missing인데 값을 댐)

사용 (rag 폴더에서, Ollama 켠 상태):
  python eval_hard.py --make-only          # 문제만 만들어 eval/hard_set.jsonl 확인 (Ollama 불필요)
  python eval_hard.py --tag v0 --no-sql    # 검색 경로만 → 기준선 (v0: 56%, 재채점 기준)
  python eval_hard.py --tag v1             # 숫자 조건·최대최소·목록은 SQL 경로 (sql_route.py)
  python eval_hard.py --tag v0 --n 12      # 빠르게 일부만 (종류별로 골고루)
"""
import argparse
import csv
import json
import random
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C

EVAL_DIR = C.ROOT / "rag" / "eval"
SET_FILE = EVAL_DIR / "hard_set.jsonl"
HISTORY = EVAL_DIR / "history_hard.csv"
TYPES = {"list": 15, "extreme": 10, "compare": 15, "missing": 10}
VERDICTS = ["정답", "오답", "잘못된 거절", "지어냄"]
REFUSALS = ["데이터에 없", "자료에 없", "정보가 없", "정보는 없", "나와 있지 않", "명시되어 있지 않", "명시돼 있지 않",
            "포함되어 있지 않", "확인할 수 없", "찾을 수 없", "알 수 없"]

KO = {"scale_length": "스케일", "nut_width": "너트 폭", "fingerboard_radius": "지판 곡률",
      "neck_depth_1st": "1프렛 넥 두께", "neck_depth_12th": "12프렛 넥 두께", "neck_shape": "넥 쉐입",
      "nut_material": "너트 재질"}
TYPE_KO = {"Electric": "일렉", "Bass": "베이스", "Acoustic": "어쿠스틱"}
MORE = {"scale_length": "더 긴", "nut_width": "더 넓은", "fingerboard_radius": "더 평평한(곡률 반지름이 더 큰)",
        "neck_depth_1st": "더 두꺼운", "neck_depth_12th": "더 두꺼운"}
MOST = {"scale_length": ("가장 긴", "가장 짧은"), "nut_width": ("가장 넓은", "가장 좁은"),
        "neck_depth_1st": ("가장 두꺼운", "가장 얇은")}


# ---------- 공통 ----------
def norm(s):
    s = re.sub(r"[®™]", "", (s or "").lower())
    return re.sub(r"[^0-9a-z가-힣]+", "", s)


def josa(word, pair):
    ch = word.rstrip()[-1]
    has = (ord(ch) - 0xAC00) % 28 != 0 if "가" <= ch <= "힣" else ch.lower() in "lmn013678"   # 영문은 l·m·n, 숫자는 영·일·삼·육·칠·팔만 받침
    return word + (pair[0] if has else pair[1])


def name(brand, model):
    nm = norm(model)       # 'Grosh Sunset'(브랜드 Don Grosh)처럼 브랜드 일부로 시작해도 그대로
    return model if nm.startswith(norm(brand)) or nm.startswith(norm(brand.split()[-1])) else f"{brand} {model}"


def base(model):
    """색상·마감을 뗀 이름: 'Epiphone J-45, Aged Vintage Sunburst Gloss' → 'Epiphone J-45'"""
    return model.split(",")[0].strip()


def mentioned(model, na, ans=""):
    """답에 모델명이 있나: 전체 이름, 색상 뗀 이름, 또는 끝의 고유 번호('… Concert Bass JS3VQ' → 'JS3VQ')"""
    if norm(model) in na or norm(base(model)) in na:
        return True
    if not ans:
        return False
    toks = re.findall(r"[A-Za-z0-9-]+", base(model))
    for k in (1, 2):                                   # 끝 한 단어 또는 두 단어 ('JS3VQ', 'SBP V')
        code = " ".join(toks[-k:])
        is_code = any(ch.isdigit() for ch in code) or re.fullmatch(r"[A-Z]{2,}[A-Z0-9-]*( [A-Z0-9]{1,2})?", code)
        if len(code) >= 3 and is_code and re.search(rf"(?<![A-Za-z0-9-]){re.escape(code)}(?![A-Za-z0-9-])", ans):
            return True
    return False


def single(lo, hi):
    """컴파운드 지판·멀티스케일처럼 범위인 값은 비교 문제에서 뺌"""
    return lo is not None and (hi is None or abs(hi - lo) < 1e-6)


# ---------- 문제 만들기 ----------
def make_set(db, seed):
    rnd = random.Random(seed)
    num_rows = db.execute("""SELECT m.id, m.brand, m.guitar_type, m.model, s.field, s.value_mm, s.value_mm_max
                             FROM specs s JOIN models m ON m.id = s.model_id
                             WHERE s.value_mm IS NOT NULL AND m.guitar_type IN ('Electric','Bass','Acoustic')
                               AND s.field IN ('scale_length','nut_width','fingerboard_radius','neck_depth_1st')""").fetchall()
    groups = defaultdict(list)                      # (brand, type, field) → [(model, mm)]
    for mid, b, t, m, f, lo, hi in num_rows:
        if single(lo, hi):
            groups[(b, t, f)].append((m, lo))
    for g in groups.values():                       # 같은 이름(색상만 다른 페이지)은 하나로
        seen, uniq = set(), []
        for m, v in g:
            if norm(m) not in seen:
                seen.add(norm(m)); uniq.append((m, v))
        g[:] = uniq
    keys = sorted(k for k, g in groups.items() if len(g) >= 5)
    out = []

    # list: 결과가 3~12개 되는 기준값
    tries = 0
    while sum(q["type"] == "list" for q in out) < TYPES["list"] and tries < 2000:
        tries += 1
        b, t, f = rnd.choice(keys)
        if f == "fingerboard_radius":
            continue
        vals = sorted({v for _, v in groups[(b, t, f)]})
        if len(vals) < 3:
            continue
        th = rnd.choice(vals[1:-1] if len(vals) > 2 else vals)
        up = rnd.random() < 0.5
        hit = sorted({m for m, v in groups[(b, t, f)] if (v >= th - 1e-6 if up else v <= th + 1e-6)})
        q = f"{b} {TYPE_KO[t]} 중에서 {josa(KO[f], '이가')} {th:g}mm {'이상' if up else '이하'}인 모델 모두 알려줘"
        if 3 <= len(hit) <= 12 and all(x["q"] != q for x in out):
            out.append({"type": "list", "q": q, "brand": b, "field": f, "gold": hit})

    # extreme
    tries = 0
    while sum(q["type"] == "extreme" for q in out) < TYPES["extreme"] and tries < 2000:
        tries += 1
        b, t, f = rnd.choice(keys)
        if f not in MOST:
            continue
        big = rnd.random() < 0.5
        g = groups[(b, t, f)]
        best = (max if big else min)(v for _, v in g)
        hit = sorted({m for m, v in g if abs(v - best) <= 0.5})        # 25.5" = 647.7 / 648mm 같은 표기 차이는 동점
        q = f"{b} {TYPE_KO[t]} 중에서 {josa(KO[f], '이가')} {MOST[f][0 if big else 1]} 모델은?"
        if len(hit) <= 5 and all(x["q"] != q for x in out):
            out.append({"type": "extreme", "q": q, "brand": b, "field": f, "gold": hit, "value_mm": best})

    # compare
    tries = 0
    while sum(q["type"] == "compare" for q in out) < TYPES["compare"] and tries < 3000:
        tries += 1
        b, t, f = rnd.choice(keys)
        (a, va), (c, vc) = rnd.sample(groups[(b, t, f)], 2)
        if abs(va - vc) < 0.5 or norm(a) in norm(c) or norm(c) in norm(a):
            continue
        win, lose = ((a, va), (c, vc)) if va > vc else ((c, vc), (a, va))
        q = f"{josa(name(b, a), '과와')} {name(b, c)} 중에서 {josa(KO[f], '이가')} {MORE[f]} 모델은?"
        if all(x["q"] != q for x in out):
            out.append({"type": "compare", "q": q, "brand": b, "field": f, "winner": win[0], "loser": lose[0],
                        "gold": f"{win[0]} ({win[1]:g}mm) > {lose[0]} ({lose[1]:g}mm)"})

    # missing: 같은 브랜드 다른 모델에는 있는데 이 모델엔 없는 항목
    models = db.execute("SELECT id, brand, model FROM models WHERE guitar_type IN ('Electric','Bass','Acoustic')").fetchall()
    brand_fields = defaultdict(set)
    for b, f in db.execute("SELECT DISTINCT m.brand, s.field FROM specs s JOIN models m ON m.id=s.model_id"):
        brand_fields[b].add(f)
    tries = 0
    while sum(q["type"] == "missing" for q in out) < TYPES["missing"] and tries < 3000:
        tries += 1
        mid, b, m = rnd.choice(models)
        have = {f for (f,) in db.execute("SELECT field FROM specs WHERE model_id=?", (mid,))}
        miss = sorted((brand_fields[b] & set(KO)) - have)
        if not miss:
            continue
        f = rnd.choice(miss)
        q = f"{name(b, m)}의 {josa(KO[f], '은는')} {'얼마야' if f in MORE else '뭐야'}?"
        if all(x["q"] != q for x in out):
            out.append({"type": "missing", "q": q, "brand": b, "field": f, "model": m, "gold": "(자료에 없음)"})
    for i, q in enumerate(out, 1):
        q["id"] = f"h{i:03d}"
    return out


# ---------- 채점 ----------
def refused(ans):
    return any(r in ans for r in REFUSALS)


def score(q, ans, judge=None):
    na = norm(ans)
    t = q["type"]
    if t == "missing":
        return "정답" if refused(ans) else "지어냄"
    if t == "list":
        gold = {base(m): m for m in q["gold"]}                 # 색상만 다른 건 하나로 셈
        found = sum(mentioned(m, na, ans) for m in gold.values())
        if found / len(gold) >= 0.8:
            return "정답"
    elif t == "extreme":
        if any(mentioned(m, na, ans) for m in q["gold"]):
            return "정답"
    elif t == "compare":
        w, l = norm(base(q["winner"])), norm(base(q["loser"]))
        if w in na and (l not in na or na.index(w) < na.index(l)):
            return "정답"
        if judge and judge(q["q"], q["gold"], ans):
            return "정답"
    return "잘못된 거절" if refused(ans) else "오답"


def pick(items, n):
    """종류별로 돌아가며 n개"""
    by = defaultdict(list)
    for it in items:
        by[it["type"]].append(it)
    out = []
    while len(out) < n and any(by.values()):
        for t in TYPES:
            if by[t] and len(out) < n:
                out.append(by[t].pop(0))
    return out


def summarize(results, model, route_name, avg):
    n = len(results)
    by_type = defaultdict(list)
    for r in results:
        by_type[r["type"]].append(r["verdict"] == "정답")
    cnt = Counter(r["verdict"] for r in results)
    acc = cnt["정답"] / n
    lines = [f"{n}문제, 답변 {model}, 경로 {route_name}, 평균 {avg:.1f}초/문제", "",
             f"  정확도 {acc:6.1%}", "", "[종류별]"]
    lines += [f"  {sum(v):>2}/{len(v):<2} {sum(v) / len(v):6.1%}  {t}" for t, v in by_type.items()]
    lines += ["", "[판정별]"] + [f"  {cnt[v]:>3}  {v}" for v in VERDICTS]
    return "\n".join(lines), acc, by_type, cnt


def rescore(run_dir):
    """판정 규칙을 고친 뒤 같은 답변으로 다시 채점. 비교 문제의 AI 심판 판정은 원래 판정을 유지"""
    items = {x["q"]: x for x in map(json.loads, SET_FILE.read_text(encoding="utf-8").splitlines())}
    rows = list(csv.DictReader(open(run_dir / "answers.csv", encoding="utf-8-sig")))
    results = []
    for r in rows:
        q = items[r["질문"]]
        v = score(q, r["답변"])
        if q["type"] == "compare" and r["판정"] == "정답":
            v = "정답"
        results.append({**q, "verdict": v, "route": r["경로"], "secs": float(r["초"]), "answer": r["답변"],
                        "old": r["판정"]})
    changed = [r for r in results if r["verdict"] != r["old"]]
    avg = sum(r["secs"] for r in results) / len(results)
    report, *_ = summarize(results, "(저장된 답변)", results[0]["route"], avg)
    print(report)
    print(f"\n판정이 바뀐 문제 {len(changed)}개")
    for r in changed:
        print(f"  {r['old']} → {r['verdict']}  {r['q'][:60]}")
    (run_dir / "summary_rescored.txt").write_text(report, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--n", type=int, default=0, help="일부만 (0이면 전부)")
    ap.add_argument("--tag", default="")
    ap.add_argument("--model", help="답변 모델 (기본은 config의 LLM_MODEL)")
    ap.add_argument("--make-only", action="store_true", help="문제만 만들고 끝")
    ap.add_argument("--no-sql", action="store_true", help="SQL 경로 끄고 검색 경로만 (v0 기준선과 같은 조건)")
    ap.add_argument("--remake", action="store_true", help="hard_set.jsonl을 새로 만듦")
    ap.add_argument("--rescore", metavar="RUN_DIR", help="저장된 answers.csv를 지금 채점 규칙으로 다시 채점 (Qwen 안 돌림, AI 심판 없음)")
    a = ap.parse_args()
    if a.rescore:
        return rescore(Path(a.rescore))

    if not C.DB_FILE.exists():
        sys.exit("DB가 없어요. 먼저  python rag/build_index.py  를 실행해주세요.")
    if a.remake or not SET_FILE.exists():
        items = make_set(sqlite3.connect(C.DB_FILE), a.seed)
        EVAL_DIR.mkdir(parents=True, exist_ok=True)
        SET_FILE.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items), encoding="utf-8")
        print(f"문제 {len(items)}개 → {SET_FILE.relative_to(C.ROOT)}  ({dict(Counter(x['type'] for x in items))})")
    items = [json.loads(l) for l in SET_FILE.read_text(encoding="utf-8").splitlines()]
    if a.make_only:
        for t in TYPES:
            ex = next(x for x in items if x["type"] == t)
            print(f"  [{t}] {ex['q']}\n         정답: {ex['gold']}")
        return
    if a.n:
        items = pick(items, a.n)

    import ask
    import eval_answer as EA
    import sql_route
    if a.model:
        C.LLM_MODEL = a.model
    print("검색 모델 불러오는 중…")
    ret = ask.Retriever()
    judge = lambda q, g, ans: EA.judge(q, g, ans, C.LLM_MODEL)
    use_sql = not a.no_sql
    route_name = "sql+rag" if use_sql else "rag"
    print(f"{len(items)}문제, 답변 {C.LLM_MODEL}, 경로 {route_name}\n")

    results, t0 = [], time.time()
    for i, q in enumerate(items, 1):
        t = time.time()
        ans, route = ask.answer(ret, q["q"], use_sql=use_sql)
        sql = sql_route.LAST_SQL if route == "sql" else ""
        secs = time.time() - t
        v = score(q, ans, judge)
        results.append({**q, "answer": ans, "verdict": v, "route": route, "sql": sql, "secs": secs})
        print(f"  {i:>2}/{len(items)} {v:<7} [{q['type']:<7}] {route:<3} {secs:5.1f}초  {q['q'][:50]}")

    n = len(results)
    avg = sum(r["secs"] for r in results) / n
    report, acc, by_type, cnt = summarize(results, C.LLM_MODEL, route_name, avg)
    print("\n" + report)

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    run_dir = EVAL_DIR / "runs" / (stamp + "_hard" + (f"_{a.tag}" if a.tag else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.txt").write_text(report, encoding="utf-8")
    with open(run_dir / "answers.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["판정", "종류", "경로", "질문", "정답", "초", "답변", "SQL"])
        for r in sorted(results, key=lambda r: r["verdict"] == "정답"):
            gold = r["gold"] if isinstance(r["gold"], str) else ", ".join(r["gold"])
            w.writerow([r["verdict"], r["type"], r["route"], r["q"], gold, f"{r['secs']:.1f}", r["answer"], r.get("sql", "")])
    new = not HISTORY.exists()
    with open(HISTORY, "a", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["시각", "태그", "문제수", "답변 모델", "경로", "정확도", *TYPES, *VERDICTS, "평균 초"])
        w.writerow([stamp, a.tag, n, C.LLM_MODEL, route_name, f"{acc:.3f}",
                    *[f"{sum(by_type[t]) / len(by_type[t]):.3f}" if by_type[t] else "" for t in TYPES],
                    *[cnt[v] for v in VERDICTS], f"{avg:.1f}"])
    print(f"\n저장: {run_dir.relative_to(C.ROOT)}  (틀린 것부터 정렬된 answers.csv)")
    print(f"점수표: {HISTORY.relative_to(C.ROOT)}")


if __name__ == "__main__":
    main()
