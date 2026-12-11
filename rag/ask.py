"""기타 스펙 질문하기: 하이브리드 검색(BGE-M3) → 상위 문서 → Qwen(Ollama)이 그 문서만 보고 답함.

사용 (프로젝트 루트에서, Ollama가 켜져 있어야 함):
  python rag/ask.py                                  # 대화형
  python rag/ask.py "Player II Stratocaster 너트 폭은?"
  python rag/ask.py --search-only "얇은 넥 HSS 스트랫"   # Qwen 없이 검색 결과만 (검색 품질 확인용)
  python rag/ask.py "잭슨 일렉 중 너트 폭 43mm 이상 모두"  # 숫자 조건·최대최소·목록 → SQL 경로 (sql_route.py)
  python rag/ask.py --no-sql "..."                     # SQL 경로 끄고 검색 경로만
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C

SYSTEM_PROMPT = """너는 기타 스펙 도우미야. 아래 [자료]에 있는 제조사 공식 스펙만 근거로 한국어로 답해.
규칙:
- 숫자(스케일, 너트 폭, 지판 곡률, 넥 두께 등)는 자료에 적힌 값을 그대로 옮기고, 인치와 mm가 있으면 둘 다 적어.
- 부품명·모델명·목재·마감·픽업 이름 같은 스펙 값은 자료의 영어 원문 그대로 적어. 한글로 옮기지 마.
  예) "Dual Humbucking with Neodymium magnets" → 그대로. "듀얼 험버킹" 같은 번역 금지.
  설명 문장(조사, 서술)만 한국어로 써.
