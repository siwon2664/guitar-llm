"""2단계 평가: 답변 정확도 + 지어낸 숫자 (Qwen이 켜져 있어야 함, 50문제에 10분 안팎).

1단계 질문 세트(eval/retrieval_set.jsonl)에서 브랜드를 골고루 50개를 골라
검색 → Qwen 답변까지 돌리고 자동으로 채점한다.

질문마다 판정은 다섯 가지 중 하나:
  정답             정답 값이 답에 있고, 자료에 없는 숫자도 없음
  정답+지어낸숫자  값은 맞췄지만 검색된 자료에 없는 숫자를 섞음 (단위 환산을 직접 했거나 지어냄)
  오답             검색은 맞았는데 답이 틀림          ← Qwen 문제
  잘못된 거절      검색은 맞았는데 "데이터에 없음"이라고 함 ← Qwen 문제
  검색 실패        정답 모델이 상위 5개에 없음        ← 검색 문제

정답 값 확인 방법
  1) 자동: 정답 값의 숫자(또는 영문 단어)가 답에 들어 있는지 본다.
  2) 자동으로 못 맞춘 것만 Qwen에게 "정답 값과 답이 같은 말인지" O/X로 다시 묻는다 (AI 심판).
     Maple → 메이플처럼 번역된 답을 놓치지 않기 위해서. 결과표에 어느 방식으로 판정했는지 같이 남긴다.

지어낸 숫자: 답에 나온 숫자 중 질문과 검색된 자료 어디에도 없는 숫자.
  (URL, '[자료 1]' 번호, 목록 번호, 1~3 같은 작은 정수는 제외)

사용 (rag 폴더에서, Ollama 켠 상태):
  python eval_answer.py --tag v0
  python eval_answer.py --tag 8b --model qwen3:8b     # 다른 모델과 비교
  python eval_answer.py --n 20                        # 빠르게 일부만
"""
import argparse
import csv
import json
import random
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as C
import ask
import eval_retrieval as R

HISTORY = R.EVAL_DIR / "history_answer.csv"
REFUSAL = "데이터에 없"
VERDICTS = ["정답", "정답+지어낸숫자", "오답", "잘못된 거절", "검색 실패"]

JUDGE_PROMPT = """질문에 대한 답변이 정답 값과 같은 내용을 말하는지 판정해.
- 번역이나 표기 차이(Maple = 메이플, Rosewood = 로즈우드, 25.5" = 25.5인치)는 같은 것으로 본다.
- 정답 값의 핵심 내용이 빠졌거나 다른 값을 말하면 틀린 것이다.
O 또는 X 한 글자만 답해.

[질문] {q}
[정답 값] {gold}
[답변] {answer}"""


# ---------- 숫자 뽑기 ----------
def numbers(text):
    """텍스트 속 숫자들 (float). URL·자료 번호·목록 번호는 뺀다."""
    t = re.sub(r"https?://\S+", " ", text)
    t = re.sub(r"자료\s*\d+", " ", t)
    t = re.sub(r"(?m)^\s*\d+[.)]\s", " ", t)            # "1. " 목록 번호
    out = []
    for m in re.finditer(r"(?<![\d.])\.\d+|\d+(?:[.,]\d+)?", t):   # '.850"' 같은 앞자리 0 생략도 소수로
        s = m.group().replace(",", ".") if re.fullmatch(r"\d+,\d{1,2}", m.group()) else m.group().replace(",", "")
        try:
            out.append(float(s))
        except ValueError:
            pass
    return out


def fractions(text):
    """'1 11/16"', '1-11/16' 같은 분수 인치를 소수로 (1.6875)"""
    vals = []
    for a, b, c in re.findall(r"(\d+)[\s-]+(\d+)/(\d+)", text):
        if int(c):
            vals.append(int(a) + int(b) / int(c))
    return vals


def contains(num, pool):
    return any(abs(num - p) < 1e-6 for p in pool)          # 1.650 = 1.65, 42.0 = 42


def unsupported_numbers(answer, context, question):
    pool = numbers(context) + numbers(question) + fractions(context)
    bad = []
    for n in numbers(answer):
        if n.is_integer() and n <= 3:
            continue
        if not contains(n, pool):
            bad.append(n)
    return sorted(set(bad))


# ---------- 정답 확인 ----------
STOP = {"with", "and", "the", "for", "inch", "inches", "mm", "in", "of"}


def auto_correct(gold, answer):
    g_num = [n for n in numbers(gold) if not (n.is_integer() and n <= 3)]   # "3-piece"의 3 같은 건 빼고
    a_num = numbers(answer) + fractions(answer)
    if g_num:
        found = sum(contains(n, a_num) for n in set(g_num))
        return found / len(set(g_num)) >= 0.5
    words = [w for w in re.findall(r"[a-z]{3,}", gold.lower()) if w not in STOP]
    if not words:
        return gold.strip().lower() in answer.lower()
    a = answer.lower()
    return sum(w in a for w in words) / len(words) >= 0.6


def judge(q, gold, answer, model):
    body = {"model": model, "stream": False, "think": False,
            "messages": [{"role": "user", "content": JUDGE_PROMPT.format(q=q, gold=gold, answer=answer)}],
            "options": {"temperature": 0, "num_ctx": 4096}}
    r = requests.post(f"{C.OLLAMA_HOST}/api/chat", json=body, timeout=300)
    r.raise_for_status()
    return r.json()["message"]["content"].strip().upper().startswith("O")


