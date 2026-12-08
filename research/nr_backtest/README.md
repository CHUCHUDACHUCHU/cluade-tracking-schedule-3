# 뉴 REV 백테스트 (2013~2026 주간)

nr-v1.2 규칙을 정할 때 쓴 시험 코드. 운영 엔진(nr_rank·nr_book)과 별개인 연구용이다.

## 데이터 (Release `data`)
- `ohlcv_long.parquet` (2004~ 일봉, history_long 워크플로)
- `ratings_hist.parquet`, `earnings_hist.parquet` (extra-data 워크플로)
- `fundamentals.parquet` (현재 발행주식 수·섹터)

## 실행
```bash
mkdir -p lt bt_data
for f in ohlcv_long.parquet ratings_hist.parquet earnings_hist.parquet fundamentals.parquet; do
  curl -fsSL -L -o lt/$f https://github.com/CHUCHUDACHUCHU/cluade-tracking-schedule-3/releases/download/data/$f; done
python research/nr_backtest/features.py lt bt_data lt/fundamentals.parquet   # 주간 특징량(약 3분)
NRBT_DIR=bt_data python research/nr_backtest/compare.py                     # 규칙 비교(변형당 약 30초)
```
`sim.run({...})`에 바꿀 값을 넘기면 변형 시험: `mcap`(시총 하한, 달러), `cov`(애널리스트 대용 하한),
`gate200`(200일선 조건), `cap`/`cap_to`(종목당 비중 상한), `volsize`(변동성 맞춤 비중), `core`(SPY 코어), `stop`(손절).

## 한계 (결과 해석 시 꼭 감안)
- 과거 EPS 추정치가 없어 **애널리스트 목표가 변경**을 REV 대용으로 씀(실제 엔진은 EPS 추정치 변화).
- 애널리스트 수 = 최근 52주 안에 의견을 낸 증권사 수(대용치 8 ≈ Yahoo 10~12명).
- 종목 목록이 **지금 기준**이라 상장폐지 종목이 빠짐(생존 편향 — 소형주일수록 결과가 좋게 나옴).
- 과거 시총 = 지금 발행주식 수 × 그때 주가(근사).
- ① 섹터 가감·위험 온도, 절반 익절, 하루 단위 상태 규칙은 주간으로 단순화.
