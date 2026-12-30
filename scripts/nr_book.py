"""뉴 REV ③ 실행·장부 엔진 (v1, 2026-12-07 · nr-v1.4 비중 · nr-v1.5 보유 조정 2026-12-16).

진실은 ③ 매매 기록(체결)뿐이다. 보유·현금·평가는 매번 체결 기록에서 다시 계산한다.
  - 실제 모드: '입금' 행(메모에 '가상'이 없는 것)이 하나라도 있으면. 사용자가 체결을 입력한다.
  - 가상 모드: 실제 입금이 없으면 원금(기본 1,600,000원)을 가상 입금하고, 전날 낸 주문을 오늘 시가·저가로 가상 체결해 기록한다.

규칙(시험 근거: 2026-12-07, 2013~2026 주간)
  자금: SPY 코어 ≥ 계좌 × ① core_share(0.30~0.50). REV 한도 = 계좌 × (1 − core_share). REV에 안 쓴 돈은 SPY로(현금 2% 남김).
  REV 종목: 한 자리 = REV 한도 ÷ 6, 최대 8종목, 하루 신규 최대 2종목, 신규 금액 × ① buy_mult. 매도 후 10일은 같은 종목 재매수 안 함.
    매수 대상 = ② 🟢 TOP5 중 '✅ 매수 가능'(다음 개장 시장가) · '⏳ 눌림 대기'(지정가 = 종가 − 0.5×ATR, 5거래일). 보유 5개 미만이면 🔵 8위 안 무표시 종목도(② 매수 판단 '🪑 빈자리 후보', 주문 이유 '빈자리 채움' — nr-v1.3).
  매도: ① 손절 = 매수가 × (1 − ② 손절폭 12~20%), +1R(손절폭만큼 상승) 뒤로는 손절선을 매수가로 ② ② 🔴 탈락(근거 소멸·순위 이탈) 또는 후보에서 사라짐 → 전량
        ③ 수익 ≥ 2R 이면서 30일 추정치 정체(≤0) → 한 번 절반 익절.   (손절 폭은 결과에 거의 영향 없음 · 예민한 근거 소멸은 오히려 손해 — 시험)
        ④ (nr-v1.2) 한 종목이 계좌의 15%를 넘으면 12%로 줄임 — 시험에서 한 종목이 계좌의 49%까지 커진 일(SNDK)이 있어 추가.
  SPY 리밸런스: 목표와 차이가 계좌의 3% 넘을 때만. 원금 대비 −10%↓면 REV 신규 중단.
  비중(nr-v1.4, 2026-12-16): 신규 금액 = 한 자리 × ① 신규 배수 × 섹터 배수 × 실적 배수
    섹터 배수 = ② '섹터 분류'(① 판정) 현 대장·차기 대장 1.3 · 차기 후퇴 0.7 · 그 외 1.0
    실적 배수 = ② 실적일까지 7일 이내면 0.5(발표 갭 위험 줄이기)
    시험(2013~2026 주간, 투입량 맞춤 비교): 섹터 가중 연 +0.3%p·샤프 +0.01(잡음 수준), 실적 축소 영향 0 — 우위 근거는 약하고
    ③이 ①·②의 판단을 비중에 반영하도록 넣은 규칙. 분할 진입은 'REV를 덜 담는 것'과 같은 효과뿐이라 꺼 둠(PYR).
  보유 조정(nr-v1.5, 2026-12-16): 보유 종목 섹터가 차기 후퇴(배수 0.7)로 바뀌고 보유분 > 한 자리×0.7×1.25 → 한 자리×0.7까지 매도.
    시험(같은 투입량 대비): 수익 비슷, 최대낙폭 약 1.5%p 개선, 샤프 +0.02, 조정 연 15회.
    시험에서 손해라 넣지 않은 것: 섹터 양방향 조정(대장 되면 더 삼 — 조정 연 100회, 이득 없음),
    국면 악화 시 보유 REV 비례 축소(2020~22 연 −2.7%p — 바닥에서 팔고 반등을 놓침).

사용: python3 -I nr_book.py BOOK_JSON RANK_JSON(② DB SQL 결과 또는 nr_rank 결과) MARKET_JSON DATA_DIR STORE_DIR OUT_JSON [원금원]
BOOK_JSON = {"fills":[...], "holdings":[...], "orders":[...], "balance":[...]}  (각 DB SQL 결과 results)
"""
import json, sys, math
from datetime import date
import numpy as np, pandas as pd

BOOK, RANK, MKT, DATA, STORE, OUT = sys.argv[1:7]
PRINCIPAL = float(sys.argv[7]) if len(sys.argv) > 7 else 1_600_000
HOLI = ["2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
        "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"]   # NYSE 휴장일(주문 유효 기한 계산용)