# ---------- 문제 고르기 ----------
def pick(items, n, seed):
    """브랜드를 돌아가며 하나씩 → 브랜드가 골고루 섞인 n개 (seed 고정이라 매번 같은 문제)"""
    rnd = random.Random(seed)
    by = defaultdict(list)
    for it in items:
        by[it["brand"]].append(it)
    for v in by.values():
        rnd.shuffle(v)
    out, brands = [], sorted(by)
    while len(out) < n and any(by.values()):
        for b in brands:
            if by[b] and len(out) < n:
                out.append(by[b].pop())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--tag", default="")
    ap.add_argument("--model", help="답변 모델 (기본은 config의 LLM_MODEL)")
    ap.add_argument("--judge-model", help="AI 심판 모델 (기본은 답변 모델과 같음)")
    ap.add_argument("--device", help="검색 임베딩 장치 (예: cuda:0)")
    a = ap.parse_args()

    if not R.SET_FILE.exists():
        sys.exit("1단계 질문 세트가 없어요. 먼저  python eval_retrieval.py  를 실행해주세요.")
    if a.model:
        C.LLM_MODEL = a.model
    judge_model = a.judge_model or C.LLM_MODEL
    if a.device:
        C.QUERY_DEVICE = a.device
    items = pick(R.load_set(), a.n, a.seed)

    print("검색 모델 불러오는 중…")
    ret = ask.Retriever()
    print(f"{len(items)}문제, 답변 {C.LLM_MODEL}, 심판 {judge_model}\n")

    results = []
    t0 = time.time()
    for i, it in enumerate(items, 1):
        hits, _ = ret.search(it["question"])
        _, fam = R.ranks(hits, it)
        context = "\n".join(d["text"] for d, *_ in hits)
        t = time.time()
        answer = ask.ask_llm(it["question"], hits)
        secs = time.time() - t

        bad = unsupported_numbers(answer, context, it["question"])
        refused = REFUSAL in answer
        how = ""
        correct = auto_correct(it["gold_value"], answer)
        if correct:
            how = "자동"
        elif not refused:
            correct = judge(it["question"], it["gold_value"], answer, judge_model)
            how = "AI심판"

        if fam is None:
            v = "검색 실패"
        elif correct:
            v = "정답+지어낸숫자" if bad else "정답"
        elif refused:
            v = "잘못된 거절"
        else:
            v = "오답"
        results.append({**it, "answer": answer, "verdict": v, "how": how, "rank_family": fam,
                        "unsupported": bad, "secs": secs})
        print(f"  {i:>2}/{len(items)} {v:<12} {secs:5.1f}초  {it['question'][:50]}")

    # ---- 집계 ----
    n = len(results)
    cnt = Counter(r["verdict"] for r in results)
    ok_ret = [r for r in results if r["verdict"] != "검색 실패"]
    acc = (cnt["정답"] + cnt["정답+지어낸숫자"]) / n
    acc_given_ret = (cnt["정답"] + cnt["정답+지어낸숫자"]) / (len(ok_ret) or 1)
    halluc = sum(bool(r["unsupported"]) for r in results) / n
    avg = sum(r["secs"] for r in results) / n
    judged = Counter(r["how"] for r in results if r["verdict"].startswith("정답"))

    lines = [f"{n}문제, 답변 {C.LLM_MODEL}, 심판 {judge_model}, TOP_K={C.TOP_K}, 평균 {avg:.1f}초/문제",
             "",
             f"  답변 정확도            {acc:6.1%}   (전체 기준)",
             f"  검색 성공 시 정확도    {acc_given_ret:6.1%}   (검색은 맞았을 때 Qwen이 맞힌 비율)",
             f"  지어낸 숫자 포함       {halluc:6.1%}   (자료에 없는 숫자가 하나라도 있는 답)",
             f"  정답 판정 방식         자동 {judged['자동']} / AI심판 {judged['AI심판']}",
             "",
             "[판정별]"]
    lines += [f"  {cnt[v]:>3}  {v}" for v in VERDICTS]
    by_field = defaultdict(list)
    for r in results:
        by_field[r["field"]].append(r["verdict"].startswith("정답"))
    lines += ["", "[항목별 정확도]"]
    lines += [f"  {sum(v)}/{len(v)}  {f}" for f, v in sorted(by_field.items(), key=lambda x: sum(x[1]) / len(x[1]))]
    report = "\n".join(lines)
    print("\n" + report)

    # ---- 저장 ----
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    run_dir = R.EVAL_DIR / "runs" / (stamp + "_answer" + (f"_{a.tag}" if a.tag else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "summary.txt").write_text(report, encoding="utf-8")
    with open(run_dir / "answers.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["판정", "판정 방식", "질문", "항목", "정답 값", "지어낸 숫자", "검색 순위(계열)", "초", "답변"])
        order = {v: i for i, v in enumerate(VERDICTS[::-1])}             # 틀린 것부터 위에
        for r in sorted(results, key=lambda r: order[r["verdict"]]):
            w.writerow([r["verdict"], r["how"], r["question"], r["field"], r["gold_value"],
                        " ".join(f"{x:g}" for x in r["unsupported"]), r["rank_family"] or "-",
                        f"{r['secs']:.1f}", r["answer"]])
    new = not HISTORY.exists()
    with open(HISTORY, "a", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["시각", "태그", "문제수", "답변 모델", "심판 모델", "TOP_K", "정확도",
                        "검색 성공 시 정확도", "지어낸 숫자", *VERDICTS, "평균 초"])
        w.writerow([stamp, a.tag, n, C.LLM_MODEL, judge_model, C.TOP_K, f"{acc:.3f}", f"{acc_given_ret:.3f}",
                    f"{halluc:.3f}", *[cnt[v] for v in VERDICTS], f"{avg:.1f}"])
    print(f"\n저장: {run_dir.relative_to(C.ROOT)}  (틀린 것부터 정렬된 answers.csv)")
    print(f"점수표: {HISTORY.relative_to(C.ROOT)}")


if __name__ == "__main__":
    main()
