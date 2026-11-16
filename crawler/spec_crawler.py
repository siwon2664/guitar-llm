"""
기타 제조사 공식 사이트 스펙 수집기 (개인 학습용) — 지원 브랜드: fender, gibson

모드
  discover   : sitemap에서 기타 제품 URL 목록을 만들어 urls_<brand>.txt로 저장
  crawl      : urls_<brand>.txt의 URL을 천천히 받아 스펙을 CSV로 저장
  parse-html : 브라우저로 직접 저장한 HTML 파일들을 파싱해서 CSV로 저장

원칙
  - robots.txt에서 막힌 경로는 요청하지 않는다
  - 요청 사이에 DELAY_SEC(+랜덤) 만큼 쉰다
  - 봇 차단(Cloudflare 챌린지 등)을 만나면 우회하지 않고 즉시 멈춘다
  - 스펙 표의 "항목: 값"만 저장하고 설명글/이미지는 저장하지 않는다
"""

import argparse
import csv
import datetime as dt
import hashlib
import json
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

USER_AGENT = "guitar-llm-personal-research/0.1 (non-commercial study project)"
DELAY_SEC = 6.0          # 요청 간 최소 대기(초)
JITTER_SEC = 3.0         # 추가 랜덤 대기(초)
TIMEOUT = 20
MAX_PAGES_DEFAULT = 50   # 한 번 실행에 받을 최대 페이지 수
MAX_RETRY_429 = 2        # 429를 받았을 때 Retry-After만큼 기다렸다 다시 시도하는 횟수
MAX_RETRY_AFTER = 300    # Retry-After가 이보다 길면(초) 기다리지 않고 멈춤

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"

FIELDS = ["brand", "series", "model", "model_number", "category", "field",
          "value_raw", "value_mm", "source_type", "source_url", "accessed"]

LOCALE_PREFIX = re.compile(r"^/[a-z]{2}(-[a-z]{2})?/")

# ---------------------------------------------------------------- 브랜드 설정