bday = lambda d, n: pd.bdate_range(d, periods=n + 12, freq="C", holidays=HOLI)[n].date().isoformat()
SLOTS, MAX_N, MAX_NEW, COOL, CASH_BUF, REB_BAND, LIMIT_DAYS = 5, 6, 3, 10, 0.02, 0.03, 5   # 공격(2026-12-29): 슬롯 6→5·최대 8→6·신규 2→3
CAP_W, CAP_TO = 0.20, 0.18   # 공격: 종목당 비중 상한 20% → 넘으면 18%로 줄임
ROT_RANK, ROT_DAYS = 15, 3   # 교체 매도: ② 순위가 ROT_RANK위 밖에서 ROT_DAYS일 연속이면 손절선 전이라도 상위 종목으로 교체
# nr-v1.4(2026-12-16): 비중 규칙 — ① 섹터 분류로 종목 간 배분, 분할 진입(+1R 확인 후 나머지), 실적 발표 전 축소
SEC_W = {"현 대장": 1.3, "차기 대장": 1.3, "차기 후퇴": 0.7}   # ② '섹터 분류'(① 판정) → 목표 비중 배수
PYR = False                # 분할 진입(절반 → +1R 확인 후 나머지). 시험에서 'REV를 덜 담는 것'과 같은 효과뿐이라 끔(켜려면 True)
EARN_ENTRY, EARN_ADD = 7, 3   # 실적일까지 7일 이내 신규 진입은 절반 더 줄임 · 3일 이내엔 추가 매수 미룸
ADD_CAP = 0.12             # 추가 매수 뒤 종목 비중이 이 값을 넘지 않게
V14_FROM = "2026-12-17"    # 이 날짜 이후 처음 산 종목만 분할 진입 대상(그 전 보유분은 이미 한 자리 다 채움)
# nr-v1.5(2026-12-16): 보유 종목도 섹터 강등에 대응 — ② '섹터 분류'가 차기 후퇴(배수<1)로 바뀌면
#   보유분이 '한 자리 × 배수'보다 25% 넘게 크면 그 값까지 줄임(25% 띠: 판정이 오가도 매일 사고팔지 않게)
SEC_HOLD, SEC_BAND = True, 0.25

import re
UNMD = lambda s: re.sub(r'\\([\\`*_{}\[\]()#+\-.!|~<>])', r'\1', s) if isinstance(s, str) else s   # Notion view 조회의 마크다운 이스케이프 되돌리기
clean = lambda rows: [{k: UNMD(v) for k, v in r.items()} for r in rows]
bk = json.load(open(BOOK)); rk = json.load(open(RANK)); mk = json.load(open(MKT))
bk = {k: clean(v) for k, v in bk.items()}
if "results" in rk:
    rk["results"] = clean(rk["results"])
sc = pd.read_csv(f"{DATA}/screen.csv").set_index("ticker")
D = mk["asof"]
o = pd.read_parquet(f"{STORE}/ohlcv.parquet", columns=["date", "ticker", "open", "low", "close"])
o["date"] = o["date"].astype(str).str[:10]
bars = o[o.date == D].set_index("ticker")
FX = float(sc.loc["KRW=X", "close"])
r2 = lambda x, n=2: None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)
pid = lambda url: url.rstrip("/").split("/")[-1].split("?")[0]
num = lambda x: 0.0 if x in (None, "") else float(x)

rank_rows = {}
if "results" in rk:      # ② REV 후보 DB SQL 결과(리포터 ③은 이것을 넘김)
    for r in rk["results"]:
        fl = r.get("주의")
        if isinstance(fl, str):
            try:
                fl = json.loads(fl)
            except Exception:
                fl = [x for x in fl.split(",") if x]
        rank_rows[r.get("티커")] = {**r, "주의": fl or []}
else:                    # nr_rank.py 결과(plan) 직접
    for x in rk["updates"] + rk["creates"]:
        p = x.get("properties", x); t = x.get("티커") or p.get("티커")
        rank_rows[t] = p

if not any(r.get("상태") in ("🟢 TOP5", "🔵 후보", "🟡 탈락 경고") for r in rank_rows.values()):
    sys.exit("② 후보가 0행 — ② 읽기 실패 의심(보유 종목을 잘못 팔지 않도록 중단)")

fills = sorted(bk.get("fills", []), key=lambda r: (r.get("date:체결일:start") or "", r.get("기록") or ""))
real = any(r.get("구분") == "입금" and "가상" not in (r.get("메모") or "") for r in fills)
mode = "실제" if real else "가상"
new_fills, order_updates, order_creates = [], [], []
if mode == "가상" and not any(r.get("구분") == "입금" for r in fills):
    f0 = {"기록": f"{D[5:].replace('-', '/')} 입금(가상)", "date:체결일:start": D, "date:체결일:is_datetime": 0, "구분": "입금",
          "금액(원)": PRINCIPAL, "적용 환율": FX, "메모": "가상 원금(실제 입금 기록이 생기면 실제 모드로 바뀜)"}
    new_fills.append(f0); fills.append(f0)

