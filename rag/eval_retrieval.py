"""1단계 평가: 검색 성능 (Qwen 없이, 몇 분이면 끝).

수집 데이터(specs.db)에서 "{브랜드} {모델} {항목} 알려줘" 같은 질문을 자동으로 만들고,
검색 결과 안에 정답 모델이 몇 등으로 나오는지 잰다.

  Hit@1      정답 모델이 1등인 비율
  Recall@5   정답 모델이 상위 5개(= Qwen이 보는 문서) 안에 든 비율   ← 제일 중요
  MRR        정답 순위의 역수 평균 (1등=1, 2등=0.5, … 10위 밖=0)

정답은 두 가지 기준으로 같이 본다.
  정확   색상·버전까지 똑같은 그 문서          (예: "Casino, Natural")
  계열   색상만 다른 같은 모델도 정답으로 인정  (예: "Casino, Vintage Sunburst" — 스펙이 같음)

사용 (rag 폴더에서):
  python eval_retrieval.py                     # 질문 세트가 없으면 만들고 평가
  python eval_retrieval.py --tag 키워드0.5     # 설정을 바꿔본 뒤 이름을 붙여 기록
  python eval_retrieval.py --regen --n 500     # 질문 세트를 새로 만듦 (기존 점수와 비교가 안 되니 주의)
  python eval_retrieval.py --device cuda:0     # 검색 임베딩을 GPU로 (빠름)

결과
  eval/history.csv               실행할 때마다 한 줄씩 쌓이는 점수표 (깃허브에 올려도 됨)
  eval/runs/<시각>_<태그>/       요약(summary.txt)과 틀린 질문 목록(failures.csv)
  eval/retrieval_set.jsonl       질문 세트 (수집 데이터 값이 들어 있어 깃허브에 안 올림)
"""
import argparse
import csv
import json
import random
import re
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C
import ask

EVAL_DIR = C.ROOT / "rag" / "eval"
SET_FILE = EVAL_DIR / "retrieval_set.jsonl"
HISTORY = EVAL_DIR / "history.csv"
DEPTH = 10                                   # 10위까지 보고 순위를 기록 (MRR 계산용)

# 질문에 쓸 항목과 한국어 이름 (사람들이 실제로 많이 묻는 것 위주)
FIELDS = {
    "scale_length": ["스케일", "스케일 길이"],
    "nut_width": ["너트 폭", "너트 너비"],
    "fingerboard_radius": ["지판 곡률", "지판 R값"],
    "neck_shape": ["넥 쉐입", "넥 모양"],
    "neck_depth_1st": ["1프렛 넥 두께"],
    "number_of_frets": ["프렛 수", "프렛 개수"],
    "fret_size": ["프렛 사이즈"],
    "body_material": ["바디 재질", "바디 목재"],
    "neck_material": ["넥 재질", "넥 목재"],
    "fingerboard_material": ["지판 재질", "지판 목재"],
    "bridge_pickup": ["브릿지 픽업"],
    "neck_pickup": ["넥 픽업"],
    "pickup_configuration": ["픽업 구성"],
    "bridge": ["브릿지"],
    "tuning_machines": ["헤드머신", "튜너"],
}

# 질문 말투 (style 이름은 결과표에서 말투별 점수를 볼 때 쓰임)
TEMPLATES = [
    ("영문브랜드+모델", "{brand} {model} {label} 알려줘"),
    ("한글브랜드+모델", "{brand_ko} {model} {label}{eun}?"),
    ("모델만", "{model} {label} 뭐야?"),
    ("색상뺀모델", "{brand_ko} {base} {label} 알려줘"),
]


def eun(word):
    """받침 있으면 '은', 없으면 '는' (스케일은 / 스케일 길이는)"""
    c = word[-1]
    if "가" <= c <= "힣":
        return "은" if (ord(c) - 0xAC00) % 28 else "는"
    return "은"


def base_name(model):
    """'Epiphone Casino, Natural, Exclusive' → 'epiphone casino' (색상·한정판 표기 제거)"""
    m = model.split(",")[0]
    m = re.sub(r"\b(left[- ]handed|lefty)\b", "", m, flags=re.I)
    return ask.norm(m)


