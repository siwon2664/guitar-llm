"""
저장할 제품 페이지를 내 브라우저에 열고 저장까지 도와주는 도우미

- urls_<brand>.txt의 URL을 기본 브라우저 탭으로 연다
- 수동 모드: 각 탭에서 직접 Ctrl+S → "웹페이지, 단일 파일"(.mhtml) → saved_html/<brand>/ 에 저장
  ("웹페이지, HTML만"으로 저장한 .html 도 그대로 인식함)
- 자동 모드(--auto): 탭 하나 열고 → 로딩 대기 → Ctrl+S → Enter → 저장 확인 → Ctrl+W 를 반복
- 이미 저장한 페이지(HTML 안의 canonical 주소로 판단)는 건너뛴다
- 끝나면: python tools/open_batch.py --brand <brand> --to-html   (.mhtml 안의 HTML을 .html로 뽑음)
         python spec_crawler.py --brand <brand> parse-html saved_html/<brand>

자동 모드 쓰기 전에 꼭:
  1) 한 페이지는 손으로 Ctrl+S 해서 "웹페이지, 단일 파일" + saved_html/<brand>/ 폴더로 저장해둘 것
     (브라우저가 마지막 형식·폴더를 기억해서, 그 뒤로는 Enter만 치면 같은 곳에 저장됨)
  2) pip install pyautogui
  3) 실행 중엔 키보드/마우스 건드리지 말기. 급하게 멈추려면 마우스를 화면 왼쪽 위 구석으로 → 중단됨

사용:
  python tools/open_batch.py --brand prs              # 수동, 10개씩
  python tools/open_batch.py --brand prs --batch 5
  python tools/open_batch.py --brand prs --auto       # 자동 Ctrl+S / Enter / Ctrl+W
  python tools/open_batch.py --brand prs --auto --load-wait 8 --save-timeout 20
  python tools/open_batch.py --brand prs --auto --batch 0   # 끝까지 안 멈추고
  python tools/open_batch.py --brand charvel,jackson,gretsch --auto --batch 0
      # 여러 브랜드 한 번에. 크롬 저장 폴더는 saved_html\\_inbox 로 한 번만 맞추면
      # 저장된 파일을 코드가 알아서 saved_html\\<브랜드>\\ 로 옮김
  python tools/open_batch.py --brand prs --status     # 진행 상황만 보기
  python tools/open_batch.py --brand prs --to-html    # .mhtml → .html 변환 (파싱 전에)
"""

import argparse
import email
import email.policy
import re
import time
import webbrowser
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]   # crawler/
SAVED = ROOT / "saved_html"
CANON = re.compile(
    r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)'
    r'|<link[^>]+href=["\']([^"\']+)["\'][^>]*rel=["\']canonical'
    r'|<meta[^>]+property=["\']og:url["\'][^>]*content=["\']([^"\']+)',
    re.I)


def norm(u):
    # %E2%84%A2 같은 인코딩과 ® 같은 문자를 같은 주소로 보도록 unquote
    return unquote(u.strip()).split("#")[0].split("?")[0].rstrip("/").replace("://www.", "://").lower()


def load_urls(brand):
    f = ROOT / "urls" / f"urls_{brand}.txt"
    if not f.exists():
        raise SystemExit(f"{f.name}가 없어.")
    return [u.strip() for u in f.read_text(encoding="utf-8").splitlines()
            if u.strip() and not u.startswith("#")]


HTML_EXT = {".htm", ".html"}
MHTML_EXT = {".mhtml", ".mht"}
SNAPSHOT = re.compile(r"^Snapshot-Content-Location:\s*(\S+)", re.I | re.M)


def html_files(base):
    """base 아래 저장 파일 목록 (.html/.htm/.mhtml/.mht, _files 폴더는 제외)"""
    if not base.exists():
        return []
    return [fp for fp in base.rglob("*")
            if fp.is_file()
            and fp.suffix.lower() in HTML_EXT | MHTML_EXT
            and not any(p.endswith("_files") for p in fp.parts)]


