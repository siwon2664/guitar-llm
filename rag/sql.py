"""스펙 DB에 SQL로 직접 묻기 — 숫자 조건 조회용 (벡터 검색이 못 하는 것).

사용 (프로젝트 루트에서):
  python rag/sql.py "SELECT brand, model, value_raw FROM spec_view WHERE field='nut_width' AND value_mm >= 43 LIMIT 20"
  python rag/sql.py --examples        # 예시 쿼리 실행

테이블
  models(id, brand, sub_brand, series, guitar_type, model, model_number, source_url)
  specs(model_id, category, field, value_raw, value_mm, value_mm_max)
  spec_view: 위 둘을 합친 보기 (brand, series, guitar_type, model, field, value_raw, value_mm, value_mm_max, source_url)
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C

EXAMPLES = {
    "너트 폭 43mm 이상 일렉 기타": """
        SELECT brand, model, value_raw FROM spec_view
        WHERE field='nut_width' AND value_mm >= 43 AND guitar_type != 'Bass'
        ORDER BY value_mm DESC LIMIT 15""",
    "스케일 24.75인치(628.65mm) 근처 모델 수, 브랜드별": """
        SELECT brand, COUNT(*) n FROM spec_view
        WHERE field='scale_length' AND value_mm BETWEEN 626 AND 630
        GROUP BY brand ORDER BY n DESC""",
    "1프렛 넥 두께가 가장 얇은 10개": """
        SELECT brand, model, value_raw FROM spec_view
        WHERE field='neck_depth_1st' AND value_mm IS NOT NULL
        ORDER BY value_mm LIMIT 10""",
    "브랜드별 모델 수": """
        SELECT brand, COUNT(*) n FROM models GROUP BY brand ORDER BY n DESC""",
}


def show(con, sql):
    cur = con.execute(sql)
    cols = [c[0] for c in cur.description]
    rows = cur.fetchall()
    w = [max(len(str(c)), *(len(str(r[i]))[:60] if False else min(len(str(r[i])), 60) for r in rows)) if rows else len(c)
         for i, c in enumerate(cols)]
    print(" | ".join(str(c).ljust(w[i]) for i, c in enumerate(cols)))
    print("-+-".join("-" * x for x in w))
    for r in rows:
        print(" | ".join(str(v)[:60].ljust(w[i]) for i, v in enumerate(r)))
    print(f"({len(rows)}행)")


def main():
    if not C.DB_FILE.exists():
        sys.exit("DB가 없어요. 먼저  python rag/build_index.py --no-embed  를 실행해주세요.")
    con = sqlite3.connect(C.DB_FILE)
    if len(sys.argv) < 2 or sys.argv[1] == "--examples":
        for title, sql in EXAMPLES.items():
            print(f"\n■ {title}")
            show(con, sql)
    else:
        show(con, " ".join(sys.argv[1:]))


if __name__ == "__main__":
    main()
