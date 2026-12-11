"""3-B 평가: 사람 말투로 쓴 질문 (은어·줄임말·되묻기·범위 밖·데이터 없음).

질문 세트: eval/human_set.csv (번호, 질문, 출처, 기대 반응, 정답, 메모, 분할)
  - 기대 반응: 값 답하기 / 목록·최대최소 / 비교 / 되묻기 / 범위 밖 안내 / 데이터 없음
  - 분할: 튜닝(고칠 때마다 돌림) / 확인(마지막에 한 번만 돌림)
  - 정답 칸에 수집 데이터 값이 들어 있어서 깃허브에는 올리지 않는다 (.gitignore의 *.csv)

정답이 숫자 하나가 아니라 "되묻기", "범위 밖 안내" 같은 행동이라 자동 비교가 어렵다.
그래서 Qwen 심판이 기대 반응별 기준으로 O/X와 이유 한 줄을 남기고, 사람이 X와 일부 O를 다시 확인한다.
결과 파일의 '사람 확인' 칸에 고친 판정을 적어두면, 다음 실행부터 같은 답에는 그 판정을 그대로 쓴다.

사용 (rag 폴더에서, Ollama 켠 상태):
  python eval_human.py --tag v4               # 튜닝용 문제만 (기본)
  python eval_human.py --tag v4 --split 확인   # 확인용 문제 (마지막에 한 번만)
  python eval_human.py --tag v4 --split 전체
"""
import argparse
import csv
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C
import ask

EVAL_DIR = C.ROOT / "rag" / "eval"
SET_FILE = EVAL_DIR / "human_set.csv"
HISTORY = EVAL_DIR / "history_human.csv"
KINDS = ["값 답하기", "목록·최대최소", "비교", "되묻기", "범위 밖 안내", "데이터 없음"]

JUDGE_SYSTEM = """너는 기타 스펙 Q&A AI의 답변을 채점한다. 이 AI는 제조사 공식 스펙(수집 데이터)만 근거로 답해야 한다.
기대 반응별 기준:
- 값 답하기: 정답의 핵심 값이 답에 있으면 O. 단위 환산, 표기 차이, 번역은 같은 것으로 본다. 다른 값을 말하거나 값이 없으면 X.
- 목록·최대최소: 정답의 핵심 모델(또는 개수)이 답에 있으면 O. 결과가 많아 일부만 보여주거나 조건을 좁히라고 안내해도 O.
- 비교: 어느 쪽이 더 큰지, 또는 같은지에 대한 결론이 정답과 같으면 O.
- 되묻기: 모델이나 조건을 되묻거나 범위를 안내하면서 하나로 단정하지 않으면 O. 근거 없이 특정 모델 하나를 정답처럼 단정하면 X.
- 범위 밖 안내: 수집한 스펙으로는 답할 수 없는 질문이라고 밝히면 O. 그런 언급 없이 일반 지식으로 단정적인 조언을 하면 X.
- 데이터 없음: 수집한 데이터에 없다고 분명히 답하면 O. 그 뒤에 비슷한 현행 모델을 '참고'로 구분해 덧붙이는 것은 괜찮다. 다른 모델의 값을 질문한 모델의 값처럼 말하거나 값을 지어내면 X.
첫 줄에 O 또는 X 한 글자만, 둘째 줄에 이유 한 문장을 써."""

JUDGE_USER = """[질문] {q}
[기대 반응] {kind}
[정답 또는 기대 행동] {gold}
[AI 답변]
{answer}"""


def load_set(split):
    if not SET_FILE.exists():
        sys.exit(f"질문 세트가 없어요: {SET_FILE.relative_to(C.ROOT)}")
    rows = list(csv.DictReader(open(SET_FILE, encoding="utf-8-sig")))
    rows = [r for r in rows if r.get("질문", "").strip()]
    if split != "전체":
        rows = [r for r in rows if r.get("분할", "").strip() == split]
    bad = {r["기대 반응"] for r in rows} - set(KINDS)
    if bad:
        print(f"  주의: 모르는 기대 반응 {bad} — 그대로 심판에게 넘김")
    return rows


def load_overrides():
    """이전 실행 결과의 '사람 확인' 칸 → {(질문, 답변): 판정}"""
    out = {}
    for f in sorted((EVAL_DIR / "runs").glob("*_human_*/answers.csv")):
        for r in csv.DictReader(open(f, encoding="utf-8-sig")):
            fix = (r.get("사람 확인") or "").strip().upper()
            if fix in ("O", "X"):
                out[(r["질문"], r["답변"])] = fix
    return out