BRANDS = {
    "fender": {
        "name": "Fender",
        "base": "https://intl.fender.com",     # Shopify 국제 스토어
        "url_keywords": [
            "stratocaster", "telecaster", "jazzmaster", "jaguar", "mustang",
            "nocaster", "esquire", "jazz-bass", "precision-bass", "p-bass",
            "toronado", "starcaster", "meteora", "duo-sonic", "electric-guitar",
        ],
        "url_exclude": [
            "strap", "strings", "pick", "picks", "cable", "case", "gig-bag",
            "shirt", "t-shirt", "hoodie", "hat", "mug", "poster", "amp", "left-handed",
        ],
        "other_brands": [],
        "model_re": r"Model\s*#?\s*:?\s*(\d{10})",
        "url_model_re": r"/(\d{10})(?:\.html)?(?:[/?#]|$)",
        "spec_css": ".product-specs-wrap",   # intl.fender.com 상품 페이지의 Specs 영역
    },
    "gibson": {
        "name": "Gibson",
        "base": "https://www.gibson.com",
        "url_keywords": [
            "les-paul", "sg",
            "es-335", "es-339", "es-345", "es-355", "es-125", "es-175", "es-330",
            "explorer", "flying-v", "firebird", "melody-maker", "theodore", "victory",
            "j-45", "j-35", "j-200", "sj-200", "hummingbird", "dove", "l-00",
            "songwriter", "southern-jumbo", "thunderbird", "non-reverse",
        ],
        "url_exclude": [
            "strap", "strings", "pick", "picks", "cable", "case", "gig-bag", "tee",
            "left-handed", "lefty",
            "shirt", "hoodie", "hat", "mug", "poster", "amp", "falcon",
            "pickup", "knob", "ornament", "polish", "gift-card", "book",
            "vinyl", "print", "humbucker", "toggle",
            "onesie", "snapback", "beanie", "sticker", "sweatshirt", "jacket", "socks",
            "patch", "keychain", "wallet", "leather", "stand", "hanger", "cloth",
            "axe-heaven", "mini-guitar", "1-4-scale", "model-kit", "puzzle", "lego",
            "softcase", "blanket", "towel", "rug", "pillow", "candle", "shirt", "hoodie",
            "t-shirt", "cap", "mini", "replica", "ornament", "decal", "tin", "glass",
        ],
        # Gibson 사이트에서 같이 파는 다른 브랜드 (handle 앞부분 기준)
        "other_brands": ["epiphone", "kramer", "steinberger", "mesa", "krk", "maestro"],
        "no_dedupe": ["certified-vintage"],
        # crawl 순서: 일반 라인업 → 커스텀숍 → 빈티지 실물 → MOD(한정 마감)
        "priority": ["gibson-custom", "certified-vintage", "mod-collection"],
        "model_re": r"Model\s*:?\s*([A-Z0-9]{8,14})\b",
        "url_model_re": None,
        # 이 영역 안에서만 스펙을 읽음 (가격·리뷰 등 잡음 제외)
        "spec_css": "[class*=specifications-content]",
    },
    "epiphone": {
        "name": "Epiphone",
        "base": "https://www.gibson.com",      # epiphone.com → gibson.com/products/epiphone-* 로 이전됨, Gibson과 같은 페이지 템플릿
        "url_keywords": [],
        "url_handle_prefix": "epiphone-",      # Gibson sitemap에서 이 접두사 제품만
        "url_exclude": [
            "left-handed", "lefty", "tomerge1", "tomerge2", "tomerge3",
            "strap", "strings", "pick", "picks", "cable", "tee", "t", "shirt", "hoodie", "hat",
            "stool", "flag", "capo", "patch", "pennant", "trucker", "sign", "mandobird", "sticker", "poster", "mug", "book", "gift-card", "stand", "polish", "cloth", "pickup", "toggle", "switch", "knob", "probucker",
            "amp", "multi-effects", "accessory", "accessories", "kit",
            "banjo", "mandolin", "f-5", "f-5g", "dobro", "ukulele",
        ],
        # 케이스·긱백 단품 (기타 포함 패키지 'incl-hard-case'는 남김)
        "url_exclude_re": r"(^epiphone-epiphone-)|(-(hard|epilite|hardshell)?-?case(-black)?$)|(-gig-bag$)|(^epiphone-gig-bag-)",
        "other_brands": [],
        "model_re": r"Model\s*:?\s*([A-Z0-9]{8,14})\b",
        "url_model_re": None,
        "spec_css": "[class*=specifications-content]",
    },
    # FMIC(펜더 계열) 사이트 공통 템플릿: <tr id="product-spec-..."><th class=spec-name/><td class=spec-value/>
    "charvel": {
        "name": "Charvel", "base": "https://www.charvel.com",
        "url_keywords": [], "url_exclude": [], "other_brands": [],
        "model_re": r"(?!)", "url_model_re": r"/(\d{10})(?:[/?#]|$)",
        "spec_css": "table:has(th.spec-name)",
    },
    "gretsch": {
        "name": "Gretsch", "base": "https://www.gretschguitars.com",
        "url_keywords": [], "url_exclude": [], "other_brands": [],
        "model_re": r"(?!)", "url_model_re": r"/(\d{10})(?:[/?#]|$)",
        "spec_css": "table:has(th.spec-name)",
    },
    # Shopify: <div class=product-specs-props><h4/><p/></div>
    "jackson": {
        "name": "Jackson", "base": "https://www.jacksonguitars.com",
        "url_keywords": [], "url_exclude": [], "other_brands": [],
        "model_re": r"(?!)", "url_model_re": r"/products/([^/?#]+)",
        "spec_css": ".product-specs-lists",
    },
    "musicman": {
        "name": "Ernie Ball Music Man", "base": "https://www.music-man.com",
        "url_keywords": [], "url_exclude": [], "other_brands": [],
        "model_re": r"(?!)", "url_model_re": r"/instruments/(?:guitars|basses)/([^/?#]+)",
        "spec_css": "table.mm-instrument__spec-table",
        "aliases": {"neck_radius": "fingerboard_radius", "neck_width": "nut_width", "neck_attachment": "neck_joint",
                    "fret_markers": "position_inlays", "body_colors": "color", "pickups": "pickup_configuration",
                    "body_bindings": "body_binding", "left_handed": ""},
    },
    # NetSuite: <div class=pdp_underscore><div class=product-fields-title/><div class=product-field-text/></div>
    "schecter": {
        "name": "Schecter", "base": "https://www.schecterguitars.com",
        "url_keywords": [], "url_exclude": [], "other_brands": [],
        "model_re": r"(?!)", "url_model_re": r"schecterguitars\.com/([^/?#]+)",
        "spec_css": ".product-fields",
        "pair_css": (".pdp_underscore", ".product-fields-title", ".product-field-text"),
        "aliases": {"scale": "scale_length", "fretboard_material": "fingerboard_material", "item_number": "model_number",
                    "guitar_color_shown": "color", "guitar_colors": "colors", "dexterity": "orientation",
                    "construction": "neck_joint", "top_material": "body_top", "knobs": "control_knobs",
                    "side_dot_markers": "side_dots", "hardware_color": "hardware_finish", "thickness": "neck_thickness"},
    },
    "prs": {
        "name": "PRS",
        "base": "https://prsguitars.com",
        # PRS는 URL 경로로 기타 제품 페이지를 구분 (/electrics/model/custom_24_2022 등)
        "url_path_re": r"^/(electrics|acoustics|basses)/model/[a-z0-9_]+/?$",
        "url_keywords": [],
        "url_exclude": [],
        "other_brands": [],
        "model_re": r"(?!)",                       # 페이지에 모델 번호 없음
        "url_model_re": r"/model/([a-z0-9_]+)",   # URL slug를 모델 ID로 사용
        "year_from_slug": True,                   # custom_24_2022 → 2022년식
        "spec_css": "div.break-inside-avoid table",   # 스펙 표만 (색상 선택 등 UI 제외)
    },
    "suhr": {
        "name": "Suhr",
        "base": "https://www.suhr.com",
        # WordPress. 기타는 쇼핑몰 상품이 아니라 /instruments/<slug>/ 페이지 (단종: /product-archive/archived-instruments/)
        "url_path_re": r"^/(instruments|product-archive/archived-instruments)/[a-z0-9-]+/?$",
        "url_keywords": [],
        "url_exclude": [],
        "other_brands": [],
        "model_re": r"(?!)",                                   # 모델 번호 없음
        "url_model_re": r"/(?:instruments|archived-instruments)/([a-z0-9-]+)",   # slug를 ID로
        "spec_css": "table.tablepress",                        # 3열 스펙 표 (섹션 | 라벨 | 값)
        "name_from_title": True,                               # h1이 광고 문구라 <title> 'Classic S | Suhr.com' 사용
        "split_nut": True,                                     # 'Nut: 1.650" Tusq' → 너트 폭 + 재질
        "aliases": {"color": "hardware_finish"},               # 표의 Color는 HARDWARE 섹션 아래 = 하드웨어 색
    },
    "taylor": {
        "name": "Taylor",
        "base": "https://www.taylorguitars.com",
        "url_path_re": r"^/guitars/(acoustic|electric)/[a-z0-9-]+/?$",
        "url_keywords": [], "url_exclude": [], "other_brands": [],
        "model_re": r"(?!)",
        "url_model_re": r"/guitars/(?:acoustic|electric)/([a-z0-9-]+)",
        "spec_css": "div.spec-info",                           # <div class=stat-group><span.label/><span.value/>
        "name_from_title": True,
    },
}