# ---------- 어제 주문 처리 ----------
for od in bk.get("orders", []):
    if od.get("상태") != "대기":
        continue
    t, side, q = od.get("티커"), od.get("주문"), num(od.get("수량"))
    lim = od.get("지정가(USD)"); exp = (od.get("date:유효 기한:start") or D)
    od_day = od.get("date:기준일:start") or ""
    if mode == "실제":
        hit = any(f.get("티커") == t and f.get("구분") == side and (f.get("date:체결일:start") or "") > od_day for f in fills)
        if hit:
            order_updates.append({"page_id": pid(od["url"]), "properties": {"상태": "체결"}})
        elif exp < D:
            order_updates.append({"page_id": pid(od["url"]), "properties": {"상태": "만료"}})
        continue
    if od_day >= D or t not in bars.index:
        continue
    b = bars.loc[t]
    px = None
    if lim in (None, ""):
        px = float(b.open)
    elif side == "매수" and float(b.low) <= float(lim):
        px = min(float(b.open), float(lim))
    elif side == "매도" and float(b.open) >= float(lim):
        px = float(b.open)
    if px is not None:
        if side == "매도":   # 보유 수량보다 많이 팔지 않음
            held = sum(num(f.get("수량")) * (1 if f.get("구분") == "매수" else -1) for f in fills if f.get("티커") == t and f.get("구분") in ("매수", "매도"))
            q = min(q, held)
        if q > 1e-6:
            f1 = {"기록": f"{D[5:].replace('-', '/')} {side} {t}", "date:체결일:start": D, "date:체결일:is_datetime": 0, "티커": t,
                  "구분": side, "수량": round(q, 6), "체결가(USD)": round(px, 4), "적용 환율": FX, "수수료(USD)": round(q * px * 0.0025, 4),
                  "메모": f"가상 체결({'시가' if lim in (None, '') else '지정가'}) · 주문 {od.get('기록')}"}
            new_fills.append(f1); fills.append(f1)
        order_updates.append({"page_id": pid(od["url"]), "properties": {"상태": "체결" if q > 1e-6 else "취소"}})
    elif exp <= D:
        order_updates.append({"page_id": pid(od["url"]), "properties": {"상태": "만료"}})

# ---------- 체결 기록 → 보유·현금 ----------
pos, cash, dep_krw, first_dep = {}, 0.0, 0.0, None
last_sell = {}
realized_cum, realized_total = {}, 0.0   # 종목별 누적 실현손익(USD) · 전체 실현손익(USD)
for f in fills:
    k, t = f.get("구분"), f.get("티커")
    if k == "입금":
        fx = num(f.get("적용 환율")) or FX
        usd = num(f.get("체결가(USD)")) or num(f.get("금액(원)")) / fx
        cash += usd; dep_krw += num(f.get("금액(원)")) or usd * fx; first_dep = first_dep or f.get("date:체결일:start")
    elif k == "출금":
        fx = num(f.get("적용 환율")) or FX
        usd = num(f.get("체결가(USD)")) or num(f.get("금액(원)")) / fx
        cash -= usd; dep_krw -= num(f.get("금액(원)")) or usd * fx
    elif k in ("매수", "매도"):
        q, px, fee = num(f.get("수량")), num(f.get("체결가(USD)")), num(f.get("수수료(USD)"))
        p = pos.setdefault(t, dict(q=0.0, cost=0.0, first=f.get("date:체결일:start")))
        if k == "매수":
            p["cost"] += q * px + fee; p["q"] += q; cash -= q * px + fee
            if p["q"] - q <= 1e-9:
                p["first"] = f.get("date:체결일:start"); p["nbuy"] = 0; p["px0"] = px
            p["nbuy"] = p.get("nbuy", 0) + 1
        else:
            avg = p["cost"] / p["q"] if p["q"] > 0 else 0
            rpnl = (px - avg) * q - fee          # 이번 매도의 확정(실현)손익 — 평균단가 기준
            f["실현손익(USD)"] = round(rpnl, 2)
            f["실현손익(원)"] = round(rpnl * (num(f.get("적용 환율")) or FX), 0)
            f["실현수익률(%)"] = round((px / avg - 1) * 100, 2) if avg else 0
            realized_cum[t] = realized_cum.get(t, 0.0) + rpnl
            realized_total += rpnl
            p["cost"] -= avg * q; p["q"] -= q; cash += q * px - fee
            last_sell[t] = f.get("date:체결일:start")
    elif k == "배당":
        cash += num(f.get("체결가(USD)"))
pos = {t: p for t, p in pos.items() if p["q"] > 1e-6}
price = lambda t: float(sc.loc[t, "close"]) if t in sc.index else None
val = {t: p["q"] * (price(t) or 0) for t, p in pos.items()}
E = cash + sum(val.values())
core, mult = mk["core_share"], mk["buy_mult"]

# ---------- 장부 메모(손절선·최고가·부분익절) ----------
hrows = {r.get("기록"): r for r in bk.get("holdings", [])}
memo = {}
for r in bk.get("holdings", []):
    try:
        memo[r.get("티커")] = json.loads(r.get("엔진 메모") or "{}")
    except Exception:
        memo[r.get("티커")] = {}