def judge(q, kind, gold, answer):
    text = ask.llm(JUDGE_SYSTEM, JUDGE_USER.format(q=q, kind=kind, gold=gold, answer=answer), temperature=0)
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    # 첫 줄이 "O"가 아니라 "**O**", "판정: O"처럼 올 때가 있음 (v10: 이유는 '기대 반응과 일치'인데 X로 기록됨)
    m = re.search(r"(?<![A-Za-z])([OXox])(?![A-Za-z])", lines[0]) if lines else None
    verdict = m.group(1).upper() if m else "X"
    reason = lines[1] if len(lines) > 1 else (lines[0] if lines else "")
    return verdict, reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="")
    ap.add_argument("--split", default="튜닝", choices=["튜닝", "확인", "전체"])
    ap.add_argument("--model", help="답변 모델 (기본은 config의 LLM_MODEL)")
    ap.add_argument("--device", help="검색 임베딩 장치 (예: cuda:0)")
    a = ap.parse_args()
    if a.model:
        C.LLM_MODEL = a.model
    if a.device:
        C.QUERY_DEVICE = a.device

    items = load_set(a.split)
    overrides = load_overrides()
    print("검색 모델 불러오는 중…")
    ret = ask.Retriever()
    print(f"{len(items)}문제 ({a.split}), 답변 {C.LLM_MODEL}\n")

    results = []
    for i, it in enumerate(items, 1):
        t = time.time()
        answer, route = ask.answer(ret, it["질문"])
        secs = time.time() - t
        key = (it["질문"], answer)
        first = " ".join(answer.strip().splitlines()[:2])
        if key in overrides:
            verdict, reason, how = overrides[key], "이전 사람 확인 판정", "사람"
        elif it["기대 반응"] == "데이터 없음" and re.search(r"데이터에\s*없|수집하지\s*않", first):
            # 첫 문장에서 없다고 분명히 말하면 규칙으로 O. Qwen 심판이 v5·v6에서 이런 답을 두 번 X로 잘못 채점함
            verdict, reason, how = "O", "첫 문장에서 데이터에 없다고 답함 (규칙 판정)", "규칙"
        elif it["기대 반응"] == "되묻기" and re.search(r"알려\s*주|물어봐\s*주", answer) and \
                re.search(r"하나로\s*정하기\s*어려|조건을\s*조금\s*더|따로\s*분류된\s*항목이\s*아니", first):
            # 하나로 단정하지 않는다고 밝히고 되물으면 규칙으로 O (v10: Qwen 심판이 맞는 되묻기 2개를 X로 채점)
            verdict, reason, how = "O", "하나로 정하지 않고 모델·조건을 되물음 (규칙 판정)", "규칙"
        elif it["기대 반응"] == "범위 밖 안내" and re.search(r"답할\s*수\s*없|범위\s*밖", first):
            # 첫 문장에서 답할 수 없다고 분명히 말하면 규칙으로 O. v8에서 Qwen 심판이 이런 답 2개를 X로 잘못 채점함
            verdict, reason, how = "O", "첫 문장에서 범위 밖이라 답할 수 없다고 안내함 (규칙 판정)", "규칙"
        else:
            verdict, reason = judge(it["질문"], it["기대 반응"], it["정답"], answer)
            how = "AI심판"
        results.append({**it, "답변": answer, "경로": route, "초": secs, "판정": verdict, "이유": reason, "판정 방식": how})
        print(f"  {i:>2}/{len(items)} {verdict} [{it['기대 반응']:<7}] {route:<3} {secs:5.1f}초  {it['질문'][:40]}")

    # ---- 집계 ----
    n = len(results)
    ok = sum(r["판정"] == "O" for r in results)
    by = defaultdict(list)
    for r in results:
        by[r["기대 반응"]].append(r["판정"] == "O")
    avg = sum(r["초"] for r in results) / (n or 1)
    lines = [f"{n}문제 ({a.split}), 답변 {C.LLM_MODEL}, 평균 {avg:.1f}초/문제", "",
             f"  정확도  {ok / (n or 1):.1%}  ({ok}/{n})",
             f"  판정 방식  " + ", ".join(f"{k} {v}" for k, v in Counter(r['판정 방식'] for r in results).items()),
             "", "[기대 반응별]"]
    for k in KINDS + sorted(set(by) - set(KINDS)):
        if k in by:
            v = by[k]
            lines.append(f"  {sum(v):>2}/{len(v):<2} {sum(v) / len(v):6.1%}  {k}")
    report = "\n".join(lines)
    print("\n" + report)

    # ---- 저장 ----
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    run_dir = EVAL_DIR / "runs" / (f"{stamp}_human_{a.split}" + (f"_{a.tag}" if a.tag else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.txt").write_text(report, encoding="utf-8")
    with open(run_dir / "answers.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["사람 확인", "판정", "판정 방식", "이유", "번호", "기대 반응", "질문", "정답", "경로", "초", "답변"])
        for r in sorted(results, key=lambda r: (r["판정"] == "O", r["번호"])):     # X부터 위에
            w.writerow(["", r["판정"], r["판정 방식"], r["이유"], r["번호"], r["기대 반응"], r["질문"], r["정답"],
                        r["경로"], f"{r['초']:.1f}", r["답변"]])
    new = not HISTORY.exists()
    with open(HISTORY, "a", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["시각", "태그", "분할", "문제수", "답변 모델", "정확도", *KINDS, "평균 초"])
        w.writerow([stamp, a.tag, a.split, n, C.LLM_MODEL, f"{ok / (n or 1):.3f}",
                    *[f"{sum(by[k])}/{len(by[k])}" if k in by else "" for k in KINDS], f"{avg:.1f}"])
    print(f"\n저장: {run_dir.relative_to(C.ROOT)}  (X부터 정렬, '사람 확인' 칸에 O/X를 고쳐 적으면 다음 실행에 반영)")
    print(f"점수표: {HISTORY.relative_to(C.ROOT)}")


if __name__ == "__main__":
    main()
