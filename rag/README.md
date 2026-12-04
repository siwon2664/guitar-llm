# rag/ — 기타 스펙 질문하기 (기본 버전)

수집한 15개 브랜드·2,511개 모델 스펙으로 질문에 답한다. 전부 로컬에서 돌고 무료다.
설계 근거는 [`docs/decisions.md`](../docs/decisions.md) 5~7번.

```
질문 ─► BGE-M3 (CPU)            의미 검색 + 키워드 검색 + 모델명 일치 가산 + 브랜드 필터
        └► 상위 5개 모델 문서 ─► Qwen3 14B (GPU, Ollama) ─► 자료에 있는 숫자로만 답 + 출처 URL
숫자 조건 ("너트 폭 43mm 이상") ─► sql.py (SQLite)
```

## 파일

| 파일 | 하는 일 |
|---|---|
| `config.py` | 경로, 모델 이름, 검색 가중치, 브랜드 별칭(한국어 포함) |
| `build_index.py` | `crawler/data/specs_*.csv` → 모델 단위 문서 + SQLite + BGE-M3 임베딩 (`rag/index/`) |
| `ask.py` | 질문 → 검색 → Qwen 답변. `--search-only`로 검색 결과만 볼 수 있음 |
| `sql.py` | SQLite에 SQL로 직접 조회. `--examples`로 예시 실행 |

`rag/index/`는 다시 만들 수 있는 결과물이라 git에 안 올라간다.

## 처음 한 번 설치

**1. Ollama 설치 + Qwen 받기**

[ollama.com](https://ollama.com)에서 Windows용을 설치한 뒤 터미널에서:

```powershell
ollama pull qwen3:14b          # 약 9GB. RTX 3060 12GB에 맞는 크기
ollama run qwen3:14b "안녕"     # 답이 나오면 OK (나올 땐 /bye)
```

느리거나 VRAM이 모자라면 `ollama pull qwen3:8b`로 받고 `config.py`의 `LLM_MODEL`을 `"qwen3:8b"`로 바꾼다.

**2. 파이썬 패키지** (프로젝트 루트에서, 가상환경 켠 상태로)

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cu124   # GPU용 PyTorch 먼저
pip install -r rag/requirements.txt
python -c "import torch; print(torch.cuda.is_available())"              # True면 OK
```

윈도우에서 그냥 `pip install`만 하면 CPU용 PyTorch가 깔린다. 그래도 돌아가지만 인덱스 만들기가 수십 분 걸린다 (GPU면 1~2분).
인덱스를 만들 때만 GPU를 쓰고, 질문할 때는 임베딩을 CPU로 해서 GPU는 Qwen이 쓰게 둔다.

## 실행

```powershell
python rag/build_index.py                 # 인덱스 만들기 (처음엔 BGE-M3 약 2.3GB를 내려받음)
python rag/build_index.py --brands fender # (테스트용) 일부 브랜드만 빠르게
python rag/ask.py --search-only "Player II Stratocaster 너트 폭"   # 검색이 맞는지 먼저 확인
python rag/ask.py                         # 대화형으로 질문
python rag/sql.py --examples              # 숫자 조건 조회 예시
```

데이터를 다시 수집하거나 고치면 `build_index.py`만 다시 돌리면 된다.

## 질문 예시

- `Fender Player II Stratocaster 너트 폭이랑 지판 곡률 알려줘`
- `깁슨 Les Paul Standard 50s랑 60s 넥 차이 비교해줘`
- `Suhr Classic S 넥 두께는?`
- `Schecter에서 8현 멀티스케일 모델 알려줘`
- `에피폰 카지노 픽업이 뭐야?`

## 검색이 이상할 때 손볼 곳 (`config.py`)

- `SPARSE_WEIGHT`: 키워드(모델명 글자) 비중. 비슷한 다른 모델이 자꾸 잡히면 올린다.
- `NAME_BONUS`: 질문에 모델명이 그대로 있을 때 가산점.
- `BRAND_ALIASES`: 한국어 브랜드 표기 추가.
- `TOP_K`: Qwen에게 넘기는 문서 수. 비교 질문이 많으면 늘린다.

## 성능 평가

```powershell
python eval_retrieval.py --tag v0        # 1단계: 검색 평가 (Qwen 필요 없음)
```

수집 데이터에서 "{브랜드} {모델} {항목} 알려줘" 질문 300개를 자동으로 만들고(브랜드마다 같은 개수),
정답 모델이 검색 몇 등에 나오는지 잰다.

- **Recall@5**: 정답 모델이 상위 5개(= Qwen이 읽는 문서) 안에 든 비율. 여기서 빠지면 답이 나올 수 없다.
- **Hit@1**: 정답이 1등인 비율. **MRR**: 순위 역수 평균.
- **정확 / 계열**: 계열은 색상만 다른 같은 모델도 정답으로 인정 (스펙이 같으니까).
- 브랜드별, 질문 말투별, 항목별 점수도 같이 나온다.

결과: `eval/history.csv`(실행마다 한 줄, 깃허브에 올림), `eval/runs/<시각>_<태그>/failures.csv`(1등 못 한 질문, 엑셀로 열림).
`config.py`를 바꿔보고 `--tag 이름`을 붙여 다시 돌리면 비교할 수 있다. 질문 세트는 고정이라 같은 문제로 비교된다.

```powershell
python eval_answer.py --tag v0           # 2단계: 답변 평가 (Ollama 켜고, 50문제에 10분 안팎)
python eval_answer.py --tag 8b --model qwen3:8b
```

1단계 질문 중 브랜드별로 골고루 50개를 Qwen까지 돌려서 자동 채점한다.

- 판정: **정답 / 정답+지어낸숫자 / 오답 / 잘못된 거절 / 검색 실패**. 오답과 잘못된 거절은 검색은 맞았는데 Qwen이 틀린 것.
- **정답 확인**: 정답 값의 숫자·영단어가 답에 있으면 자동 정답. 아니면 Qwen에게 같은 말인지 O/X로 다시 물음(AI 심판, 번역된 답 대비).
- **지어낸 숫자**: 답에 나온 숫자 중 질문과 검색된 자료 어디에도 없는 것 (직접 한 단위 환산 포함).

결과: `eval/history_answer.csv`, `eval/runs/<시각>_answer_<태그>/answers.csv`(틀린 것부터 정렬, 답변 원문 포함).

## 다음 할 일

- 질문 30~50개와 정답(스펙 원문 값)으로 평가 세트 만들기 → 검색 정답률, 답변 정확도 측정
- 숫자 조건 질문을 Qwen이 SQL로 바꿔 `sql.py`로 조회하게 연결
- 임베딩 모델을 Qwen3-Embedding으로 바꿔 비교
