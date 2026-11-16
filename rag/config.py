"""RAG 공용 설정. 경로는 모두 프로젝트 루트 기준이라 어느 폴더에서 실행해도 된다."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # guitar_llm/
DATA_DIR = ROOT / "crawler" / "data"                 # specs_<brand>.csv (수집 결과)
INDEX_DIR = ROOT / "rag" / "index"                   # 만들어지는 인덱스 (git에 안 올라감)

DOCS_FILE = INDEX_DIR / "docs.jsonl"                 # 모델 1개 = 문서 1줄
DB_FILE = INDEX_DIR / "specs.db"                     # SQLite (숫자 조건 조회용)
DENSE_FILE = INDEX_DIR / "dense.npy"                 # BGE-M3 의미 벡터
SPARSE_FILE = INDEX_DIR / "sparse.json"              # BGE-M3 단어 가중치 (키워드 검색용)

EMBED_MODEL = "BAAI/bge-m3"
BUILD_DEVICE = "auto"         # 인덱스 만들 때: GPU가 있으면 GPU (3060이면 1~2분), 없으면 CPU (수십 분)
QUERY_DEVICE = "cpu"          # 질문할 때: 질문 한 줄만 임베딩하니 CPU로 충분 → GPU는 Qwen에 양보
EMBED_MAX_LEN = 768           # 문서 하나가 이 길이(토큰)를 넘으면 뒤가 잘림. 스펙 문서는 대부분 300~600

OLLAMA_HOST = "http://localhost:11434"
LLM_MODEL = "qwen3:14b"       # VRAM이 빠듯하면 "qwen3:8b"
NUM_CTX = 8192                # Qwen이 한 번에 읽는 길이 (문서 5개 + 질문이면 충분)

TOP_K = 5                     # Qwen에게 넘길 문서 수
SPARSE_WEIGHT = 0.3           # 하이브리드 점수 = 의미 점수 + SPARSE_WEIGHT × 키워드 점수
NAME_BONUS = 0.5              # 질문에 모델명이 그대로 들어 있으면 가산점

# 질문에 브랜드가 나오면 그 브랜드 문서 안에서만 찾는다 (한국어 표기 포함)
BRAND_ALIASES = {
    "Fender": ["fender", "펜더", "squier", "스콰이어"],
    "Gibson": ["gibson", "깁슨"],
    "Epiphone": ["epiphone", "에피폰"],
    "PRS": ["prs", "피알에스", "폴리드스미스", "paul reed smith"],
    "Suhr": ["suhr", "존써", "써 기타"],
    "Yamaha": ["yamaha", "야마하"],
    "Taylor": ["taylor", "테일러"],
    "James Tyler": ["tyler", "타일러"],
    "Don Grosh": ["grosh", "그로시", "그로쉬"],
    "Chapman": ["chapman", "채프먼"],
    "Charvel": ["charvel", "샤벨"],
    "Jackson": ["jackson", "잭슨"],
    "Schecter": ["schecter", "쉑터", "셱터"],
    "Gretsch": ["gretsch", "그레치"],
    "Music Man": ["music man", "musicman", "뮤직맨", "ernie ball", "어니볼"],
}