# 기간 수익·낙폭
bal = sorted(bk.get("balance", []), key=lambda r: r.get("date:기준일:start") or "")
peak = max([num(r.get("총평가(원)")) for r in bal if (r.get("date:기준일:start") or "") < D] + [E * FX])
dd = (E * FX / peak - 1) * 100 if peak else 0
ret_krw = (E * FX / dep_krw - 1) * 100 if dep_krw else 0
spy_since = spy_since_usd = None
dep_usd = sum((num(f.get("체결가(USD)")) or num(f.get("금액(원)")) / (num(f.get("적용 환율")) or FX)) * (1 if f.get("구분") == "입금" else -1)
              for f in fills if f.get("구분") in ("입금", "출금"))
ret_usd = (E / dep_usd - 1) * 100 if dep_usd else 0
unreal = sum(val[t] - pos[t]["cost"] for t in pos)   # 미실현 평가손익(USD) = 보유 시가 − 남은 원가
fx_gain_krw = dep_usd * FX - dep_krw                  # 환차손익(원): 원금을 지금 환율로 보면 생기는 차이
#   원화 총손익 = 평가손익(원) + 실현손익(원) + 환차손익(원)  [평가·실현은 현재 환율로 환산]
if first_dep:
    s = o[(o.ticker == "SPY") & (o.date >= first_dep)].sort_values("date")
    if len(s) >= 1:
        fx0 = next((num(f.get("적용 환율")) for f in fills if f.get("구분") == "입금" and num(f.get("적용 환율"))), FX)
        spy_usd = float(s.close.iloc[-1]) / float(s.close.iloc[0])
        spy_since = (spy_usd * FX / fx0 - 1) * 100          # 원화 기준(계좌 수익률과 같은 잣대)
        spy_since_usd = (spy_usd - 1) * 100
if ret_krw <= -10:
    mult = 0.0

# ---------- 비중 도우미(nr-v1.4) ----------
def earn_within(rr, days):
    """② 실적일이 오늘부터 days일 안이면 그 날까지 남은 일수, 아니면 None"""
    e = (rr.get("date:실적일:start") or "")[:10]
    if not e:
        return None
    n = (pd.Timestamp(e) - pd.Timestamp(D)).days
    return n if 0 <= n <= days else None

def sec_w(rr):
    return SEC_W.get(rr.get("섹터 분류") or "-", 1.0)

# ---------- 신호 ----------
slot_hold = E * (1 - core) / SLOTS   # 보유 종목 비중 조정 기준 한 자리(오늘 ① 코어 비중 기준)
signals, orders = {}, []
rev_hold = [t for t in pos if t != "SPY"]
for t in rev_hold:
    p, c = pos[t], price(t)
    m = memo.get(t, {})
    entry = p["cost"] / p["q"]
    stp = m.get("stop_pct") or (rank_rows.get(t, {}).get("손절폭(%)") or 15.0)
    pk = max(m.get("peak", entry), c or entry)
    ret = (c / entry - 1) * 100 if c else 0
    base = p.get("px0") if p.get("nbuy", 1) >= 2 and (p["first"] or "") >= V14_FROM else entry   # 분할 진입 뒤에도 손절은 첫 매수가 기준
    stop_px = base * (1 - stp / 100)
    gain_pk = (pk / base - 1) * 100            # 고점 기준 최대 수익(%)
    if gain_pk >= stp:                          # +1R: 손절선을 최소 본전까지 올림
        stop_px = max(stop_px, base)
    if gain_pk >= 2 * stp:                       # +2R 이상: 고점 대비 이익의 절반을 지키며 따라 올림(트레일링 = 꺾이면 큰 결정수익 실현)
        stop_px = max(stop_px, base * (1 + gain_pk * 0.5 / 100))
    rr = rank_rows.get(t, {})
    st, fl = rr.get("상태", "⚫ 제외"), rr.get("주의", [])
    rank_now = num(rr.get("순위")) or 999
    rk_out = (m.get("rk_out", 0) + 1) if rank_now > ROT_RANK else 0   # ② 순위가 ROT_RANK위 밖인 연속 일수
    sig, why, q = "유지", "", 0.0
    if c and c <= stop_px:
        sig, why, q = "전량 매도", f"손절선 {stop_px:.2f} 이탈(수익 {ret:+.1f}%)", p["q"]
    elif st in ("🔴 탈락", "⚫ 제외"):
        sig, why, q = "전량 매도", f"② {st}: {rr.get('한 줄 판단', '')[:60]}", p["q"]
    elif rk_out >= ROT_DAYS:
        sig, why, q = "교체 매도", f"교체: ② 순위 {int(rank_now)}위(>{ROT_RANK}위 {rk_out}일 연속) → 상위 종목으로", p["q"]
    elif not m.get("partial") and ret >= 2 * stp and "추정치 정체" in fl:
        sig, why, q = "절반 익절", f"+{ret:.1f}% ≥ 2R({2 * stp:.0f}%) · 추정치 정체", p["q"] / 2
    elif c and E > 0 and val.get(t, 0.0) > CAP_W * E:
        sig, why, q = "비중 축소", f"계좌의 {val[t] / E * 100:.0f}% > 상한 {CAP_W * 100:.0f}% → {CAP_TO * 100:.0f}%로", (val[t] - CAP_TO * E) / c
    elif SEC_HOLD and c and sec_w(rr) < 1 and val.get(t, 0.0) > slot_hold * sec_w(rr) * (1 + SEC_BAND):
        tv = slot_hold * sec_w(rr)
        sig, why, q = "비중 축소", (f"① 섹터 {rr.get('섹터 분류')}로 강등 → 한 자리×{sec_w(rr)} = {tv / E * 100:.1f}%로"
                                 f"(현재 {val[t] / E * 100:.1f}%)"), (val[t] - tv) / c
    elif st == "🟡 탈락 경고":
        why = f"② 탈락 경고 {rr.get('탈락 경고', '')} — 추가 매수 없음"
    added = not PYR or (p["first"] or "") < V14_FROM or p.get("nbuy", 1) >= 2   # 매매 기록 기준(매수 2번 이상 = 채움 끝)
    signals[t] = dict(sig=sig, why=why, stop_px=stop_px, peak=pk, stop_pct=stp, ret=ret, entry=entry, rk_out=rk_out,
                      partial=bool(m.get("partial")) or sig == "절반 익절", since=p["first"], added=added,
                      can_add=(sig == "유지" and not added and c and (c / base - 1) * 100 >= stp and st in ("🟢 TOP5", "🔵 후보")
                               and "추격 주의" not in fl and not earn_within(rr, EARN_ADD)))
    if q > 0:
        orders.append(dict(t=t, side="매도", q=q, lim=None, why=f"{sig}: {why}"))

