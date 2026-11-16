"""
저장 상태 점검: 어떤 URL이 아직 저장 안 됐는지, 왜 그런지 추정해서 보여줌 (네트워크 요청 없음)

  python check_missing.py --brand gibson_main

- 미저장 URL 목록
- 저장 파일 중 원래 주소가 목록에 없는 것 (리다이렉트로 다른 주소가 된 경우)
- 같은 모델로 보이는 미저장 URL (색상만 다른 경우 등)
- 기타가 아닌 상품으로 보이는 저장 파일
"""
import argparse
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # crawler/
EXTS = (".html", ".htm", ".mhtml", ".mht")
CANON = re.compile(
    r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)'
    r'|<link[^>]+href=["\']([^"\']+)["\'][^>]*rel=["\']canonical'
    r'|<meta[^>]+property=["\']og:url["\'][^>]*content=["\']([^"\']+)', re.I)
NON_GUITAR = re.compile(
    r"^(Accessories|Lifestyle)\b|Capo|Pin\b|Tee\b|Crewneck|Sock|Bandana|Dress|Cutting Board|"
    r"Pennant|Gig Bag|Pickup\b|Truss Rod Cover|Backplate|Jack Plate|Control Plate|Epiphone", re.I)


def norm(u):
    return u.strip().split("#")[0].split("?")[0].rstrip("/").replace("://www.", "://").lower()


def saved_url(fp):
    if fp.suffix.lower() in (".mhtml", ".mht"):
        head = fp.read_bytes()[:4000].decode("utf-8", errors="ignore")
        m = re.search(r"^Snapshot-Content-Location:\s*(\S+)", head, re.M)
        return norm(m.group(1)) if m else None
    m = CANON.search(fp.read_text(encoding="utf-8", errors="ignore")[:200_000])
    return norm(next(g for g in m.groups() if g)) if m else None


def handle(u):
    return u.rstrip("/").rsplit("/", 1)[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    a = ap.parse_args()

    urls = [l.strip() for l in (ROOT / "urls" / f"urls_{a.brand}.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]
    want = {norm(u): u for u in urls}
    folder = ROOT / "saved_html" / a.brand
    files = [fp for fp in folder.rglob("*") if fp.suffix.lower() in EXTS
             and not any(p.endswith("_files") for p in fp.parts)]

    by_url = defaultdict(list)
    for fp in files:
        by_url[saved_url(fp)].append(fp.name)

    missing = [u for k, u in want.items() if k not in by_url]
    print(f"목록 {len(urls)}개 / 저장 파일 {len(files)}개 / 미저장 {len(missing)}개\n")

    print("== 미저장 URL ==")
    for u in missing:
        h = handle(u)
        # 같은 모델로 보이는 저장본: handle 앞부분 4단어가 같은 것
        stem = "-".join(h.split("-")[:4])
        near = [handle(k) for k in by_url if k and handle(k).startswith(stem)]
        hint = f"   ← 비슷한 저장본: {', '.join(near[:3])}" if near else ""
        print(f"  {u}{hint}")

    print("\n== 목록에 없는 주소로 저장된 파일 (리다이렉트 등) ==")
    for k, names in by_url.items():
        if k not in want:
            print(f"  {k}  ←  {names[0]}")

    print("\n== 같은 주소가 여러 파일로 저장된 경우 ==")
    for k, names in by_url.items():
        if k and len(names) > 1:
            print(f"  {k}: {names}")

    print("\n== 저장이 덜 된 것 같은 파일 (50KB 미만 → 다시 저장 필요) ==")
    for fp in files:
        if fp.stat().st_size < 50_000:
            print(f"  {fp.name}  ({fp.stat().st_size:,} bytes)  ←  {saved_url(fp)}")

    print("\n== 기타가 아닌 상품으로 보이는 파일 (파싱 때 제외 예정) ==")
    for fp in files:
        if NON_GUITAR.search(fp.stem):
            print("  ", fp.name)


if __name__ == "__main__":
    main()