def mhtml_to_html(fp):
    """.mhtml 안에서 첫 번째 text/html 부분을 디코딩해서 문자열로 돌려줌"""
    msg = email.message_from_bytes(fp.read_bytes(), policy=email.policy.compat32)
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            data = part.get_payload(decode=True) or b""
            cs = part.get_content_charset() or "utf-8"
            try:
                return data.decode(cs, errors="ignore")
            except LookupError:
                return data.decode("utf-8", errors="ignore")
    return ""


def read_canon(fp):
    if fp.suffix.lower() in MHTML_EXT:
        # 크롬 MHTML 맨 위 헤더에 원래 주소가 적혀 있음
        with fp.open("rb") as f:
            head = f.read(64_000).decode("utf-8", errors="ignore")
        m = SNAPSHOT.search(head)
        if m:
            return norm(m.group(1))
        head = mhtml_to_html(fp)[:200_000]
    else:
        head = fp.read_text(encoding="utf-8", errors="ignore")[:200_000]
    m = CANON.search(head)
    return norm(next(g for g in m.groups() if g)) if m else None


def convert_mhtml(target):
    """target 아래 .mhtml 을 같은 이름의 .html 로 뽑아냄 (이미 있으면 건너뜀)"""
    n = 0
    for fp in html_files(target):
        if fp.suffix.lower() not in MHTML_EXT:
            continue
        out = fp.with_suffix(".html")
        if out.exists():
            continue
        html = mhtml_to_html(fp)
        if not html:
            print("   HTML 부분 없음:", fp.name)
            continue
        out.write_text(html, encoding="utf-8")
        n += 1
    print(f".mhtml → .html 변환 {n}개 ({target})")


def saved_urls():
    """saved_html 아래 모든 HTML에서 원래 주소를 읽음"""
    done = set()
    for fp in html_files(ROOT / "saved_html"):
        c = read_canon(fp)
        if c:
            done.add(c)
    return done


# ---------------------------------------------------------------- 수동 모드
def run_manual(todo, batch_size):
    print("\n각 탭에서 페이지가 다 뜬 뒤 Ctrl+S → 형식 '웹페이지, 단일 파일' → 위 폴더에 저장해줘.")
    print("Cloudflare 확인 화면이면 통과될 때까지 기다렸다가 저장해.\n")

    i = 0
    while i < len(todo):
        batch = todo[i:i + batch_size]
        print(f"[{i + 1}~{i + len(batch)} / {len(todo)}] 탭 {len(batch)}개 여는 중")
        for u in batch:
            print("   ", u)
            webbrowser.open_new_tab(u)
            time.sleep(1.5)          # 한꺼번에 몰아서 열지 않음
        ans = input("\n저장 다 했으면 Enter, 그만하려면 q: ").strip().lower()

        now = saved_urls()
        missed = [u for u in batch if norm(u) not in now]
        print(f"  → 이번 묶음 {len(batch) - len(missed)}/{len(batch)}개 저장 확인")
        for u in missed:
            print("     아직 없음:", u)
        if ans == "q":
            break
        i += batch_size


# ---------------------------------------------------------------- 자동 모드
def wait_for_new_file(target, before, timeout):
    """target 폴더에 새 저장 파일이 생기고 크기가 멈출 때까지 기다림 (timeout 엄수).
    새 파일 Path 또는 None"""
    end = time.time() + timeout
    fp, last = None, -1
    while time.time() < end:
        if fp is None:
            new = [f for f in html_files(target) if f not in before]
            if new:
                fp = max(new, key=lambda p: p.stat().st_mtime)
        if fp is not None:
            try:
                size = fp.stat().st_size
            except FileNotFoundError:
                fp, last = None, -1
                continue
            if size == last and size > 0:
                return fp
            last = size
        time.sleep(0.2)
    return fp          # 시간 다 됐어도 파일이 생겼으면 그걸 돌려줌