# 매수
rev_val_after = sum(val[t] for t in rev_hold) - sum(o_["q"] * price(o_["t"]) for o_ in orders)
n_after = len(rev_hold) - sum(1 for o_ in orders if signals[o_["t"]]["sig"] in ("전량 매도", "교체 매도"))
slot = E * (1 - core) / SLOTS
room = E * (1 - core) - rev_val_after
pending = {od.get("티커") for od in bk.get("orders", []) if od.get("상태") == "대기" and od.get("주문") == "매수"}
# 아직 안 끝난 매수 주문(대기)은 이미 쓴 돈·찬 자리로 본다
done = {x["page_id"] for x in order_updates}
open_buys = [od for od in bk.get("orders", []) if od.get("상태") == "대기" and od.get("주문") == "매수" and pid(od["url"]) not in done]
amt_of = lambda od: num(od.get("수량")) * num(od.get("지정가(USD)") or price(od.get("티커")))
held_back = sum(amt_of(od) for od in open_buys) * 1.0025
rev_held_back = sum(amt_of(od) for od in open_buys if od.get("티커") != "SPY")
room -= rev_held_back
n_after += len({od.get("티커") for od in open_buys if od.get("티커") != "SPY" and od.get("티커") not in pos})
# 쓸 수 있는 돈 = 현금 + 오늘 매도 + 코어 최소를 넘는 SPY − 대기 매수
budget = (cash + sum(o_["q"] * price(o_["t"]) for o_ in orders if o_["side"] == "매도")
          + max(0.0, val.get("SPY", 0.0) - E * core) - held_back - E * CASH_BUF)
cands = sorted([(t, p) for t, p in rank_rows.items() if p.get("상태") == "🟢 TOP5" and p.get("매수 판단") in ("✅ 매수 가능", "⏳ 눌림 대기")],
               key=lambda x: x[1].get("순위") or 99)
fill = set()   # 빈자리 채움(🔵 후보 8위 안·주의 없음) — ② '🪑 빈자리 후보'와 같은 조건
if n_after < 5:
    extra = sorted([(t, p) for t, p in rank_rows.items() if p.get("상태") == "🔵 후보" and (p.get("순위") or 99) <= 8 and not p.get("주의")],
                   key=lambda x: x[1].get("순위") or 99)
    fill = {t for t, _ in extra}
    cands += extra
# 분할 진입 2/2: +1R 확인된 보유 종목을 목표 비중까지 채움(신규보다 먼저 — 이미 맞은 종목)
for t in rev_hold:
    s = signals[t]
    if mult <= 0 or not s.get("can_add") or t in pending:
        continue
    rr, c = rank_rows.get(t, {}), price(t)
    tgt = slot * mult * sec_w(rr)
    amt = min(tgt - pos[t]["cost"], room, budget, ADD_CAP * E - val[t])
    if not c or amt < slot * 0.1:
        continue
    orders.append(dict(t=t, side="매수", q=round(amt / c, 6), lim=None,
                       why=f"분할 2/2: +1R 확인(수익 {s['ret']:+.1f}%) · 목표 {tgt / E * 100:.1f}%까지(섹터 {rr.get('섹터 분류') or '-'} ×{sec_w(rr)})"))
    s["added"] = True; room -= amt; budget -= amt * 1.0025