def brand_ko(brand_key):
    al = C.BRAND_ALIASES.get(brand_key, [])
    return next((a for a in al if re.search(r"[가-힣]", a)), brand_key)


def make_set(n, seed):
    if not C.DB_FILE.exists():
        sys.exit("인덱스가 없어요. 먼저  python build_index.py  를 실행해주세요.")
    con = sqlite3.connect(C.DB_FILE)
    rows = con.execute(f"""SELECT m.brand, m.sub_brand, m.model, m.source_url, s.field, s.value_raw
                           FROM specs s JOIN models m ON m.id = s.model_id
                           WHERE s.field IN ({','.join('?' * len(FIELDS))})""", list(FIELDS)).fetchall()
    con.close()
    by_brand = defaultdict(list)
    for brand, sub, model, url, field, value in rows:
        if value and value.strip():
            by_brand[ask.canon_brand(brand, sub or "")].append((brand, model, url, field, value.strip()))

    rnd = random.Random(seed)
    per = max(1, n // len(by_brand))                 # 브랜드마다 같은 개수 (큰 브랜드에 점수가 쏠리지 않게)
    items = []
    for bk in sorted(by_brand):
        pool = by_brand[bk]
        rnd.shuffle(pool)
        seen = set()
        for brand, model, url, field, value in pool:
            if (url, model) in seen:                 # 한 모델에서 질문 하나만
                continue
            seen.add((url, model))
            style, tpl = rnd.choice(TEMPLATES)
            # 모델명에 이미 브랜드가 들어 있으면("Epiphone Casino") 브랜드를 두 번 쓰지 않음
            short = re.sub(rf"^{re.escape(brand)}\s+", "", model, flags=re.I)
            short_base = short.split(",")[0].strip()
            q = tpl.format(brand=bk, brand_ko=brand_ko(bk), model=short, base=short_base,
                           label=(lab := rnd.choice(FIELDS[field])), eun=eun(lab))
            items.append({"qid": len(items), "question": q, "style": style, "brand": bk, "field": field,
                          "gold_url": url, "gold_model": model, "gold_base": base_name(model),
                          "gold_value": value})
            if len(seen) >= per:
                break
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    with open(SET_FILE, "w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    print(f"질문 세트 {len(items)}개 생성 → {SET_FILE.relative_to(C.ROOT)}  (브랜드당 최대 {per}개, seed {seed})")
    return items


def load_set():
    return [json.loads(l) for l in SET_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]


def ranks(hits, it):
    """정답 문서의 순위 (없으면 None) — 정확 기준, 계열 기준"""
    exact = family = None
    for r, (d, *_) in enumerate(hits, 1):
        if exact is None and d["source_url"] == it["gold_url"] and d["model"] == it["gold_model"]:
            exact = r
        if family is None and ask.canon_brand(d["brand"], d.get("sub_brand", "")) == it["brand"] \
                and base_name(d["model"]) == it["gold_base"]:
            family = r
    return exact, family


def metrics(rs, k):
    n = len(rs) or 1
    return {"hit1": sum(r == 1 for r in rs) / n,
            f"recall{k}": sum(r is not None and r <= k for r in rs) / n,
            "mrr": sum(1 / r for r in rs if r) / n}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300, help="질문 수 (새로 만들 때)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--regen", action="store_true", help="질문 세트를 새로 만듦")
    ap.add_argument("--tag", default="", help="이번 실행 이름 (예: v0, 키워드0.5)")
    ap.add_argument("--device", help="검색 임베딩 장치 (기본은 config의 QUERY_DEVICE)")
    a = ap.parse_args()

    items = make_set(a.n, a.seed) if a.regen or not SET_FILE.exists() else load_set()
    if a.device:
        C.QUERY_DEVICE = a.device
    k = C.TOP_K

    print("검색 모델 불러오는 중…")
    ret = ask.Retriever()
    known = {(d["source_url"], d["model"]) for d in ret.docs}
    missing = sum((it["gold_url"], it["gold_model"]) not in known for it in items)
    if missing:
        print(f"  주의: 질문 {missing}개의 정답 모델이 지금 인덱스에 없어요 (데이터가 바뀜 → --regen 고려)")

    results = []
    t0 = time.time()
    for i, it in enumerate(items, 1):
        hits, _ = ret.search(it["question"], k=DEPTH)
        ex, fam = ranks(hits, it)
        results.append({**it, "rank_exact": ex, "rank_family": fam,
                        "top": [f"{d['brand']} | {d['model']}" for d, *_ in hits[:k]]})
        if i % 50 == 0 or i == len(items):
            print(f"  {i}/{len(items)}  ({time.time() - t0:.0f}초)")
    secs = time.time() - t0

    # ---- 집계 ----
    lines = []
    def table(title, key):
        groups = defaultdict(list)
        for r in results:
            groups[r[key]].append(r)
        lines.append(f"\n[{title}별]  (계열 기준)")
        lines.append(f"  {'개수':>4} {'Hit@1':>7} {f'R@{k}':>7}   이름")
        for g, rs in sorted(groups.items(), key=lambda x: metrics([r['rank_family'] for r in x[1]], k)[f'recall{k}']):
            m = metrics([r["rank_family"] for r in rs], k)
            lines.append(f"  {len(rs):>4} {m['hit1']:>7.1%} {m[f'recall{k}']:>7.1%}   {g}")

    ex = metrics([r["rank_exact"] for r in results], k)
    fa = metrics([r["rank_family"] for r in results], k)
    lines.insert(0, f"질문 {len(results)}개, 질문당 {secs / len(results):.2f}초, "
                    f"SPARSE_WEIGHT={C.SPARSE_WEIGHT}, NAME_BONUS={C.NAME_BONUS}, TOP_K={k}")
    lines.insert(1, f"\n          {'Hit@1':>7} {f'Recall@{k}':>10} {'MRR':>6}")
    lines.insert(2, f"  정확    {ex['hit1']:>7.1%} {ex[f'recall{k}']:>10.1%} {ex['mrr']:>6.3f}")
    lines.insert(3, f"  계열    {fa['hit1']:>7.1%} {fa[f'recall{k}']:>10.1%} {fa['mrr']:>6.3f}")
    table("브랜드", "brand")
    table("질문 말투", "style")
    table("항목", "field")
    report = "\n".join(lines)
    print("\n" + report)

    # ---- 저장 ----
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    run_dir = EVAL_DIR / "runs" / (stamp + (f"_{a.tag}" if a.tag else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.txt").write_text(report, encoding="utf-8")
    with open(run_dir / "failures.csv", "w", newline="", encoding="utf-8-sig") as fh:   # 엑셀에서 바로 열림
        w = csv.writer(fh)
        w.writerow(["질문", "말투", "브랜드", "항목", "정답 모델", "계열 순위", "정확 순위"] + [f"{i}위" for i in range(1, k + 1)])
        for r in results:
            if r["rank_family"] is None or r["rank_family"] > 1:     # 1등이 아닌 것만
                w.writerow([r["question"], r["style"], r["brand"], r["field"], r["gold_model"],
                            r["rank_family"] or f">{DEPTH}", r["rank_exact"] or f">{DEPTH}"] + r["top"])
    new = not HISTORY.exists()
    with open(HISTORY, "a", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["시각", "태그", "질문수", "임베딩", "SPARSE_WEIGHT", "NAME_BONUS", "TOP_K",
                        "정확 Hit@1", f"정확 R@{k}", "계열 Hit@1", f"계열 R@{k}", "계열 MRR"])
        w.writerow([stamp, a.tag, len(results), C.EMBED_MODEL, C.SPARSE_WEIGHT, C.NAME_BONUS, k,
                    f"{ex['hit1']:.3f}", f"{ex[f'recall{k}']:.3f}", f"{fa['hit1']:.3f}",
                    f"{fa[f'recall{k}']:.3f}", f"{fa['mrr']:.3f}"])
    print(f"\n저장: {run_dir.relative_to(C.ROOT)}  (틀린 질문은 failures.csv)")
    print(f"점수표: {HISTORY.relative_to(C.ROOT)}")


if __name__ == "__main__":
    main()