BRAND = None
BASE = RAW_DIR = URLS_FILE = OUT_CSV = None


def set_brand(key):
    global BRAND, BASE, RAW_DIR, URLS_FILE, OUT_CSV
    BRAND = BRANDS[key]
    BASE = BRAND["base"]
    RAW_DIR = ROOT / "raw_html" / key        # 받은 HTML 캐시 (공개 금지)
    URLS_FILE = ROOT / "urls" / f"urls_{key}.txt"
    OUT_CSV = DATA_DIR / f"specs_{key}.csv"


# ---------------------------------------------------------------- 필드 정규화

# 필드 → 카테고리
CATEGORY_MAP = {
    "series": "general", "country_of_origin": "general", "orientation": "general",
    "color": "general",
    "body_material": "body", "body_finish": "body", "body_shape": "body",
    "body_style": "body", "body_styles": "body", "body_top": "body",
    "body_binding": "body", "weight_relief": "body",
    "neck_material": "neck", "neck_finish": "neck", "neck_shape": "neck",
    "neck_construction": "neck", "scale_length": "neck",
    "fingerboard_material": "neck", "fingerboard_radius": "neck",
    "number_of_frets": "neck", "fret_size": "neck",
    "nut_material": "neck", "nut_width": "neck", "end_of_board_width": "neck",
    "position_inlays": "neck", "side_dots": "neck", "truss_rod": "neck",
    "truss_rod_nut": "neck", "headstock": "neck", "neck_plate": "neck",
    "bridge": "hardware", "bridge_mounting": "hardware", "tailpiece": "hardware",
    "tuning_machines": "hardware", "pickguard": "hardware",
    "hardware_finish": "hardware", "control_knobs": "hardware",
    "switch_tip": "hardware", "switchwasher": "hardware", "string_trees": "hardware",
    "tremolo_arm": "hardware", "strap_buttons": "hardware", "strings": "hardware",
    "pickup_covers": "hardware",
    "bridge_pickup": "electronics", "middle_pickup": "electronics",
    "neck_pickup": "electronics", "pickup_configuration": "electronics",
    "controls": "electronics", "switching": "electronics",
    "special_electronics": "electronics", "pickup_selector": "electronics",
    "output_jack": "electronics", "jack_plate_cover": "hardware",
    "model_year": "general", "body_construction": "body", "top_carve": "body",
    "veneer": "body", "neck_width_at_body": "neck", "neck_depth_1st": "neck",
    "neck_depth_12th": "neck", "headstock_logo": "neck", "fret_wire": "neck",
    "truss_rod_cover": "hardware", "tuning": "other", "neck_joint": "neck",
    "fret_crown_width": "neck", "fret_crown_height": "neck",
    "headstock_veneer": "neck", "neck_binding": "neck", "fret_wire_material": "neck",
    "middle_wood": "body", "top_back_carve": "body", "power": "electronics",
    "body_back": "body", "body_sides": "body", "bracing": "body", "headstock_inlay": "neck",
    "saddle_material": "hardware", "bridge_pins": "hardware", "tuner_plating": "hardware",
    "under_saddle_pickup": "electronics", "preamp": "electronics",
    "mounting_rings": "hardware", "plastic_parts": "hardware", "control_covers": "hardware",
    "bridge_type": "hardware", "centerblock": "body", "rim_material": "body",
    "truss_rod_wrench": "hardware", "recommended_case": "other",
    # Fender 표기
    "tremolo_block": "hardware", "bridge_cover_tailpiece": "hardware", "saddle_height_wrench": "hardware",
    "sound_hole": "body", "body_construction": "body", "neck_joint": "neck", "headstock": "neck", "12th_fret_inlay": "neck", "strap_buttons": "hardware", "string_spacing": "hardware", "tremolo_arm": "hardware", "construction": "neck", "neck_width_12th": "neck", "neck_depth_1st": "neck", "neck_depth_12th": "neck", "sscii": "electronics",
}

# 같은 뜻 다른 이름 통일 (브랜드마다 표기가 다름)
FIELD_ALIASES = {
    "tuners": "tuning_machines",
    "pickup_switching": "switching",
    "fingerboard": "fingerboard_material",
    "string_nut": "nut_material",
    "body": "body_material",
    # Gibson 표기
    "top": "body_top", "finish": "body_finish", "binding": "body_binding",
    "profile": "neck_shape", "neck_profile": "neck_shape",
    "joint": "neck_joint", "frets": "fret_size", "fret_count": "number_of_frets",
    "inlays": "position_inlays", "hand": "orientation", "strings_gauge": "strings",
    # PRS 표기
    "neck_width_at_the_nut": "nut_width", "neck_width_at_the_body": "neck_width_at_body",
    "fretboard_wood": "fingerboard_material", "fretboard_radius": "fingerboard_radius",
    "fretboard_inlay": "position_inlays", "top_wood": "body_top", "back_wood": "body_material",
    "neck_wood": "neck_material", "treble_pickup": "bridge_pickup", "bass_pickup": "neck_pickup",
    "neck_body_assembly_type": "neck_joint", "nut": "nut_material", "finish_type": "body_finish",
    "width_of_fret_crown": "fret_crown_width", "height_of_fret_crown": "fret_crown_height",
    "body_wood": "body_material", "neck_finish_type": "neck_finish", "finish_type_s": "body_finish",
    "sidedots": "side_dots", "fingerboard_materials": "fingerboard_material", "nut_materials": "nut_material", "body_materials": "body_material", "neck_materials": "neck_material", "fret_wire": "fret_size", "pickup_switch": "switching", "pickup_selector": "switching", "fingerboard_wood": "fingerboard_material", "neck_back_shape": "neck_shape", "body_top_wood": "body_top", "inlay": "position_inlays", "string_tree": "string_trees", "strings_installed": "strings", "style": "pickup_configuration",
    # 어쿠스틱 표기 (Gibson)
    "back": "body_back", "side": "body_sides", "sides": "body_sides",
    "hardware_type": "hardware_finish", "neck_depth_at_the_1_2_fret": "neck_depth_1st",
    "neck_depth_at_the_12_1_2_fret": "neck_depth_12th",
}

