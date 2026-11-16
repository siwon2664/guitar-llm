"""기타 스펙 질문하기: 하이브리드 검색(BGE-M3) → 상위 문서 → Qwen(Ollama)이 그 문서만 보고 답함.

사용 (프로젝트 루트에서, Ollama가 켜져 있어야 함):
  python rag/ask.py                                  # 대화형
  python rag/ask.py "Player II Stratocaster 너트 폭은?"
  python rag/ask.py --search-only "얇은 넥 HSS 스트랫"   # Qwen 없이 검색 결과만 (검색 품질 확인용)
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
- 자료에 없는 내용은 추측하지 말고 "수집한 데이터에 없음"이라고 말해.
- 여러 모델을 비교할 때는 짧은 표로 정리해.
- 답 끝에 근거로 쓴 모델명과 출처 URL을 적어."""


class Retriever:
    def __init__(self):
        if not C.DENSE_FILE.exists():
            sys.exit("인덱스가 없어요. 먼저  python rag/build_index.py  를 실행해주세요.")
        self.docs = [json.loads(l) for l in C.DOCS_FILE.read_text(encoding="utf-8").splitlines()]
        self.dense = np.load(C.DENSE_FILE)
        self.sparse = json.loads(C.SPARSE_FILE.read_text(encoding="utf-8"))
        self.names = [norm(d["model"]) for d in self.docs]
        self.doc_brand = [canon_brand(d["brand"], d.get("sub_brand", "")) for d in self.docs]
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
        nq = norm(q)
        bonus = np.array([C.NAME_BONUS * len(n) / 30 if len(n) >= 6 and n in nq else 0.0 for n in self.names])
        score = score + np.minimum(bonus, C.NAME_BONUS)             # 모델명이 질문에 그대로 있으면 가산
        brands = self.brands_in(q)
        if brands:                                                  # 브랜드를 말했으면 그 브랜드만
            mask = np.array([self.doc_brand[i] in brands for i in range(len(self.docs))])
            if mask.any():
                score = np.where(mask, score, -1e9)
        idx = np.argsort(-score)[:k]
        return [(self.docs[i], float(score[i]), float(dense[i]), float(sparse[i])) for i in idx], brands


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


def ask_llm(question, hits):
    context = "\n\n".join(f"[자료 {i + 1}] 출처: {d['source_url']}\n{d['text']}" for i, (d, *_) in enumerate(hits))
    body = {
        "model": C.LLM_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": f"[자료]\n{context}\n\n[질문]\n{question}"}],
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


def run(ret, q, search_only):
    t = time.time()
    hits, brands = ret.search(q)
    print(f"\n검색 ({time.time() - t:.1f}초)")
    show_hits(hits, brands)
    if search_only:
        return
    t = time.time()
    print(f"\n{C.LLM_MODEL} 답변 생성 중…")
    print("\n" + ask_llm(q, hits))
    print(f"\n({time.time() - t:.1f}초)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--search-only", action="store_true", help="Qwen 없이 검색 결과만")
    a = ap.parse_args()
    print("검색 모델 불러오는 중…")
    ret = Retriever()
    if a.question:
        run(ret, " ".join(a.question), a.search_only)
        return
    print("질문을 입력하세요 (끝내려면 빈 줄 엔터)")
    while True:
        try:
            q = input("\n질문> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            break
        run(ret, q, a.search_only)


if __name__ == "__main__":
    main()