new_n = 0
for t, p in cands:
    if mult <= 0 or new_n >= MAX_NEW or n_after >= MAX_N or min(room, budget) < slot * (0.25 if PYR else 0.5):
        break
    if t in pos or t in pending or (last_sell.get(t) and (pd.Timestamp(D) - pd.Timestamp(last_sell[t])).days < COOL):
        continue
    c = price(t)
    if not c:
        continue
    # 목표 = 한 자리 × ① 신규 배수 × 섹터 배수 · 진입 = 목표 × (분할이면 ½) × (실적 7일 이내면 ½)
    sw, ed = sec_w(p), earn_within(p, EARN_ENTRY)
    amt = min(slot * mult * sw * (0.5 if PYR else 1) * (0.5 if ed is not None else 1), room, budget / 1.0025)
    atr = float(sc.loc[t, "atr20_pct"]) if t in sc.index and not pd.isna(sc.loc[t, "atr20_pct"]) else 3.0
    # 공격(2026-12-29): 기본 시장가로 바로 채움 · 과열/추격 주의 종목만 눌림 지정가(꼭대기 추격 방지)
    chase = ("과열" in (p.get("주의") or [])) or ("추격 주의" in (p.get("주의") or []))
    lim = round(c * (1 - 0.5 * atr / 100), 2) if chase else None
    size_why = " · ".join(x for x in [f"섹터 {p.get('섹터 분류')} ×{sw}" if sw != 1 else "",
                                      "분할 1/2" if PYR else "", f"실적 D-{ed} ×0.5" if ed is not None else ""] if x)
    orders.append(dict(t=t, side="매수", q=round(amt / (lim or c), 6), lim=lim,
                       why=(f"② {p.get('상태')} {p.get('순위')}위 · 🪑 빈자리 채움(REV 5종목 미만·주의 없음)" if t in fill
                            else f"② {p.get('상태')} {p.get('순위')}위 · {p.get('매수 판단')}") + f" · 손절폭 {p.get('손절폭(%)')}%"
                           + (f" · 비중 {amt / E * 100:.1f}%({size_why})" if size_why else "")))
    room -= amt; budget -= amt * 1.0025; new_n += 1; n_after += 1

# SPY 코어: 계좌 − REV(주문 반영) − 현금 2%, 최소 core_share
rev_target = sum(val[t] for t in rev_hold) + sum((1 if x["side"] == "매수" else -1) * x["q"] * ((x["lim"] or price(x["t"])) or 0) for x in orders if x["t"] != "SPY") + rev_held_back
# REV 몫 예약: 보유+대기 매수 후보(TOP5 중 아직 안 산 것) 수만큼 자리를 남겨 SPY를 사고팔며 돌지 않게 함
waiting = sum(1 for t, p in rank_rows.items() if p.get("상태") == "🟢 TOP5" and t not in pos and p.get("매수 판단") != "⚠️ 신규 금지")
reserve = min(E * (1 - core), max(rev_target, slot * min(MAX_N, len(rev_hold) + waiting) * (1 if mult > 0 else 0)))
spy_target = max(E * core, E - reserve - E * CASH_BUF)
spy_now = val.get("SPY", 0.0)
spy_px = price("SPY")
spy_pending = any(od.get("티커") == "SPY" and od.get("상태") == "대기" for od in bk.get("orders", [])) and \
    not any(x.get("page_id") == pid(od["url"]) for od in bk.get("orders", []) if od.get("티커") == "SPY" for x in order_updates)
if not spy_pending and abs(spy_target - spy_now) > E * REB_BAND or (spy_now == 0 and spy_target > E * 0.05):
    d = spy_target - spy_now
    orders.insert(0, dict(t="SPY", side="매수" if d > 0 else "매도", q=round(abs(d) / spy_px, 6), lim=None,
                          why=f"코어 리밸런스: 목표 {spy_target / E * 100:.0f}%(① 최소 {core * 100:.0f}%) · 현재 {spy_now / E * 100:.0f}%"))
# 리밸런스 띠(3%) 안이라 SPY를 안 팔았는데 돈이 모자라면, 모자란 만큼 SPY 매도
usd = lambda x: x["q"] * (x["lim"] or price(x["t"]))
short = (sum(usd(x) for x in orders if x["side"] == "매수") * 1.0025 + held_back
         - cash - sum(usd(x) for x in orders if x["side"] == "매도") * 0.9975)