def move_to_brand(fp, brand):
    """저장된 파일을 saved_html/<brand>/ 로 옮김 (이미 거기 있으면 그대로)"""
    dest_dir = SAVED / brand
    dest_dir.mkdir(parents=True, exist_ok=True)
    if fp.parent == dest_dir:
        return fp
    dest = dest_dir / fp.name
    k = 2
    while dest.exists():
        dest = dest_dir / f"{fp.stem} ({k}){fp.suffix}"
        k += 1
    for _ in range(10):                      # 크롬이 아직 잡고 있으면 잠깐 기다렸다 재시도
        try:
            fp.replace(dest)
            return dest
        except PermissionError:
            time.sleep(0.3)
    print(f"   ! 옮기기 실패, 그대로 둠: {fp}")
    return fp


def run_auto(todo, load_wait, dialog_wait, save_timeout, after_save, close_wait, batch_size):
    """todo: [(brand, url), ...]  — 크롬이 saved_html 아래 어디에 저장하든 새 파일을 찾아 브랜드 폴더로 옮김"""
    try:
        import pyautogui
    except ImportError:
        raise SystemExit("자동 모드는 pyautogui가 필요해 → pip install pyautogui")

    pyautogui.FAILSAFE = True    # 마우스를 왼쪽 위 구석으로 옮기면 즉시 중단
    pyautogui.PAUSE = 0.05

    print("\n[자동 모드] 탭 열기 → Ctrl+S → Enter → 저장 확인 → 브랜드 폴더로 이동 → Ctrl+W 반복")
    print(f"  · 크롬 저장 폴더는 {SAVED} 아래 아무 폴더면 됨 (예: saved_html\\_inbox)")
    print("  · 형식은 '웹페이지, 단일 파일' (먼저 한 번 손으로 맞춰둘 것)")
    print("  · 멈추려면 마우스를 화면 왼쪽 위 구석으로, 또는 이 창에서 Ctrl+C")
    input("준비됐으면 Enter (5초 뒤 시작, 그동안 브라우저 창을 앞에 둬): ")
    time.sleep(5)

    ok, fail = 0, []
    try:
        for n, (brand, u) in enumerate(todo, 1):
            t0 = time.time()
            print(f"[{n}/{len(todo)}] ({brand}) {u}")
            before = set(html_files(SAVED))

            webbrowser.open_new_tab(u)
            time.sleep(load_wait)                 # 페이지 로딩(+Cloudflare) 대기

            pyautogui.hotkey("ctrl", "s")
            time.sleep(dialog_wait)               # 저장 대화상자 뜰 때까지
            pyautogui.press("enter")

            fp = wait_for_new_file(SAVED, before, save_timeout)
            if fp is None:
                print("   ✗ 저장 확인 안 됨 (Cloudflare/로딩 지연/덮어쓰기 확인창?)")
                fail.append((brand, u))
                # 덮어쓰기 확인창 같은 게 떠 있으면 닫고 넘어감
                pyautogui.press("esc")
                time.sleep(0.2)

            time.sleep(after_save)                # 저장 끝나고 탭 닫기 전 여유
            pyautogui.hotkey("ctrl", "w")         # 탭 닫기

            if fp is not None:
                fp = move_to_brand(fp, brand)
                c = read_canon(fp)
                mark = "" if c == norm(u) else f"  (canonical: {c})"
                print(f"   ✓ {brand}\\{fp.name}{mark}")
                ok += 1

            time.sleep(close_wait)
            print(f"   ({time.time() - t0:.1f}초)")

            if batch_size and n % batch_size == 0 and n < len(todo):
                ans = input(f"\n{n}개 처리. 계속하려면 Enter, 그만하려면 q: ").strip().lower()
                if ans == "q":
                    break
                print("5초 뒤 재개, 브라우저 창을 앞에 둬")
                time.sleep(5)
    except (KeyboardInterrupt, pyautogui.FailSafeException):
        print("\n중단됨.")

    print(f"\n자동 저장 성공 {ok}개, 실패 {len(fail)}개")
    for b, u in fail:
        print(f"   실패: ({b}) {u}")
    if fail:
        print("실패한 건 다시 같은 명령으로 돌리면 빠진 것만 다시 해.")


