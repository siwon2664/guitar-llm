"""질문 속 한국어 은어·한글 모델명을 영문 표기로 바꿔서 검색과 SQL에 쓴다.

  "닉존스턴 트래디셔널이랑 USA 시그 넥 두께"  →  "Nick Johnston Traditional이랑 USA Signature 넥 두께"
  "험험 스트랫 너트 폭"                        →  "HH Stratocaster 너트 폭"

사전 두 개를 읽는다.
  glossary.csv     기타 용어 사전 (용어, 다른 표기 → 검색 확장). 검색 확장이 빈 용어는 '보호'만 한다
                   (예: '슈퍼스트랫' 안의 '스트랫'을 Stratocaster로 바꾸지 않게)
  model_words.csv  한글로 부르는 모델명 단어 (한글 표기 → 영문)

맞추는 규칙
  - 띄어쓰기는 무시한다 ("세미 할로우" = "세미할로우", "닉 존스턴" = "닉존스턴")
  - 긴 표기부터 맞춘다 ("커스텀샵"이 "커스텀"보다 먼저)
  - 두 글자 이하 한글 표기는 앞이 다른 한글이 아닐 때만 ('텔레'가 '텔레비전' 안에서 안 걸리게),
    한 글자 표기('험')는 앞뒤가 모두 한글이 아닐 때만 ('경험' 안에서 안 걸리게)
  - 사전에 없는 변형은 자모 단위로 한 글자 차이까지 같은 말로 본다 (세 글자 이상만. 렐릭 ↔ 레릭)
"""
import csv
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARTICLES = r"(?:이랑|랑|이나|하고|에서|으로|중에서|중에|중|와|과|의|은|는|이|가|을|를|에|로|도|만)"