- 자료에 없는 내용은 추측하지 말고 "수집한 데이터에 없음"이라고 말해. "~라서 다를 수 있다" 같은 추측도 덧붙이지 마.
- 여러 모델을 비교할 때는 짧은 표로 정리해.
- 답 끝에 근거로 쓴 모델명과 출처 URL을 적어."""


class Retriever:
    def __init__(self):
        if not C.DENSE_FILE.exists():
            sys.exit("인덱스가 없어요. 먼저  python rag/build_index.py  를 실행해주세요.")
        self.docs = [json.loads(l) for l in C.DOCS_FILE.read_text(encoding="utf-8").splitlines()]
        self.dense = np.load(C.DENSE_FILE)
        self.sparse = json.loads(C.SPARSE_FILE.read_text(encoding="utf-8"))
        self.doc_brand = [canon_brand(d["brand"], d.get("sub_brand", "")) for d in self.docs]
        self.names = [name_variants(d) for d in self.docs]          # 모델명 가산용 (전체/브랜드 뗀/색상 뗀)
        from FlagEmbedding import BGEM3FlagModel
        self.model = BGEM3FlagModel(C.EMBED_MODEL, use_fp16=False, devices=C.QUERY_DEVICE)

    def brands_in(self, q):
        ql = q.lower()
        return {b for b, al in C.BRAND_ALIASES.items() if any(a in ql for a in al)}

    def search(self, q, k=C.TOP_K):
        out = self.model.encode([q], max_length=256, return_dense=True, return_sparse=True)
        qd = out["dense_vecs"][0]
        qs = {str(t): w for t, w in out["lexical_weights"][0].items()}
        dense = self.dense @ qd                                     # 의미 점수 (정규화돼 있어 코사인 유사도)
        sparse = np.array([sum(w * d.get(t, 0.0) for t, w in qs.items()) for d in self.sparse])  # 키워드 점수
        score = dense + C.SPARSE_WEIGHT * sparse
        # 모델명 가산: 질문에 모델명이 '단어 단위로' 그대로 있으면 가산. 여러 모델이 걸리면 가장 길게 일치한 것만
        # (짧은 이름 FSX5도 잡고, 'J-45 EC' 질문에서 'J-45 EC Studio'보다 'J-45 EC'를 우대)
        nq = f" {norm(q)} "
        hit = np.array([max((len(n) for n in vs if f" {n} " in nq), default=0) for vs in self.names])
        if hit.max() > 0:
            hit = np.where(hit == hit.max(), hit, 0)
        bonus = np.minimum(C.NAME_BONUS * hit / 30, C.NAME_BONUS)
        bonus = np.where(hit > 0, np.maximum(bonus, C.NAME_BONUS * 0.4), 0.0)   # 짧은 이름도 최소 가산은 받게
        score = score + bonus
        brands = self.brands_in(q)
        if brands:                                                  # 브랜드를 말했으면 그 브랜드만
            mask = np.array([self.doc_brand[i] in brands for i in range(len(self.docs))])
            if mask.any():
                score = np.where(mask, score, -1e9)
        idx = np.argsort(-score)[:k]
        return [(self.docs[i], float(score[i]), float(dense[i]), float(sparse[i])) for i in idx], brands


def name_variants(d):
    """모델명 가산에 쓸 이름들: 전체 / 브랜드를 뗀 것 / 색상(쉼표 뒤)을 뗀 것. 3글자 미만은 뺌 ('SG' 같은 건 너무 흔함)"""
    full = d["model"]
    no_color = full.split(",")[0]
    out = set()
    for n in (full, no_color):
        out.add(norm(n))
        for b in {d["brand"], d.get("sub_brand", "")} - {""}:      # 'Epiphone Casino' → 'Casino'
            out.add(norm(re.sub(rf"^\s*{re.escape(b)}\s+", "", n, flags=re.I)))
    return [n for n in out if len(n.replace(" ", "")) >= 3]


# ---------- 비교 질문: 모델마다 따로 검색 ----------
# 'A와 B 중에서 …' 를 한 번에 검색하면 한쪽 모델 문서가 상위 5개를 다 차지할 수 있다 (v2: FSX5 누락).
COMPARE_SPLIT = re.compile(r"(?<=[0-9A-Za-z)'\".])\s*(?:와|과|이랑|랑|하고)\s+|\s+(?:vs\.?|VS|대)\s+")


def split_compare(q):
    """'Yamaha LL6M ARE와 Yamaha FSX5 중에서 스케일이 더 긴 모델은?' → ['Yamaha LL6M ARE', 'Yamaha FSX5']
    비교 질문이 아니면 None"""
    if not re.search(r"중에서|중에|중\s|비교|차이|vs|VS|더\s|같아|같나|같은지|같음|다른지|다르", q):
        return None
    parts = COMPARE_SPLIT.split(q, maxsplit=1)
    if len(parts) != 2:
        return None
    a, rest = parts[0].strip(), parts[1].strip()
    # B는 앞에서부터 영문·숫자 단어나 브랜드 한글 표기만 이어받고, 한국어 서술이 나오면 멈춤
    hangul_brands = {al for als in C.BRAND_ALIASES.values() for al in als if re.search(r"[가-힣]", al)}
    b = []
    for tok in rest.split():
        core = re.sub(r"(의|은|는|이|가|을|를|중에서|중에|중)$", "", tok)
        if re.search(r"[가-힣]", core) and core not in hangul_brands:
            break
        b.append(core)
        if core != tok:                                            # 'FSX5의'처럼 조사가 붙어 있었으면 여기서 끝
            break
    b = " ".join(b).strip()
    if not a or not b:
        return None
    if len(b.split()) == 1 and len(a.split()) >= 2:                # 'Les Paul Standard 50s vs 60s' → 앞 이름 이어받기
        b = " ".join(a.split()[:-1] + [b])
    return [a, b]


def compare_parts(ret, q):
    """비교 질문의 두 모델 이름 (B가 생략한 앞이름·브랜드를 채운 것). 비교 질문이 아니면 None"""
    parts = split_compare(q)
    if not parts:
        return None
    a, b = parts
    b = inherit_name(ret, a, b)
    if not ret.brands_in(b) and ret.brands_in(a):
        b = " ".join(sorted(ret.brands_in(a))) + " " + b
    return a, b


def search_compare(ret, q, per=3, tops=None):
    """모델마다 따로 검색해서 상위 per개씩 번갈아 합침. tops에 리스트를 주면 모델별 1등 문서를 담아 줌"""
    parts = compare_parts(ret, q)
    if not parts:
        return None
    lists = [ret.search(p, k=per)[0] for p in parts]
    if tops is not None:
        tops.extend(l[0][0] for l in lists if l)
    merged, seen = [], set()
    for row in (x for pair in zip(*lists) for x in pair):
        key = (row[0]["source_url"], row[0]["model"])
        if key not in seen:
            seen.add(key)
            merged.append(row)
    return merged


def inherit_name(ret, a, b):
    """'Nick Johnston Traditional과 USA Signature' 처럼 B가 A의 이름 앞부분을 생략했으면 이어붙인다.
    B, A앞1단어+B, A앞2단어+B … 를 각각 검색해서, 1등 모델명에 자기 단어가 가장 많이 들어간 후보를 고른다."""
    at, bt = a.split(), b.split()
    if len(at) < 2 or set(map(str.lower, at)) & set(map(str.lower, bt)):
        return b
    best, best_score = b, -1.0
    for i in range(0, len(at)):
        cand = " ".join(at[:i] + bt)
        hits, _ = ret.search(cand, k=1)
        if not hits:
            continue
        name = f" {norm(hits[0][0]['model'])} "
        words = norm(cand).split()
        score = sum(f" {w} " in name for w in words) / len(words) + 0.01 * i   # 같으면 더 많이 이어받은 쪽
        if score > best_score:
            best, best_score = cand, score
    return best


def canon_brand(brand, sub=""):
    """'Ernie Ball Music Man' → 'Music Man'처럼 데이터의 브랜드명을 config의 브랜드 키로 맞춤"""
    b = f"{brand} {sub}".lower()
    for key, aliases in C.BRAND_ALIASES.items():
        if key.lower() in b or any(a in b for a in aliases if a.isascii()):
            return key
    return brand


def norm(s):
    s = re.sub(r"[®™]", "", s.lower())
    return re.sub(r"[^0-9a-z가-힣]+", " ", s).strip()


def llm(system, user, temperature=0.1):
    """Ollama에 system + user 한 번 묻고 답 텍스트를 돌려줌 (SQL 경로도 같이 씀)"""
    body = {
        "model": C.LLM_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "think": False,
        "options": {"temperature": temperature, "num_ctx": C.NUM_CTX},
    }
    try:
        r = requests.post(f"{C.OLLAMA_HOST}/api/chat", json=body, timeout=600)
    except requests.ConnectionError:
        sys.exit("Ollama에 연결이 안 돼요. Ollama 앱을 켜거나  ollama serve  를 실행해주세요.")
    if r.status_code == 404:
        sys.exit(f"Ollama에 {C.LLM_MODEL} 모델이 없어요.  ollama pull {C.LLM_MODEL}  를 먼저 실행해주세요.")
    r.raise_for_status()
    return r.json()["message"]["content"]


def answer(ret, q, use_sql=True):
    """질문 하나에 답하기. 숫자 조건·최대최소·목록이면 SQL 경로, 아니면(또는 SQL 실패 시) 검색 경로.
    (답변, 경로) — 경로는 'sql' 또는 'rag'. eval_hard.py가 이 함수를 쓴다."""
    import route
    import sql_route
    import terms
    qx, found = terms.expand(q)                     # 은어·한글 모델명 → 영문 ('스트랫' → Stratocaster)
    kind, info = route.classify(q, qx, terms.protected_terms(q))
    if kind == "out":                               # 연주감·음색·관리·수리·가격 → 범위 밖 안내 (코드가 씀)
        return route.answer_out(info), "out"
    if kind == "clarify":                           # 후보가 너무 많음 → 범위를 보여주고 되물음 (코드가 씀)
        return route.answer_clarify(info), "clarify"
    if kind == "nodata":                            # 연식별 스펙처럼 데이터에 원래 없는 것 (코드가 씀)
        return route.answer_nodata(info), "nodata"
    note = terms.note(found)
    if kind == "mixed":                             # 스펙 + 범위 밖 → 스펙만 답하고 선 긋기
        note = " / ".join(x for x in [note, route.MIXED_NOTE.format(topics="·".join(info["topics"]))] if x)
    if use_sql and sql_route.needs_sql(qx):
        got = sql_route.answer_sql(qx, llm)
        if got:
            return got[0], "sql"
    tops = []
    hits = search_compare(ret, qx, tops=tops)
    if hits and len(tops) == 2:                     # 숫자 항목 비교는 코드가 결론을 씀 (v8: Qwen이 결론을 뒤집음)
        got = route.answer_compare(qx, tops, info.get("topics") if kind == "mixed" else None)
        if got:
            return got, "compare"
    hits = hits or ret.search(qx)[0]
    return ask_llm(q, hits, note), "rag"


def ask_llm(question, hits, note=""):
    context = "\n\n".join(f"[자료 {i + 1}] 출처: {d['source_url']}\n{d['text']}" for i, (d, *_) in enumerate(hits))
    body = {
        "model": C.LLM_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": f"[자료]\n{context}\n\n[질문]\n{question}" + (f"\n({note})" if note else "")}],
        "stream": False,
        "think": False,                       # Qwen3의 생각 모드 끔 (빠르게 답하게)
        "options": {"temperature": 0.1, "num_ctx": C.NUM_CTX},
    }
    try:
        r = requests.post(f"{C.OLLAMA_HOST}/api/chat", json=body, timeout=600)
    except requests.ConnectionError:
        sys.exit("Ollama에 연결이 안 돼요. Ollama 앱을 켜거나  ollama serve  를 실행해주세요.")
    if r.status_code == 404:
        sys.exit(f"Ollama에 {C.LLM_MODEL} 모델이 없어요.  ollama pull {C.LLM_MODEL}  를 먼저 실행해주세요.")
    r.raise_for_status()
    return r.json()["message"]["content"]


def show_hits(hits, brands):
    if brands:
        print(f"  (브랜드 필터: {', '.join(sorted(brands))})")
    for i, (d, s, ds, ss) in enumerate(hits, 1):
        print(f"  {i}. [{s:.3f} = 의미 {ds:.3f} + 키워드 {ss:.3f}] {d['brand']} {d['model']}  ({d['n_fields']}개 항목)")


def run(ret, q, search_only, use_sql=True):
    import sql_route
    import terms
    import route
    q_orig = q
    q, found = terms.expand(q)
    if found:
        print(f"  ({terms.note(found)} → 검색: {q})")
    kind, info = route.classify(q_orig, q, terms.protected_terms(q_orig))
    if kind in ("out", "clarify", "nodata") and not search_only:
        print(f"\n[{ {'out': '범위 밖', 'clarify': '되묻기', 'nodata': '데이터 없음'}[kind] }]\n")
        print({"out": route.answer_out, "clarify": route.answer_clarify, "nodata": route.answer_nodata}[kind](info))
        return
    extra = route.MIXED_NOTE.format(topics="·".join(info["topics"])) if kind == "mixed" else ""
    if use_sql and not search_only and sql_route.needs_sql(q):
        t = time.time()
        print(f"\n숫자 조건·목록 질문 → SQL 경로 ({C.LLM_MODEL})")
        got = sql_route.answer_sql(q, llm)
        if got:
            ans, sql = got
            print(f"  SQL: {sql}")
            print("\n" + ans)
            print(f"\n({time.time() - t:.1f}초)")
            return
    t = time.time()
    hits, brands = ret.search(q)
    cmp_hits = search_compare(ret, q)
    if cmp_hits:
        print(f"  (비교 질문 → 모델별로 따로 검색: {' / '.join(split_compare(q))})")
        hits = cmp_hits
    print(f"\n검색 ({time.time() - t:.1f}초)")
    show_hits(hits, brands)
    if search_only:
        return
    t = time.time()
    print(f"\n{C.LLM_MODEL} 답변 생성 중…")
    print("\n" + ask_llm(q_orig, hits, " / ".join(x for x in [terms.note(found), extra] if x)))
    print(f"\n({time.time() - t:.1f}초)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--search-only", action="store_true", help="Qwen 없이 검색 결과만")
    ap.add_argument("--no-sql", action="store_true", help="SQL 경로 끄기 (예전처럼 검색 경로만)")
    a = ap.parse_args()
    print("검색 모델 불러오는 중…")
    ret = Retriever()
    if a.question:
        run(ret, " ".join(a.question), a.search_only, not a.no_sql)
        return
    print("질문을 입력하세요 (끝내려면 빈 줄 엔터)")
    while True:
        try:
            q = input("\n질문> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            break
        run(ret, q, a.search_only, not a.no_sql)


if __name__ == "__main__":
    main()
