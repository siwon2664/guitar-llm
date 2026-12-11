"""수집한 15개 브랜드 스펙 → RAG 인덱스.

  crawler/data/specs_*.csv
     ① 모델 단위 문서로 합침      → rag/index/docs.jsonl   (모델 1개 = 문서 1개)
     ② SQLite에 그대로 적재       → rag/index/specs.db     (숫자 조건 조회용)
     ③ BGE-M3로 임베딩            → rag/index/dense.npy, sparse.json

사용 (프로젝트 루트에서):
  python rag/build_index.py              # 전부
  python rag/build_index.py --no-embed   # ①② 만 (임베딩 모델 없이 빠르게 확인)

데이터를 다시 수집하거나 고치면 이 스크립트만 다시 돌리면 된다.
"""
import argparse
import csv
import glob
import json
import sqlite3
import sys
import time
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C

# 문서에서 위쪽에 보여줄 항목 순서 (나머지는 뒤에 이름순)
FIELD_ORDER = [
    "body_shape", "scale_length", "nut_width", "fingerboard_radius", "neck_depth_1st", "neck_depth_12th",
    "neck_shape", "number_of_frets", "fret_size", "body_material", "body_top", "body_back", "body_sides",
    "neck_material", "neck_construction", "fingerboard_material", "nut_material", "bridge_pickup",
    "middle_pickup", "neck_pickup", "pickup_configuration", "controls", "switching", "bridge",
    "tuning_machines", "hardware_finish", "color", "body_finish", "neck_finish", "strings",
]
META_COLS = ["brand", "sub_brand", "series", "guitar_type", "model", "model_number", "source_url", "accessed"]