# 스펙이 아닌데 표에 섞여 나오는 라벨
SKIP_LABELS = {"model_name", "warranty", "price", "availability", "accessories",
               "case_bag", "case", "case_gig_bag", "included", "upc", "sku", "shipping",
               "regular_price", "sale_price", "options", "product_name",
               "included_case_gig_bag", "included_accessories",
               "additional_info", "neck_body_assembly", "recommened_gig_bag", "commodity_code",
               # Fender 기타+앰프 팩에 섞인 앰프 스펙
               "wattage", "voltage", "amplifier_covering", "grille_cloth_material"}

MM_FIELDS = {"scale_length", "nut_width", "fingerboard_radius", "end_of_board_width",
             "neck_width_at_body", "neck_depth_1st", "neck_depth_12th",
             "fret_crown_width", "fret_crown_height"}


def log(msg):
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def to_field(label: str) -> str:
    s = label.strip().strip(":").lower()
    s = s.replace("®", "").replace("™", "").replace("&", "and")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return FIELD_ALIASES.get(s, s)


def clean(text: str) -> str:
    text = text.replace("®", "").replace("™", "")
    return re.sub(r"\s+", " ", text).strip()


def value_to_mm(field: str, value: str) -> str:
    """'25.5" (64.77 cm)' -> 647.7 / '57.4mm / 2.26in' -> 57.4 / 컴파운드 -> 254-355.6"""
    if field not in MM_FIELDS:
        return ""
    mms = re.findall(r"(\d+(?:\.\d+)?)(?:\s*[-–]\s*(\d+(?:\.\d+)?))?\s*mm", value)
    if mms:
        return "-".join(x for pair in mms for x in pair if x)
    cms = re.findall(r"([\d.]+)\s*cm", value)
    if cms:
        return "-".join(f"{float(c) * 10:g}" for c in cms)
    # 25"  /  1 11/16"  /  53/64"  /  1.685"
    # 25-1/2" (Taylor·Yamaha 표기)도 25 1/2"로 처리
    inches = re.findall(r'(\d*\.\d+|\d+(?:(?:\s+|-)\d+/\d+)?|\d+/\d+)\s*(?:"|”|″|in\b)', value)
    if inches:
        return "-".join(f"{_inch(i) * 25.4:.{2 if _inch(i) < 0.2 else 1}f}" for i in inches)
    return ""


def _inch(text):
    total = 0.0
    for part in re.split(r"[\s-]+", text.strip()):
        if "/" in part:
            a, b = part.split("/")
            total += float(a) / float(b)
        else:
            total += float(part)
    return total


# ---------------------------------------------------------------- 네트워크

class Blocked(Exception):
    pass


class PoliteSession:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": USER_AGENT,
                               "Accept-Language": "en-US,en;q=0.9"})
        self.last = 0.0
        self.robots = RobotFileParser()
        r = self.s.get(urljoin(BASE, "/robots.txt"), timeout=TIMEOUT)
        r.raise_for_status()
        self.robots.parse(r.text.splitlines())
        # robots.txt에 Crawl-delay가 있으면 그 값 이상으로 쉼 (예: Schecter 20초)
        global DELAY_SEC
        cd = self.robots.crawl_delay(USER_AGENT)
        if cd and float(cd) > DELAY_SEC:
            DELAY_SEC = float(cd)
            log(f"robots.txt의 Crawl-delay {cd}초를 따름")
        self.last = time.time()
        log(f"robots.txt 확인 완료 — 요청 간격 {DELAY_SEC:g}~{DELAY_SEC + JITTER_SEC:g}초")

    def get(self, url: str) -> str:
        if not self.robots.can_fetch(USER_AGENT, url):
            raise PermissionError(f"robots.txt가 막은 경로라 건너뜀: {url}")
        for attempt in range(MAX_RETRY_429 + 1):
            wait = DELAY_SEC + random.uniform(0, JITTER_SEC) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            r = self.s.get(url, timeout=TIMEOUT)
            self.last = time.time()
            if is_challenge(r):
                raise Blocked(
                    f"봇 차단 페이지를 받았어 (HTTP {r.status_code}): {url}\n"
                    "→ 우회하지 않고 멈춤. README의 'parse-html 모드'로 진행해줘.")
            if r.status_code != 429:
                r.raise_for_status()
                return r.text
            # 429: 사이트가 Retry-After로 알려준 시간만큼 기다렸다가 다시 시도 (최대 MAX_RETRY_429번)
            ra = r.headers.get("Retry-After", "")
            secs = int(ra) if ra.isdigit() else None
            if secs is None or secs > MAX_RETRY_AFTER or attempt == MAX_RETRY_429:
                raise Blocked("요청이 너무 많다는 응답(429)이 계속돼서 멈춤. "
                              f"(Retry-After: {ra or '없음'}) 몇 시간 뒤에 다시 실행해줘.")
            log(f"429 — 사이트 안내대로 {secs}초 기다렸다가 다시 시도 ({attempt + 1}/{MAX_RETRY_429})")
            time.sleep(secs + 5)
        raise Blocked("429")