# ---------- 사전 읽기 ----------
def _split(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


@lru_cache(maxsize=1)
def entries():
    """[(표기, 영문 또는 ''), ...] 긴 표기 순"""
    out = {}
    g = HERE / "glossary.csv"
    if g.exists():
        for r in csv.DictReader(open(g, encoding="utf-8-sig")):
            exp = (r.get("검색 확장") or "").strip()
            for k in [r.get("용어", "")] + _split(r.get("다른 표기")):
                k = k.strip()
                if k and not k.startswith("~") and k not in out:
                    out[k] = exp
    m = HERE / "model_words.csv"
    if m.exists():
        for r in csv.DictReader(open(m, encoding="utf-8-sig")):
            for k in _split(r.get("한글 표기")):
                out[k] = r["영문"].strip()                       # 모델명 사전이 용어 사전보다 우선
    return sorted(out.items(), key=lambda kv: -len(kv[0].replace(" ", "")))


def _pattern(key):
    core = key.replace(" ", "")
    if re.fullmatch(r"[A-Za-z0-9\-]+", core):                   # 영문 약어 (LP, TR, IR) → 단어 경계
        return rf"(?<![A-Za-z0-9]){re.escape(core)}(?![A-Za-z0-9])"
    body = r"\s*".join(re.escape(ch) for ch in core)
    hangul = sum("가" <= ch <= "힣" for ch in core)
    if not hangul:
        return body
    end = rf"(?=$|[^가-힣]|{PARTICLES}(?:$|[^가-힣]))"         # '스트라토케스터' 앞부분만 잘라 먹지 않게
    if len(core) <= 2:
        return rf"(?<![가-힣]){body}{end}"                      # '텔레비전', '경험' 안에서 안 걸리게
    return body + end


@lru_cache(maxsize=1)
def _regex():
    ents = entries()
    pats = [f"(?P<k{i}>{_pattern(k)})" for i, (k, _) in enumerate(ents)]
    return re.compile("|".join(pats), re.I), ents


# ---------- 자모 단위 비슷한 말 ----------
CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"


def jamo(s):
    out = []
    for ch in s:
        if "가" <= ch <= "힣":
            n = ord(ch) - 0xAC00
            out += [CHO[n // 588], JUNG[(n % 588) // 28]] + ([JONG[n % 28]] if n % 28 else [])
        else:
            out.append(ch)
    return out


def _dist1(a, b):
    """편집 거리가 1 이하인가"""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:]


@lru_cache(maxsize=1)
def _fuzzy_keys():
    return [(k, e, jamo(k.replace(" ", ""))) for k, e in entries()
            if e and sum("가" <= ch <= "힣" for ch in k) >= 3]


@lru_cache(maxsize=1)
def _key_map():
    return {k.replace(" ", ""): e for k, e in entries() if sum("가" <= ch <= "힣" for ch in k) >= 2}


def _segment(word):
    """띄어쓰기 없이 붙여 쓴 말을 사전 표기 2개 이상으로 나눔. 하나라도 못 나누면 None"""
    km = _key_map()
    best = {0: []}
    for i in range(len(word)):
        if i not in best:
            continue
        for j in range(i + 2, len(word) + 1):
            k = word[i:j]
            if k in km and km[k] and (j not in best or len(best[j]) > len(best[i]) + 1):
                best[j] = best[i] + [(k, km[k])]
    parts = best.get(len(word))
    return parts if parts and len(parts) >= 2 else None


@lru_cache(maxsize=1)
def _exact_keys():
    return {k.replace(" ", "") for k, _ in entries()}


def _fuzzy(word):
    """사전에 없는 한글 단어 → 자모 한 글자 차이 표기의 영문 (없으면 None)"""
    if len(word) < 3 or word in _exact_keys():       # 사전에 그대로 있는 말은 정규식 단계에서 이미 처리됨 (보호 포함)
        return None
    jw = jamo(word)
    for k, e, jk in _fuzzy_keys():
        if _dist1(jw, jk):
            return k, e
    return None


# ---------- 바꾸기 ----------
def expand(q):
    """(바꾼 질문, 바꾼 목록 [(원래 표기, 영문)]). 바꿀 게 없으면 원래 질문 그대로"""
    rx, ents = _regex()
    found = []

    def sub(m):
        key, eng = ents[int(m.lastgroup[1:])]
        if not eng:                                            # 검색 확장이 없는 용어는 그대로 둠 (보호용)
            return m.group(0)
        found.append((m.group(0), eng))
        return f" {eng} "

    out = rx.sub(sub, q)

    # 사전에 없는 변형: 조사를 뗀 한글 단어가 자모 한 글자 차이면 바꿈
    def fuzzy_sub(m):
        word, tail = m.group(1), m.group(2) or ""
        if _key_map().get(word):                               # 뒤에 붙은 말 때문에 정규식에서 빠진 사전 표기
            found.append((word, _key_map()[word]))
            return f" {_key_map()[word]} {tail}"
        parts = _segment(word)                                 # '닉존스턴트래디셔널' → 닉존스턴 + 트래디셔널
        if parts:
            found.extend(parts)
            return " " + " ".join(e for _, e in parts) + f" {tail}"
        hit = _fuzzy(word)                                     # '스트라토케스터' → 스트라토캐스터
        if not hit:
            return m.group(0)
        found.append((word, hit[1]))
        return f" {hit[1]} {tail}"

    out = re.sub(rf"(?<![가-힣])([가-힣]{{3,}}?)({PARTICLES})?(?![가-힣])", fuzzy_sub, out)
    # 'Player 2' → 'Player II' (펜더 등은 2세대를 로마 숫자로 적음)
    out = re.sub(r"\b(Player|Professional|Ultra|Vintage|Vintera|Modified|Standard)\s*([23])(?![0-9])",
                 lambda m: f"{m.group(1)} {'II' if m.group(2) == '2' else 'III'}", out)
    out = re.sub(r"\s+", " ", out).strip()
    out = re.sub(r"(?<=[A-Za-z0-9)])\s+(" + PARTICLES + r")(?=\s|$|[?!.])", r"\1", out)   # 'Casino 의' → 'Casino의'
    return (out if found else q), found


@lru_cache(maxsize=1)
def _category_terms():
    """용어 사전에서 '모델·종류'인데 검색 확장이 없는 말 (슈퍼스트랫, 범용기) — 데이터로 특정할 수 없는 분류"""
    g = HERE / "glossary.csv"
    out = []
    if g.exists():
        for r in csv.DictReader(open(g, encoding="utf-8-sig")):
            if r.get("분류") == "모델·종류" and not (r.get("검색 확장") or "").strip():
                out += [r["용어"]] + _split(r.get("다른 표기"))
    return [k for k in out if k]


def protected_terms(q):
    qn = q.replace(" ", "")
    return [k for k in _category_terms() if k.replace(" ", "") in qn]


def note(found):
    """Qwen에게 같이 넘길 용어 풀이 한 줄"""
    if not found:
        return ""
    seen, parts = set(), []
    for k, e in found:
        if (k, e) not in seen:
            seen.add((k, e))
            parts.append(f"{k}={e}")
    return "용어: " + ", ".join(parts)


if __name__ == "__main__":
    import sys
    for q in sys.argv[1:] or ["닉존스턴 트래디셔널이랑 USA 시그 넥 두께 차이 있나요?", "스트랫 너트폭 몇임",
                              "험험 스트랫 너트 몇이야", "레릭 텔레 있어?", "슈퍼스트랫 중에 넥 제일 얇은 거"]:
        e, f = expand(q)
        print(f"{q}\n  → {e}\n  {note(f)}\n")