def load_rows():
    rows = []
    for f in sorted(glob.glob(str(C.DATA_DIR / "specs_*.csv"))):
        with open(f, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r.get("model") and r.get("field") and r.get("value_raw"):
                    rows.append(r)
    return rows


def label(field):
    return field.replace("_", " ").capitalize()


def infer_type(meta):
    """종류(guitar_type)가 빈 브랜드 보정. Fender·PRS 수집 파일에 이 칸이 비어 있어서 "펜더 일렉 중 ~" 같은
    SQL 조건에서 통째로 빠지는 버그가 있었다 (3-B 평가 중 발견). 지금 수집분은 둘 다 일렉 기타뿐이다."""
    text = " ".join([meta.get("model", ""), meta.get("series", ""), meta.get("source_url", "")]).lower()
    if "bass" in text:
        return "Bass"
    if "acoustic" in text:
        return "Acoustic"
    return "Electric"


def build_docs(rows):
    """(출처 URL, 모델명)이 같은 행들을 문서 하나로. Yamaha처럼 한 URL에 여러 모델이 있어도 안 섞인다."""
    models = OrderedDict()
    for r in rows:
        key = (r["source_url"], r["model"])
        m = models.setdefault(key, {"meta": {c: (r.get(c) or "") for c in META_COLS}, "specs": OrderedDict()})
        if not m["meta"]["guitar_type"]:
            m["meta"]["guitar_type"] = infer_type(m["meta"])
        m["specs"].setdefault(r["field"], (r["value_raw"], r.get("value_mm") or ""))
    docs = []
    for i, ((url, _), m) in enumerate(models.items()):
        meta, specs = m["meta"], m["specs"]
        order = [f for f in FIELD_ORDER if f in specs] + sorted(f for f in specs if f not in FIELD_ORDER)
        brand = meta["brand"] + (f" ({meta['sub_brand']})" if meta["sub_brand"] and meta["sub_brand"] != meta["brand"] else "")
        head = [f"{brand} {meta['model']}",
                " | ".join(x for x in [meta["series"], meta["guitar_type"],
                                       f"Model no. {meta['model_number']}" if meta["model_number"] else ""] if x)]
        lines = []
        for f in order:
            raw, mm = specs[f]
            lines.append(f"{label(f)}: {raw}" + (f" [= {mm} mm]" if mm and "mm" not in raw else ""))
        docs.append({"id": i, **meta, "brand_key": meta["brand"], "n_fields": len(specs),
                     "text": "\n".join(h for h in head if h) + "\n" + "\n".join(lines)})
    return docs


def build_db(rows, docs):
    con = sqlite3.connect(C.DB_FILE)        # 파일을 지우지 않고 안을 비움 (다른 프로그램이 열고 있어도 됨)
    con.executescript("DROP VIEW IF EXISTS spec_view; DROP TABLE IF EXISTS specs; DROP TABLE IF EXISTS models;")
    con.execute("""CREATE TABLE models (id INTEGER PRIMARY KEY, brand TEXT, sub_brand TEXT, series TEXT,
                   guitar_type TEXT, model TEXT, model_number TEXT, source_url TEXT)""")
    con.execute("""CREATE TABLE specs (model_id INTEGER, category TEXT, field TEXT, value_raw TEXT,
                   value_mm REAL, value_mm_max REAL)""")
    ids = {(d["source_url"], d["model"]): d["id"] for d in docs}
    con.executemany("INSERT INTO models VALUES (?,?,?,?,?,?,?,?)",
                    [(d["id"], d["brand"], d["sub_brand"], d["series"], d["guitar_type"], d["model"],
                      d["model_number"], d["source_url"]) for d in docs])

    def mm(v):  # '241.3-355.6' → (241.3, 355.6)
        try:
            parts = [float(x) for x in v.split("-") if x]
            return (parts[0], parts[-1]) if parts else (None, None)
        except ValueError:
            return (None, None)
    con.executemany("INSERT INTO specs VALUES (?,?,?,?,?,?)",
                    [(ids[(r["source_url"], r["model"])], r.get("category", ""), r["field"], r["value_raw"],
                      *mm(r.get("value_mm") or "")) for r in rows])
    # 두 값이 한 칸에 든 항목(Schecter neck_thickness 등)을 neck_depth_1st/12th·nut_width로 나눠 덧붙임 (normalize.py)
    import normalize
    by = {}
    for r in rows:
        by.setdefault(ids[(r["source_url"], r["model"])], {}).setdefault(r["field"], r["value_raw"])
    derived = normalize.derive(by)
    con.executemany("INSERT INTO specs VALUES (?,?,?,?,?,?)",
                    [(mid, "neck", nf, raw, mm, mm) for mid, nf, raw, mm in derived])
    build_db.derived = len(derived)
    con.execute("CREATE INDEX ix_field ON specs(field, value_mm)")
    con.execute("""CREATE VIEW spec_view AS SELECT m.brand, m.series, m.guitar_type, m.model, s.field,
                   s.value_raw, s.value_mm, s.value_mm_max, m.source_url FROM specs s JOIN models m ON m.id = s.model_id""")
    con.commit()
    con.close()


def embed(docs):
    import numpy as np
    from FlagEmbedding import BGEM3FlagModel
    device = C.BUILD_DEVICE
    if device == "auto":
        import torch
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"  {C.EMBED_MODEL} 불러오는 중 (처음엔 약 2.3GB 내려받음) — {device}")
    if device == "cpu":
        print("  (GPU를 못 찾아 CPU로 해요. 수십 분 걸릴 수 있어요)")
    model = BGEM3FlagModel(C.EMBED_MODEL, use_fp16=device != "cpu", devices=device)
    t = time.time()
    out = model.encode([d["text"] for d in docs], batch_size=16, max_length=C.EMBED_MAX_LEN,
                       return_dense=True, return_sparse=True, return_colbert_vecs=False)
    np.save(C.DENSE_FILE, out["dense_vecs"].astype("float32"))
    sparse = [{str(k): float(v) for k, v in w.items()} for w in out["lexical_weights"]]
    C.SPARSE_FILE.write_text(json.dumps(sparse), encoding="utf-8")
    print(f"  임베딩 {len(docs)}개, {time.time() - t:.0f}초")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-embed", action="store_true", help="문서·DB만 만들고 임베딩은 건너뜀")
    ap.add_argument("--brands", help="테스트용: 일부 브랜드만 (예: fender,suhr)")
    a = ap.parse_args()
    C.INDEX_DIR.mkdir(parents=True, exist_ok=True)

    rows = load_rows()
    if a.brands:
        keep = {b.strip().lower() for b in a.brands.split(",")}
        rows = [r for r in rows if any(k in r["brand"].lower() for k in keep)]
    if not rows:
        sys.exit(f"{C.DATA_DIR} 에 specs_*.csv가 없어요. 드라이브 백업 데이터를 먼저 풀어주세요.")
    docs = build_docs(rows)
    with open(C.DOCS_FILE, "w", encoding="utf-8") as fh:
        for d in docs:
            fh.write(json.dumps(d, ensure_ascii=False) + "\n")
    brands = OrderedDict()
    for d in docs:
        brands[d["brand"]] = brands.get(d["brand"], 0) + 1
    print(f"① 문서 {len(docs)}개 ({len(rows)}행) → {C.DOCS_FILE.relative_to(C.ROOT)}")
    print("   " + ", ".join(f"{b} {n}" for b, n in brands.items()))

    build_db(rows, docs)
    print(f"② SQLite → {C.DB_FILE.relative_to(C.ROOT)}  (나눠서 덧붙인 수치 {build_db.derived}개: normalize.py)")

    if a.no_embed:
        print("③ 임베딩 건너뜀 (--no-embed)")
    else:
        embed(docs)
        print(f"③ 임베딩 → {C.DENSE_FILE.relative_to(C.ROOT)}, {C.SPARSE_FILE.relative_to(C.ROOT)}")
    print("끝. 이제  python rag/ask.py")


if __name__ == "__main__":
    main()