def is_challenge(r: requests.Response) -> bool:
    if r.headers.get("cf-mitigated") == "challenge":
        return True
    if r.status_code in (403, 503):
        head = r.text[:3000].lower()
        if "just a moment" in head or "challenges.cloudflare.com" in head or "captcha" in head:
            return True
    return False


# ---------------------------------------------------------------- 파싱

def parse_product(html: str, url: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")

    if not url:
        tag = soup.find("link", rel="canonical") or soup.find("meta", property="og:url")
        if tag:
            url = tag.get("href") or tag.get("content") or ""

    pairs = _pairs_from_jsonld(soup)
    if BRAND.get("pair_css"):   # 라벨·값이 클래스 이름으로만 구분되는 사이트 (Schecter)
        row_css, label_css, value_css = BRAND["pair_css"]
        for row in soup.select(row_css):
            lab, val = row.select_one(label_css), row.select_one(value_css)
            if lab and val:
                pairs.append((lab.get_text(" "), val.get_text(" ")))
    areas = soup.select(BRAND["spec_css"]) if BRAND.get("spec_css") else []
    for area in areas or [soup]:
        pairs += _pairs_from_dl(area)
        pairs += _pairs_from_tables(area)
        pairs += _pairs_from_label_value(area)

    specs = {}
    for label, value in pairs:
        field = to_field(label)
        field = BRAND.get("aliases", {}).get(field, field)
        value = clean(value)
        if not field or not value or field in SKIP_LABELS:
            continue
        if re.fullmatch(r"\d+_[a-z]+_\d+", field):   # Suhr 한정판 시리얼 → 컬러 목록 (스펙 아님)
            continue
        if len(field) > 40 or len(value) > 300:
            continue
        specs.setdefault(field, value)   # 먼저 나온(구조화된) 값 우선

    name = ""
    if BRAND.get("name_from_title") and soup.title:
        name = clean(soup.title.get_text().split("|")[0])
    h1 = None if name else soup.find("h1")
    if h1:
        name = clean(h1.get_text(" "))
    if not name:
        og = soup.find("meta", property="og:title")
        name = clean(og["content"]) if og and og.get("content") else ""

    if BRAND.get("split_nut") and "nut_material" in specs and "nut_width" not in specs:
        m = re.match(r'^\s*(\d*\.\d+|\d+(?:\s+\d+/\d+)?)\s*(?:"|”|mm\b)\s*(.*)$', specs["nut_material"])
        if m:
            unit = "mm" if "mm" in specs["nut_material"][:12] else '"'
            specs["nut_width"] = m.group(1) + unit
            specs["nut_material"] = m.group(2).strip(" ,-") or specs["nut_material"]

    model_number = specs.pop("model_number", "") or specs.pop("model", "")
    if not model_number:
        m = re.search(BRAND["model_re"], soup.get_text(" "))
        if m:
            model_number = m.group(1)
    if not model_number and BRAND["url_model_re"]:
        m = re.search(BRAND["url_model_re"], url)
        if m:
            model_number = m.group(1)

    if BRAND.get("year_from_slug"):
        m = re.search(r"_((?:19|20)\d{2})(?:_\d+)?$", model_number or "")
        year = m.group(1) if m else "current"
        specs["model_year"] = year
        if m and year not in name:
            name = f"{name} ({year})"

    return {"name": name, "model_number": model_number,
            "series": specs.get("series", ""), "specs": specs, "url": url}


def _pairs_from_jsonld(soup):
    out = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict):
                continue
            for node in item.get("@graph", [item]):
                if not isinstance(node, dict) or "Product" not in str(node.get("@type", "")):
                    continue
                if node.get("mpn"):
                    out.append(("model_number", str(node["mpn"])))
                for p in node.get("additionalProperty", []) or []:
                    if isinstance(p, dict) and p.get("name") and p.get("value"):
                        out.append((p["name"], str(p["value"])))
    return out


def _pairs_from_dl(soup):
    out = []
    for dl in soup.find_all("dl"):
        for dt_tag in dl.find_all("dt"):
            dd = dt_tag.find_next_sibling("dd")
            if dd:
                out.append((dt_tag.get_text(" "), dd.get_text(" ")))
    return out


def _pairs_from_tables(soup):
    out = []
    for tr in soup.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if len(cells) == 2:
            out.append((cells[0].get_text(" "), cells[1].get_text(" ")))
        elif len(cells) == 3 and not cells[0].get_text(strip=True):
            # Suhr: 첫 열은 섹션 이름(BODY/NECK...)이고 스펙 행은 비어 있음
            out.append((cells[1].get_text(" "), cells[2].get_text(" ")))
    return out


LABEL_TAGS = {"strong", "b", "span", "dt", "th", "label", "h4", "h5"}


def _pairs_from_label_value(soup):
    """<p><strong>Label</strong><span>Value</span></p> (Gibson),
    <li><span>Label</span><span>Value</span></li>, 'Label: Value' 형태의 li"""
    out = []
    for el in soup.find_all(["li", "p", "div"]):
        kids = [k for k in el.find_all(recursive=False) if k.get_text(strip=True)]
        if len(kids) == 2 and kids[0].name in LABEL_TAGS:
            label = kids[0].get_text(" ", strip=True)
            if 1 < len(label) <= 40 and not kids[1].find(["p", "li", "ul", "table", "div"]):
                out.append((label, kids[1].get_text(" ")))
                continue
        if el.name == "li":
            text = el.get_text(" ", strip=True)
            m = re.match(r"^([A-Za-z][A-Za-z /&®™-]{1,35}):\s+(.+)$", text)
            if m:
                out.append((m.group(1), m.group(2)))
    return out