def sweep_untracked(brands):
    """예전 실행에서 _inbox 등에 남은 파일을 canonical 주소로 브랜드를 찾아 옮김"""
    owner = {}
    for b in brands:
        for u in load_urls(b):
            owner[norm(u)] = b
    moved = 0
    for fp in html_files(SAVED):
        if fp.parent.parent != SAVED or fp.parent.name in owner.values():
            continue
        b = owner.get(read_canon(fp) or "")
        if b:
            move_to_brand(fp, b)
            moved += 1
    if moved:
        print(f"남아 있던 파일 {moved}개를 브랜드 폴더로 옮김")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="저장할 페이지를 브라우저 탭으로 나눠 열기")
    ap.add_argument("--brand", required=True,
                    help="브랜드 이름. 여러 개면 쉼표로: charvel,musicman,jackson")
    ap.add_argument("--batch", type=int, default=10,
                    help="수동: 한 번에 열 탭 수 / 자동: 이 개수마다 잠깐 멈춤 (기본 10, 0이면 안 멈춤)")
    ap.add_argument("--status", action="store_true", help="진행 상황만 출력")
    ap.add_argument("--auto", action="store_true", help="Ctrl+S → Enter → Ctrl+W 자동 반복")
    ap.add_argument("--load-wait", type=float, default=1.0, help="자동: 페이지 로딩 대기 초 (기본 1)")
    ap.add_argument("--dialog-wait", type=float, default=0.7, help="자동: 저장창 뜨기 대기 초 (기본 0.7)")
    ap.add_argument("--save-timeout", type=float, default=1.8, help="자동: 저장 파일 생길 때까지 최대 대기 초 (기본 1.8)")
    ap.add_argument("--after-save", type=float, default=0.5, help="자동: 저장 확인 후 탭 닫기 전 대기 초 (기본 0.5)")
    ap.add_argument("--close-wait", type=float, default=0.5, help="자동: 탭 닫은 뒤 다음 탭 열기 전 대기 초 (기본 0.5)")
    ap.add_argument("--to-html", action="store_true", help=".mhtml 을 파싱용 .html 로 변환만 하고 끝")
    args = ap.parse_args()

    brands = [b.strip() for b in args.brand.split(",") if b.strip()]
    for b in brands:
        (SAVED / b).mkdir(parents=True, exist_ok=True)
    (SAVED / "_inbox").mkdir(parents=True, exist_ok=True)

    if args.to_html:
        for b in brands:
            convert_mhtml(SAVED / b)
        return

    sweep_untracked(brands)
    done = saved_urls()
    todo, total = [], 0
    for b in brands:
        urls = load_urls(b)
        left = [u for u in urls if norm(u) not in done]
        total += len(urls)
        todo += [(b, u) for u in left]
        print(f"  {b:12s} 전체 {len(urls):4d}  완료 {len(urls) - len(left):4d}  남음 {len(left):4d}")
    print(f"합계 전체 {total}개, 남은 것 {len(todo)}개  (저장 위치: {SAVED}\\<브랜드>)")

    if args.status or not todo:
        if not todo:
            print(f"다 됐어! → python tools/open_batch.py --brand {args.brand} --to-html")
        return

    if args.auto:
        run_auto(todo, args.load_wait, args.dialog_wait, args.save_timeout,
                 args.after_save, args.close_wait, args.batch)
    else:
        for b in brands:
            part = [u for bb, u in todo if bb == b]
            if part:
                print(f"\n=== {b} → 저장 폴더: {SAVED / b}")
                run_manual(part, args.batch)

    done = saved_urls()
    left = sum(1 for b in brands for u in load_urls(b) if norm(u) not in done)
    print(f"\n남은 것 {left}개. 다음에 같은 명령으로 이어서 하면 돼.")
    print(f"변환: python tools/open_batch.py --brand {args.brand} --to-html")
    for b in brands:
        print(f"파싱: python spec_crawler.py --brand {b} parse-html saved_html\\{b}")


if __name__ == "__main__":
    main()