if short > 0 and not spy_pending and spy_px:
    q = min(short / (spy_px * 0.9975), pos.get("SPY", {}).get("q", 0.0) - sum(x["q"] for x in orders if x["t"] == "SPY" and x["side"] == "매도"))
    if q > 1e-6:
        o_ = next((x for x in orders if x["t"] == "SPY" and x["side"] == "매도"), None)
        if o_: o_["q"] += q
        else: orders.insert(0, dict(t="SPY", side="매도", q=round(q, 6), lim=None, why="대기·신규 매수 대금 마련"))
# 매도 먼저, 그다음 매수
orders.sort(key=lambda x: 0 if x["side"] == "매도" else 1)
# 같은 기준일 재실행(휴장일·데이터 미갱신): 이미 낸 주문이 대기 중이므로 새 주문을 내지 않음(SPY 중복 매수 방지)
rerun = any((r.get("date:기준일:start") or "")[:10] == D for r in bal) or \
        any((od.get("date:기준일:start") or "")[:10] == D for od in bk.get("orders", []))
if rerun:
    orders = []

# ---------- Notion 행 ----------
MD = D[5:].replace("-", "/")
nxt = bday(D, LIMIT_DAYS + 1)
for x in orders:
    pxx = x["lim"] or price(x["t"])
    order_creates.append({"기록": f"{MD} {x['side']} {x['t']}", "date:기준일:start": D, "date:기준일:is_datetime": 0, "티커": x["t"],
                          "주문": x["side"], "수량": round(x["q"], 6), "금액(USD)": r2(x["q"] * pxx), "금액(원)": r2(x["q"] * pxx * FX, 0),
                          "주문 방식": "지정가" if x["lim"] else "시장가(다음 개장)", "지정가(USD)": x["lim"],
                          "date:유효 기한:start": nxt if x["lim"] else bday(D, 1),
                          "date:유효 기한:is_datetime": 0, "이유": x["why"], "상태": "대기", "모드": mode})

h_updates, h_creates = [], []
def put(title, props):
    if title in hrows:
        h_updates.append({"page_id": pid(hrows[title]["url"]), "properties": props})
    else:
        h_creates.append({"기록": title, **props})

base = {"date:기준일:start": D, "date:기준일:is_datetime": 0}
for t, p in pos.items():
    c = price(t); s = signals.get(t, {})
    v = val[t]; entry = p["cost"] / p["q"]
    rr = rank_rows.get(t, {})
    props = {**base, "구분": "코어" if t == "SPY" else "REV", "티커": t, "수량": round(p["q"], 6), "평단(USD)": r2(entry, 4),
             "현재가(USD)": r2(c), "평가(USD)": r2(v), "평가(원)": r2(v * FX, 0), "수익률(%)": r2((c / entry - 1) * 100),
             "비중(%)": r2(v / E * 100, 1), "② 상태": rr.get("상태") if t != "SPY" else "코어",
             "신호": s.get("sig", "유지") if t != "SPY" else next((("리밸런스 " + x["side"]) for x in orders if x["t"] == "SPY"), "유지"),
             "신호 이유": s.get("why") or ("" if t != "SPY" else f"① 코어 최소 {core * 100:.0f}% · {mk['thermo']}"),
             "손절가(USD)": r2(s.get("stop_px")) if t != "SPY" else None, "최고 종가": r2(s.get("peak")) if t != "SPY" else None,
             "부분익절": "__YES__" if s.get("partial") else "__NO__",
             "date:편입일:start": p["first"], "date:편입일:is_datetime": 0,
             "보유일": (pd.Timestamp(D) - pd.Timestamp(p["first"])).days if p["first"] else None,
             "누적 실현손익(USD)": r2(realized_cum.get(t, 0.0)),   # 이 종목에서 지금까지 매도로 확정한 손익
             "엔진 메모": json.dumps({"stop_pct": s.get("stop_pct"), "peak": s.get("peak"), "partial": s.get("partial"), "rk_out": s.get("rk_out", 0)}, ensure_ascii=False) if t != "SPY" else "{}"}
    put(t, props)
for title, r in hrows.items():   # 다 판 종목 → 구분 '정리'
    t = r.get("티커")
    if r.get("구분") in ("코어", "REV") and t not in pos:
        h_updates.append({"page_id": pid(r["url"]), "properties": {**base, "구분": "정리", "수량": 0, "평가(USD)": 0, "평가(원)": 0, "비중(%)": 0,
                                                                   "누적 실현손익(USD)": r2(realized_cum.get(t, 0.0)),
                                                                   "신호": "정리 완료", "신호 이유": f"{last_sell.get(t, D)} 매도 체결 · 누적 실현 {realized_cum.get(t, 0.0):+.2f}달러"}})
rev_sum = sum(val[t] for t in rev_hold)
put("📊 계좌 총계", {**base, "구분": "요약", "평가(USD)": r2(E), "평가(원)": r2(E * FX, 0), "수익률(%)": r2(ret_krw), "비중(%)": 100,
                   "누적 실현손익(USD)": r2(realized_total),
                   "신호 이유": (f"{mode} 모드 · 투입 {dep_krw:,.0f}원 · SPY 코어 {val.get('SPY', 0) / E * 100:.0f}% · REV {rev_sum / E * 100:.0f}% · 현금 {cash / E * 100:.0f}% · 최고 대비 {dd:+.1f}%"
                               f" · 손익(원): 평가 {unreal * FX:+,.0f} / 실현 {realized_total * FX:+,.0f} / 환차 {fx_gain_krw:+,.0f}")})