def product_to_rows(p: dict, accessed: str) -> list:
    rows = []
    for field, value in p["specs"].items():
        rows.append({
            "brand": BRAND["name"],
            "series": p["series"],
            "model": p["name"],
            "model_number": p["model_number"],
            "category": CATEGORY_MAP.get(field, "other"),
            "field": field,
            "value_raw": value,
            "value_mm": value_to_mm(field, value),
            "source_type": "official",
            "source_url": p["url"],
            "accessed": accessed,
        })
    return rows


# ---------------------------------------------------------------- 저장

def _key(r):
    return (r["model_number"] or r["source_url"], r["field"])


def load_existing_keys():
    if not OUT_CSV.exists():
        return set()
    with OUT_CSV.open(encoding="utf-8-sig", newline="") as f:
        return {_key(r) for r in csv.DictReader(f)}


def append_rows(rows):
    DATA_DIR.mkdir(exist_ok=True)
    new_file = not OUT_CSV.exists()
    keys = load_existing_keys()
    added = 0
    with OUT_CSV.open("a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for r in rows:
            if _key(r) in keys:
                continue
            keys.add(_key(r))
            w.writerow(r)
            added += 1
    return added


def done_urls():
    if not OUT_CSV.exists():
        return set()
    with OUT_CSV.open(encoding="utf-8-sig", newline="") as f:
        return {r["source_url"] for r in csv.DictReader(f)}


def report(label, p, rows, added):
    flag = "" if len(rows) >= 8 else "  ⚠ 스펙이 거의 없음 — 파서 확인 필요"
    log(f"{label} {p['name'] or p['url']} [{p['model_number'] or '모델번호 없음'}] "
        f"— {len(rows)}개 항목, 신규 {added}{flag}")


# ---------------------------------------------------------------- URL 정리

# 색상이 아니라 "다른 모델"을 뜻하는 단어 — 이 단어가 다르면 합치지 않음
MODEL_WORDS = {
    "standard", "custom", "studio", "special", "junior", "supreme", "classic",
    "modern", "tribute", "faded", "figured", "plain", "reissue", "vos", "aged",
    "murphy", "lab", "chambered", "bass", "12", "string",
    "deluxe", "pro", "player", "ultra", "professional", "vintera", "signature",
    "artist", "limited", "edition", "anniversary", "collection", "mod", "session",
    "korina", "mahogany", "maple", "rosewood", "bigsby", "vibrola", "original",
    "maestro", "p90", "p-90", "humbucker", "hss", "hh", "sss", "fret", "century",
}


def _handle(u):
    return urlparse(u).path.rstrip("/").split("/")[-1].lower()


def has_term(handle, term):
    """단어 단위 비교: 'stand'는 'standard'에 걸리지 않음, 'les-paul'은 'gibson-les-paul-x'에 걸림"""
    return f"-{term.strip('-')}-" in f"-{handle}-"


def _is_model_token(t):
    return any(c.isdigit() for c in t) or t in MODEL_WORDS


def _common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def model_key(handle):
    """handle 뒤쪽의 색상 단어를 떼어낸 '모델 키'.
    뒤에서부터 모델을 뜻하는 단어(숫자·standard·figured 등)를 만날 때까지 지움. 최소 3단어는 남김.
    빈티지 실물(certified-vintage)처럼 한 대씩 다른 제품은 합치지 않음."""
    if any(has_term(handle, t) for t in BRAND.get("no_dedupe", [])):
        return handle
    toks = handle.split("-")
    while len(toks) > 3 and not _is_model_token(toks[-1]):
        toks.pop()
    return "-".join(toks)


def dedupe_colors(urls):
    """모델 키가 같은 페이지(색상만 다름)는 하나만 남김"""
    kept, seen = [], set()
    for u in sorted(urls):
        k = model_key(_handle(u))
        if k not in seen:
            seen.add(k)
            kept.append(u)
    return kept


def refine_urls(urls):
    """다른 브랜드·굿즈 제거 → 색상 중복 제거"""
    out = []
    for u in urls:
        h = _handle(u)
        if any(h.startswith(b) for b in BRAND["other_brands"]):
            continue
        if any(has_term(h, k) for k in BRAND["url_exclude"]):
            continue
        if BRAND.get("url_handle_prefix") and not h.startswith(BRAND["url_handle_prefix"]):
            continue
        if BRAND.get("url_exclude_re") and re.search(BRAND["url_exclude_re"], h):
            continue
        out.append(u)
    return out, dedupe_colors(out)


# ---------------------------------------------------------------- 모드

def cmd_discover(args):
    sess = PoliteSession()
    log("sitemap 읽는 중")
    try:
        index = sess.get(urljoin(BASE, "/sitemap.xml"))
    except Blocked as e:
        log(str(e))
        log(f"sitemap을 못 받았어. 브라우저에서 제품 페이지 URL을 {URLS_FILE.name}에 한 줄씩 직접 넣어도 돼.")
        sys.exit(2)

    child = re.findall(r"<loc>([^<]+)</loc>", index)
    product_maps = [u for u in child if "product" in u.lower()] or child
    if args.locale:
        product_maps = [u for u in product_maps
                        if urlparse(u).path.lower().startswith(f"/{args.locale.lower()}/")]
    else:   # 로케일 접두사 붙은 sitemap은 같은 제품의 번역본이라 건너뜀
        product_maps = [u for u in product_maps
                        if not LOCALE_PREFIX.match(urlparse(u).path.lower())]

    urls = []
    for sm in product_maps[: args.max_sitemaps]:
        sm = sm.replace("&amp;", "&")
        log(f"하위 sitemap: {sm}")
        try:
            xml = sess.get(sm)
        except Blocked as e:
            log(str(e))
            break
        except PermissionError as e:
            log(str(e))
            continue
        urls += [u.replace("&amp;", "&") for u in re.findall(r"<loc>([^<]+)</loc>", xml)]

    def is_guitar(u):
        path = urlparse(u).path.lower()
        has_locale = bool(LOCALE_PREFIX.match(path))
        if args.locale:
            if not path.startswith(f"/{args.locale.lower()}/"):
                return False
        elif has_locale:
            return False
        if BRAND.get("url_path_re"):
            return bool(re.match(BRAND["url_path_re"], urlparse(u).path.lower()))
        h = _handle(u)
        return (any(has_term(h, k) for k in BRAND["url_keywords"])
                and not any(has_term(h, k) for k in BRAND["url_exclude"]))

    picked = sorted({u for u in urls if is_guitar(u)})
    save_url_lists(picked, f"전체 {len(urls)}개 중 기타로 보이는 {len(picked)}개")


def save_url_lists(picked, note):
    all_file = URLS_FILE.with_name(URLS_FILE.stem + "_all.txt")
    all_file.write_text("\n".join(picked) + "\n", encoding="utf-8")
    brand_only, kept = refine_urls(picked)
    groups = BRAND.get("priority", [])

    def rank(u):
        h = _handle(u)
        hits = [i for i, t in enumerate(groups) if has_term(h, t)]
        return (max(hits) + 1 if hits else 0, h)

    kept.sort(key=rank)
    URLS_FILE.write_text("\n".join(kept) + "\n", encoding="utf-8")
    log(f"{note}")
    log(f"  다른 브랜드·굿즈 제외 → {len(brand_only)}개, 색상 중복 제외 → {len(kept)}개")
    if groups:
        counts = {"일반": 0, **{t: 0 for t in groups}}
        for u in kept:
            r = rank(u)[0]
            counts["일반" if r == 0 else groups[r - 1]] += 1
        log("  " + ", ".join(f"{k} {v}개" for k, v in counts.items()) + "  (이 순서로 수집)")
    log(f"  수집 목록: {URLS_FILE.name} / 전체 목록 보관: {all_file.name}")


def cmd_refine(args):
    """이미 받은 URL 목록을 사이트 요청 없이 다시 정리"""
    all_file = URLS_FILE.with_name(URLS_FILE.stem + "_all.txt")
    src = all_file if all_file.exists() else URLS_FILE
    urls = [u.strip() for u in src.read_text(encoding="utf-8").splitlines()
            if u.strip() and not u.startswith("#")]
    save_url_lists(sorted(set(urls)), f"{src.name}의 URL {len(urls)}개 정리")


def cmd_crawl(args):
    if not URLS_FILE.exists():
        log(f"{URLS_FILE.name}가 없어. discover를 먼저 하거나 직접 만들어줘.")
        sys.exit(1)
    urls = [u.strip() for u in URLS_FILE.read_text(encoding="utf-8").splitlines()
            if u.strip() and not u.startswith("#")]
    skip = done_urls()
    todo = [u for u in urls if u not in skip][: args.max_pages]
    log(f"수집 대상 {len(todo)}개 (이미 수집 {len(skip)}개 제외, 1회 최대 {args.max_pages})")
    if not todo:
        return

    sess = PoliteSession()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()
    total = 0
    for i, url in enumerate(todo, 1):
        cache = RAW_DIR / (hashlib.md5(url.encode()).hexdigest() + ".html")
        try:
            if cache.exists():
                html = cache.read_text(encoding="utf-8")
            else:
                html = sess.get(url)
                cache.write_text(html, encoding="utf-8")
        except Blocked as e:
            log(str(e))
            break
        except PermissionError as e:
            log(str(e))
            continue
        except requests.RequestException as e:
            log(f"실패, 건너뜀: {url} ({e})")
            continue

        p = parse_product(html, url)
        rows = product_to_rows(p, today)
        added = append_rows(rows)
        total += added
        report(f"[{i}/{len(todo)}]", p, rows, added)
    log(f"끝. 새로 저장한 행 {total}개 → {OUT_CSV}")


def cmd_extract_links(args):
    """브라우저로 저장한 목록 페이지(시리즈별 모델 목록 등)에서 제품 URL을 뽑아 urls_<brand>.txt에 추가"""
    folder = Path(args.folder)
    files = saved_files(folder)
    jsons = sorted(folder.glob("*.json"))
    if not files and not jsons:
        log(f"{folder}에 HTML/JSON 파일이 없어.")
        sys.exit(1)
    host = urlparse(BASE).netloc.replace("www.", "")
    found = set()
    # Shopify products.json (브라우저로 열어서 저장한 것) → /products/<handle>
    for fp in jsons:
        try:
            data = json.loads(fp.read_text(encoding="utf-8", errors="ignore"))
        except json.JSONDecodeError:
            log(f"{fp.name}: JSON이 아니야 (확인 화면이 저장됐을 수 있음)")
            continue
        prods = data.get("products", []) if isinstance(data, dict) else []
        types = {}
        for p in prods:
            if p.get("handle"):
                found.add(f"{BASE}/products/{p['handle']}")
                t = p.get("product_type") or "(없음)"
                types[t] = types.get(t, 0) + 1
        log(f"{fp.name}: 상품 {len(prods)}개 — 종류별 " +
            ", ".join(f"{k} {v}" for k, v in sorted(types.items(), key=lambda x: -x[1])))
    for fp in files:
        soup = BeautifulSoup(read_saved(fp)[0], "html.parser")
        n = 0
        for a in soup.find_all("a", href=True):
            u = urljoin(BASE + "/", a["href"].strip())
            pu = urlparse(u)
            if not pu.netloc.replace("www.", "") == host:
                continue          # 다른 사이트, 지역별 사이트(eu., uk.) 제외
            u = f"{pu.scheme}://{pu.netloc}{pu.path.rstrip('/')}"
            if BRAND.get("url_path_re"):
                ok = bool(re.match(BRAND["url_path_re"], pu.path.lower()))
            else:
                h = _handle(u)
                ok = (any(has_term(h, k) for k in BRAND["url_keywords"])
                      and not any(has_term(h, k) for k in BRAND["url_exclude"]))
            if ok:
                found.add(u)
                n += 1
        log(f"{fp.name}: 제품 링크 {n}개")
    existing = []
    if URLS_FILE.exists():
        existing = [u.strip() for u in URLS_FILE.read_text(encoding="utf-8").splitlines()
                    if u.strip() and not u.startswith("#")]
    merged = sorted(set(existing) | found)
    URLS_FILE.write_text("\n".join(merged) + "\n", encoding="utf-8")
    log(f"새 URL {len(set(merged) - set(existing))}개 추가 → {URLS_FILE.name} 총 {len(merged)}개")


def read_saved(fp: Path):
    """저장한 페이지 읽기 → (html, 원래 주소). .html/.htm 은 그대로, .mhtml/.mht(웹페이지, 단일 파일)은 풀어서 읽음"""
    if fp.suffix.lower() in (".mhtml", ".mht"):
        import email
        from email import policy
        msg = email.message_from_bytes(fp.read_bytes(), policy=policy.default)
        url = msg.get("Snapshot-Content-Location", "") or ""
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                # 크롬 mhtml은 charset을 안 적어서 get_content()가 ascii로 풀며 ™ 같은 글자가 깨짐
                # → 원본 바이트를 받아 페이지에 적힌 charset(대부분 UTF-8)으로 직접 디코딩
                raw = part.get_payload(decode=True) or b""
                cs = part.get_content_charset()
                if not cs:
                    m = re.search(rb'charset=["\']?([\w-]+)', raw[:3000], re.I)
                    cs = m.group(1).decode() if m else "utf-8"
                try:
                    html = raw.decode(cs, errors="replace")
                except LookupError:
                    html = raw.decode("utf-8", errors="replace")
                return html, url or part.get("Content-Location", "")
        return "", url
    return fp.read_text(encoding="utf-8", errors="ignore"), ""


def saved_files(folder: Path):
    return sorted(fp for pat in ("*.html", "*.htm", "*.mhtml", "*.mht") for fp in folder.glob(pat))


def cmd_parse_html(args):
    folder = Path(args.folder)
    files = saved_files(folder)
    if not files:
        log(f"{folder}에 HTML 파일이 없어.")
        sys.exit(1)
    total = 0
    for fp in files:
        html, saved_url = read_saved(fp)
        p = parse_product(html)
        if not p["url"]:
            p["url"] = saved_url or f"file:{fp.name}"
        accessed = dt.date.fromtimestamp(fp.stat().st_mtime).isoformat()   # 저장한 날짜
        rows = product_to_rows(p, accessed)
        added = append_rows(rows)
        total += added
        report(f"{fp.name}:", p, rows, added)
    log(f"끝. 새로 저장한 행 {total}개 → {OUT_CSV}")


def main():
    global DELAY_SEC
    ap = argparse.ArgumentParser(description="기타 스펙 수집기 (개인 학습용)")
    ap.add_argument("--brand", choices=sorted(BRANDS), required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover", help="sitemap에서 기타 제품 URL 수집")
    d.add_argument("--locale", default=None,
                   help="남길 로케일 접두사 (예: en-us). 생략하면 접두사 없는 URL만 남김")
    d.add_argument("--max-sitemaps", type=int, default=10)
    d.set_defaults(func=cmd_discover)

    r = sub.add_parser("refine", help="받아둔 URL 목록에서 다른 브랜드·굿즈·색상 중복 제거 (요청 없음)")
    r.set_defaults(func=cmd_refine)

    c = sub.add_parser("crawl", help="urls_<brand>.txt의 제품 페이지에서 스펙 수집")
    c.add_argument("--max-pages", type=int, default=MAX_PAGES_DEFAULT)
    c.add_argument("--delay", type=float, default=None,
                   help=f"요청 간 최소 대기 초 (기본 {DELAY_SEC:g})")
    c.set_defaults(func=cmd_crawl)

    x = sub.add_parser("extract-links", help="저장한 목록 페이지 HTML에서 제품 URL을 뽑아 URL 목록에 추가")
    x.add_argument("folder", help="목록 페이지 HTML이 있는 폴더")
    x.set_defaults(func=cmd_extract_links)

    h = sub.add_parser("parse-html", help="직접 저장한 HTML 파일에서 스펙 추출")
    h.add_argument("folder", help="HTML 파일이 있는 폴더")
    h.set_defaults(func=cmd_parse_html)

    args = ap.parse_args()
    if getattr(args, "delay", None):
        DELAY_SEC = max(args.delay, 3.0)
    set_brand(args.brand)
    args.func(args)


if __name__ == "__main__":
    main()