put("💵 현금", {**base, "구분": "요약", "평가(USD)": r2(cash), "평가(원)": r2(cash * FX, 0), "비중(%)": r2(cash / E * 100, 1),
              "신호 이유": "주문 체결 전 남은 달러(가상 모드는 다음 개장 체결 가정)"})

bal_row = {"기록": f"{MD} 잔고", **base, "총평가(원)": r2(E * FX, 0), "총평가(USD)": r2(E), "투입 원금(원)": r2(dep_krw, 0),
           "수익률(%)": r2(ret_krw), "SPY 같은 기간(%)": r2(spy_since), "코어 비중(%)": r2(val.get("SPY", 0) / E * 100, 1),
           "REV 비중(%)": r2(rev_sum / E * 100, 1), "현금 비중(%)": r2(cash / E * 100, 1), "최고 대비(%)": r2(dd), "환율": FX,
           "종목 수": len(rev_hold), "모드": mode,
           "평가손익(원)": r2(unreal * FX, 0), "실현손익(원)": r2(realized_total * FX, 0), "환차손익(원)": r2(fx_gain_krw, 0),
           "평가손익(USD)": r2(unreal), "실현손익(USD)": r2(realized_total),
           "메모": f"① {mk['regime']} · {mk['thermo']} · 코어 최소 {core * 100:.0f}% · 신규 배수 {mult}"}
bal_update = next(({"page_id": pid(r["url"]), "properties": {k: v for k, v in bal_row.items() if k != "기록"}}
                   for r in bal if r.get("date:기준일:start") == D), None)

# ---------- 알림 ----------
L = [f"[뉴 REV ③] {D} ({mode}) 총 {E * FX:,.0f}원 · 수익 {ret_krw:+.2f}%" + (f" vs SPY(S&P500 지수) {spy_since:+.2f}%" if spy_since is not None else "")
     + f" · 최고 대비 {dd:+.1f}%",
     f"달러 기준: 계좌 {ret_usd:+.2f}%" + (f" vs SPY {spy_since_usd:+.2f}%" if spy_since_usd is not None else "") + f" · 환율 {FX:,.2f}",
     f"손익 구성(원): 평가 {unreal * FX:+,.0f} · 실현 {realized_total * FX:+,.0f} · 환차 {fx_gain_krw:+,.0f}",
     f"구성: SPY 코어 {val.get('SPY', 0) / E * 100:.0f}% · REV {len(rev_hold)}종목 {rev_sum / E * 100:.0f}% · 현금 {cash / E * 100:.0f}%  (① {mk['thermo']}, 코어 최소 {core * 100:.0f}%)"]
for t in sorted(rev_hold, key=lambda t: -signals[t]["ret"]):
    s = signals[t]
    L.append(f"  {t} {s['ret']:+.1f}% · 손절 {s['stop_px']:.2f}" + (f" → {s['sig']}" if s["sig"] != "유지" else ""))
if any(f.get("구분") != "입금" for f in new_fills):
    L.append("가상 체결: " + ", ".join(f"{f.get('구분')} {f.get('티커') or ''} {f.get('수량') or ''}@{f.get('체결가(USD)') or ''}" for f in new_fills if f.get("구분") != "입금"))
if rerun:
    L.append("같은 기준일 재실행(휴장·데이터 미갱신) — 새 주문 없음, 기존 대기 주문 유지")
elif orders:
    L.append("오늘 밤 주문:")
    for x in orders:
        pxx = x["lim"] or price(x["t"])
        L.append(f"  {x['side']} {x['t']} {x['q']:.4f}주(약 {x['q'] * pxx * FX:,.0f}원) {'지정가 ' + str(x['lim']) if x['lim'] else '시장가'} — {x['why']}")
else:
    L.append("오늘 밤 주문 없음")
if mode == "실제":
    L.append("체결되면 ③ 매매 기록에 입력해 주세요(내일 장부에 반영)")
L.append("가상 판단 정보이며 투자 권유가 아닙니다")
plan = dict(asof=D, mode=mode, fills_create=new_fills, orders_create=order_creates, orders_update=order_updates,
            holdings_update=h_updates, holdings_create=h_creates, balance_create=None if bal_update else bal_row, balance_update=bal_update,
            message="\n".join(L), summary=f"③ {D} {mode} {E * FX:,.0f}원 {ret_krw:+.2f}% · 주문 {len(orders)}건",
            checks=dict(E=round(E, 2), cash=round(cash, 2), pos={t: round(v, 2) for t, v in val.items()}))
json.dump(plan, open(OUT, "w"), ensure_ascii=False, indent=1, default=float)
print(plan["summary"])