"""뉴 REV ② 종목 엔진 (v1, 2026-12-07) — 후보 15 · TOP5 · 하루 만에 뒤집히지 않는 상태 관리.

nr-v1.6(2026-12-22): 데이터가 비어서(시총·추정치·애널리스트 수 없음, 오래된 데이터) 대상에서 빠진 후보는 바로 🔴 탈락시키지 않고
  최대 3일(MISS_DAYS) 상태·순위 카운터를 그대로 둔다('데이터 대기 n/3', 신규 매수는 안 함). 데이터가 있는데 조건을 벗어난 경우는 전과 같이 바로 탈락.
nr-v1.3(2026-12-10): 매수 판단 '🪑 빈자리 후보' 추가 — 🔵 후보 중 8위 안·주의 없음(③이 REV 5종목 미만일 때 빈자리 채움으로 사는 종목).
  그동안 TOP5가 아닌 종목은 모두 '👀 관찰'로 표시돼 ③ 주문과 말이 어긋났음. 매수 대상 규칙 자체는 그대로.
nr-v1.2(2026-12-08): 대상 시총 20억→100억 달러↑, 애널리스트 3→10명↑ (2013~2026 주간 시험: 수익 비슷·위험 대비 수익↑·매매 −25%·하위 위험 감소).
  200일선 조건·추정치 이상치 제외는 시험에서 모든 구간 손해라 넣지 않음.
nr-v1.1(2026-12-07): 추정치 변화를 주가 대비로, 30일 상향 0명이면 오름분 0, 섹터는 Yahoo 기준, 펀더멘털 7일 넘으면 '데이터 오래됨'(매수 대신 관찰).
점수(0~100 + 섹터 가감) = REV 70 + 실적 15 + 모멘텀 15  (2026-12-07 시험: 2013~2026 주간, 혼합 'C')
  REV   = 내년 EPS 추정치 30일 변화 30% · 90일 변화 30% · 30일 상향−하향 비율 20% · 90일 목표가 상향−하향 비율 10% · 90일 등급 상향−하향 10%
  실적  = 직전 서프라이즈 50% · 최근 4분기 상회 횟수 50%
  모멘텀 = 6개월(최근 1개월 제외) 수익률
  섹터  = ① 분류 가감(차기 대장 +3 · 현 대장 +1 · 의외 +1 · 차기 후퇴 −3)
  각 항목은 대상 종목 안의 백분위. 평활 점수 S = 0.5×오늘 + 0.5×어제 S (순위는 S로).

대상: 주식 · 시총 50억 달러↑(MCAP_MIN_B) · 20일 평균 거래대금 2천만 달러↑ · 주가 5달러↑ · 이력 120일↑ · 애널리스트 7명↑(N_ANALYST_MIN) · 펀더멘털 21일 이내.
새로 들어오는 조건: 종가 > 50일선 · 30일 추정치 변화 > 0 (시험: 추세 조건이 낙폭을 줄임).

상태(시험: 순위 30위 밖 2주 연속일 때만 빼야 수익 17.6% vs 바로 빼면 10.1%)
  ⚪ 진입 대기 : 순위 12위 안 첫날 → 다음 날도 12위 안이면 🔵 후보(15개 한도)
  🔵 후보      : 후보 15에 들어 있음
  🟢 TOP5      : 5위 안 2일 연속(빈자리면 8위 안 3일 연속) → 들어감. 10위 밖 3일 연속이면 🔵로 내려감(한 번에 한 단계)
  🟡 탈락 경고 : 20위 밖 1~2일째 (n/3)
  🔴 탈락      : 20위 밖 3일 연속, 또는 근거 소멸(30일 추정치 ≤ −3%이면서 하향 > 상향) — 근거 소멸만 즉시
  ⚫ 제외      : 🔴 3일 뒤, 또는 ⚪가 12위 밖으로 밀림(대시보드에서 숨김, 행은 남김)

사용: python3 -I nr_rank.py ROWS_JSON DATA_DIR STORE_DIR MARKET_JSON OUT_JSON
ROWS_JSON = ② 후보 DB SQL 결과 {"results":[{url, 티커, 상태, 엔진 메모}, ...]}
"""
import json, sys, os, math
from datetime import date, timedelta
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import themes_of, SECTORS  # noqa: E402

ROWS, DATA, STORE, MKT, OUT = sys.argv[1:6]
VERSION = "nr-v1.6"
MCAP_MIN_B, N_ANALYST_MIN = 5, 7   # 공격 프로필(2026-12-29): 중형주까지 허용(시총 $5B·애널 7명). fund_age·50일선 게이트는 유지
N_LIST, N_TOP, IN_RANK, OUT_RANK, OUT_DAYS = 15, 7, 12, 20, 3   # 공격(2026-12-29): TOP 5→7, 탈락 30위/5일→20위/3일
CAP_LIST, CAP_TOP = 4, 3   # 한 섹터 최대: 후보 15 안 4개, TOP 안 3개(공격: 2→3, 대장 섹터 집중 허용)
MISS_DAYS = 3   # nr-v1.6: 데이터가 빈 후보를 탈락시키기 전에 기다리는 날 수
TOP_IN, TOP_FILL, TOP_OUT_RANK, TOP_OUT_DAYS = 5, 8, 10, 3

import re
UNMD = lambda s: re.sub(r'\\([\\`*_{}\[\]()#+\-.!|~<>])', r'\1', s) if isinstance(s, str) else s   # Notion view 조회의 마크다운 이스케이프(\{ \_ 등) 되돌리기
rows = [{k: UNMD(v) for k, v in r.items()} for r in json.load(open(ROWS))["results"]]
mk = json.load(open(MKT))
sc = pd.read_csv(f"{DATA}/screen.csv")
fu = pd.read_parquet(f"{STORE}/fundamentals.parquet", columns=["ticker", "fetched", "quote_type", "yf_sector", "eps_est_1y"])
D = mk["asof"]
Dd = date.fromisoformat(D)
sc = sc.merge(fu, on="ticker", how="left")
# 섹터 바로잡기: 목록 출처의 섹터가 Yahoo 섹터와 다르면 Yahoo 기준(예: PRCH 보험인데 XLK, PAYC 소프트웨어인데 XLI)
YF2ETF = {"Technology": "XLK", "Communication Services": "XLC", "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
          "Energy": "XLE", "Financial Services": "XLF", "Healthcare": "XLV", "Industrials": "XLI", "Basic Materials": "XLB",
          "Real Estate": "XLRE", "Utilities": "XLU"}
sc["sector_etf"] = sc["yf_sector"].map(YF2ETF).fillna(sc["sector_etf"])
sc["fund_age"] = (pd.Timestamp(D) - pd.to_datetime(sc["fetched"], errors="coerce")).dt.days
ETFS = {e for _, e in SECTORS} | {"SPY", "KRW=X", "RSP", "IWM", "EEM", "HYG", "LQD", "SHY", "IEF", "TLT", "UUP", "GLD", "USO", "CPER", "VIXY"}
sec_info = {s["etf"]: s for s in mk["sectors"]}
spy_rs21 = {s["etf"]: s["rs21"] for s in mk["sectors"]}


def nz(x):
    return x is not None and not (isinstance(x, float) and math.isnan(x))


u = sc[(~sc.ticker.isin(ETFS)) & (sc.quote_type.fillna("EQUITY") != "ETF") & (sc.mcap_b.fillna(0) >= MCAP_MIN_B)
       & (sc.avg_dollar_vol_20d.fillna(0) >= 2e7) & (sc.close.fillna(0) >= 5) & (sc.history_days.fillna(0) >= 120)
       & (sc.n_analysts.fillna(0) >= N_ANALYST_MIN) & (sc.fund_age.fillna(999) <= 21) & sc.eps_1y_chg_30d_pct.notna()
       & (~sc.stale.fillna(False).astype(bool))].copy()
pr = lambda s: s.rank(pct=True) * 100
f = lambda c: u[c].fillna(0)
u["rev_net30"] = (f("rev_1y_up30") - f("rev_1y_down30")) / (f("rev_1y_up30") + f("rev_1y_down30") + 2)
u["pt_net90"] = (f("pt_raise_90d") - f("pt_cut_90d")) / (f("pt_raise_90d") + f("pt_cut_90d") + 2)
u["ud_net90"] = f("upgrade_90d") - f("downgrade_90d")
# 추정치 변화는 '주가 대비'로 잰다(nr-v1.1, 2026-12-07 사용자 승인): EPS가 0에 가까운 회사의 변화율 착시를 없앰.
#   변화량 = 지금 내년 EPS − 30(90)일 전 내년 EPS, 점수 = 변화량 ÷ 주가 × 100(이익수익률 변화, %p)
#   30일 상향 애널리스트가 0명인데 추정치가 오른 경우(애널리스트 구성 변화 등 데이터 착시)는 오름분을 0으로 봄.
def _px_chg(chg):
    prior = u.eps_est_1y / (1 + chg / 100)
    return ((u.eps_est_1y - prior) / u.close * 100).where(u.eps_est_1y.notna() & chg.notna())
no_up = (f("rev_1y_up30") < 1)
c30 = u.eps_1y_chg_30d_pct.where(~(no_up & (u.eps_1y_chg_30d_pct > 0)), 0.0)
c90 = u.eps_1y_chg_90d_pct.fillna(0).where(~(no_up & (u.eps_1y_chg_90d_pct.fillna(0) > 0)), 0.0)
u["rev_px30"] = _px_chg(c30).fillna(0).clip(-5, 5)
u["rev_px90"] = _px_chg(c90).fillna(0).clip(-8, 8)
u["REV"] = (0.3 * pr(u.rev_px30) + 0.3 * pr(u.rev_px90)
            + 0.2 * pr(u.rev_net30) + 0.1 * pr(u.pt_net90) + 0.1 * pr(u.ud_net90))
u["EARN"] = 0.5 * pr(u.last_surprise_pct.fillna(u.last_surprise_pct.median()).clip(-50, 50)) + 0.5 * pr(u.beats_4q.fillna(2))
u["MOM"] = pr(u.ret_6m_ex1m_pct.fillna(0))


def tilt_of(r):
    ets = {str(r.sector_etf)} | themes_of(r.yf_industry)
    vals = [mk["tilt"].get(e, 0) for e in ets]
    return int(max(-3, min(3, (min(vals) if min(vals) < 0 else max(vals)) if vals else 0)))


def cat_of(r):
    ets = [str(r.sector_etf)] + sorted(themes_of(r.yf_industry))
    cats = [sec_info[e]["cat"] for e in ets if e in sec_info and sec_info[e]["cat"] != "-"]
    return cats[0] if cats else "-"


u["tilt"] = u.apply(tilt_of, axis=1)
u["R"] = (0.70 * u.REV + 0.15 * u.EARN + 0.15 * u.MOM + u.tilt).round(2)

# ---------- 어제 상태 ----------
prev = {}
for r in rows:
    t = r.get("티커")
    if not t:
        continue
    try:
        m = json.loads(r.get("엔진 메모") or "{}")
    except Exception:
        m = {}
    st0 = r.get("상태") or "⚫ 제외"
    if m.get("d") == D and isinstance(m.get("y"), dict):   # 같은 기준일 재실행: 어제 값으로 되돌려 다시 계산(중복 계산 방지)
        st0, m = m["y"].get("st", st0), dict(m["y"].get("m", {}))
    prev[t] = dict(url=r["url"], st=st0, m=m)
ACTIVE = ("🟢 TOP5", "🔵 후보", "🟡 탈락 경고")
boot = not any(p["st"] in ACTIVE for p in prev.values())

u["S"] = u.apply(lambda r: round(0.5 * r.R + 0.5 * prev[r.ticker]["m"]["S"], 2)
                 if (r.ticker in prev and prev[r.ticker]["st"] != "⚫ 제외" and nz(prev[r.ticker]["m"].get("S"))) else r.R, axis=1)
# 순위 = '들어올 자격'(종가 > 50일선 · 30일 추정치 > 0)이 있거나 이미 추적 중인 종목 안에서의 순서
tracked = {t for t, p in prev.items() if p["st"] != "⚫ 제외"}
u["ok"] = (u.close > u.sma50) & (u.eps_1y_chg_30d_pct > 0)
u = u.sort_values("S", ascending=False).reset_index(drop=True)
mask = u.ok | u.ticker.isin(tracked)
u["rank"] = 9999
u.loc[mask, "rank"] = np.arange(1, int(mask.sum()) + 1)
U = u.set_index("ticker")
scx = sc.set_index("ticker")


def gate(t):
    r = U.loc[t]
    return bool(r.close > r.sma50 and r.eps_1y_chg_30d_pct > 0)


def hard(t):
    if t not in U.index:
        return "데이터 제외(대상 조건 밖 또는 펀더멘털 오래됨)"
    r = U.loc[t]
    if r.eps_1y_chg_30d_pct <= -3 and (r.rev_1y_down30 or 0) > (r.rev_1y_up30 or 0):
        return f"근거 소멸: 30일 추정치 {r.eps_1y_chg_30d_pct:+.1f}%, 상향 {int(r.rev_1y_up30 or 0)}/하향 {int(r.rev_1y_down30 or 0)}"
    return None


def data_missing(t):
    """조건을 벗어난 것이 아니라 데이터 자체가 없는지"""
    if t in U.index:
        return False
    if t not in scx.index:
        return True
    r = scx.loc[t]
    return bool(any(not nz(r.get(c)) for c in ("close", "mcap_b", "n_analysts", "eps_1y_chg_30d_pct", "fund_age"))
                or r.fund_age > 21 or str(r.get("stale")) == "True")


new = {}   # t -> dict(st, m, why)
# ---------- 기존 추적 종목 ----------
for t, p in prev.items():
    st, m = p["st"], dict(p["m"])
    if st == "⚫ 제외":
        continue
    if st in ACTIVE and data_missing(t) and m.get("miss", 0) < MISS_DAYS:   # nr-v1.6: 상태·카운터 그대로 두고 기다림
        m["miss"] = m.get("miss", 0) + 1
        m["d"], m["y"] = D, {"st": st, "m": {k: v for k, v in p["m"].items() if k not in ("y",)}}
        new[t] = dict(st=st, m=m, why=f"데이터 대기 {m['miss']}/{MISS_DAYS}일(값이 비어 직전 상태 유지)", prev=st)
        continue
    m.pop("miss", None)
    rk = int(U.loc[t, "rank"]) if t in U.index else 9999
    m["S"] = float(U.loc[t, "S"]) if t in U.index else m.get("S")
    m["hist"] = (m.get("hist", []) + [m["S"]])[-6:]
    m["rank"] = rk
    m["t5"] = m.get("t5", 0) + 1 if rk <= TOP_IN else 0
    m["t8"] = m.get("t8", 0) + 1 if rk <= TOP_FILL else 0
    m["tout"] = m.get("tout", 0) + 1 if rk > TOP_OUT_RANK else 0
    m["out"] = m.get("out", 0) + 1 if rk > OUT_RANK else 0
    m["in"] = m.get("in", 0) + 1 if rk <= IN_RANK else 0
    why = None
    if st == "🔴 탈락":
        m["red"] = m.get("red", 0) + 1
        st2 = "⚫ 제외" if m["red"] >= 3 else "🔴 탈락"
        why = m.get("why_out")
    elif st == "⚪ 진입 대기":
        st2 = "⚪ 진입 대기" if (m["in"] >= 1 and t in U.index and gate(t)) else "⚫ 제외"
    else:
        h = hard(t)
        if h:
            st2, why = "🔴 탈락", h
            m["red"], m["why_out"] = 0, h
        elif m["out"] >= OUT_DAYS:
            st2 = "🔴 탈락"; why = f"순위 {OUT_RANK}위 밖 {OUT_DAYS}일 연속"
            m["red"], m["why_out"] = 0, why
        elif m["out"] >= 1:
            st2 = "🟡 탈락 경고"
        elif st == "🟢 TOP5" and m["tout"] < TOP_OUT_DAYS:
            st2 = "🟢 TOP5"
        else:
            st2 = "🔵 후보"
    m["d"], m["y"] = D, {"st": st, "m": {k: v for k, v in p["m"].items() if k not in ("y",)}}
    new[t] = dict(st=st2, m=m, why=why, prev=st)

# ---------- 새로 들어올 종목 ----------
secn = lambda ts: pd.Series([str(scx.loc[x, "sector_etf"]) for x in ts if x in scx.index]).value_counts().to_dict() if ts else {}
nb = 0
for r in u[u["rank"] <= (60 if boot else IN_RANK)].sort_values("rank").itertuples():
    t = r.ticker
    if boot and (nb >= N_LIST or secn([x for x, v in new.items() if v["st"] in ACTIVE]).get(str(r.sector_etf), 0) >= CAP_LIST):
        continue
    if t in new and new[t]["st"] != "⚫ 제외":
        continue
    if not gate(t):
        continue
    m = dict(S=float(r.S), hist=[float(r.S)], rank=int(r.rank), in_=1)
    m.update(t5=1 if r.rank <= TOP_IN else 0, t8=1 if r.rank <= TOP_FILL else 0, tout=0, out=0, **{"in": 2 if boot else 1})
    m["d"], m["y"] = D, {"st": prev.get(t, {}).get("st", "⚫ 제외"), "m": {k: v for k, v in prev.get(t, {}).get("m", {}).items() if k != "y"}}
    new[t] = dict(st="🔵 후보" if boot else "⚪ 진입 대기", m=m, why=None, prev=prev.get(t, {}).get("st", "(신규)"))
    if boot:
        nb += 1
        new[t]["m"].update(t5=2, since=D, p0=float(r.close))

# ⚪ → 🔵 (15개 한도, 점수 순)
act = [t for t, v in new.items() if v["st"] in ACTIVE]
wait = sorted([t for t, v in new.items() if v["st"] == "⚪ 진입 대기" and v["m"]["in"] >= 2], key=lambda t: -new[t]["m"]["S"])
for t in wait:
    if len(act) >= N_LIST:
        break
    if secn(act).get(str(scx.loc[t, "sector_etf"]), 0) >= CAP_LIST:
        continue
    new[t]["st"] = "🔵 후보"; new[t]["m"].update(since=D, p0=float(U.loc[t, "close"])); act.append(t)

# 🟢 TOP5 채우기: 기존 TOP 유지 → 5위 안 2일 연속 → (빈자리) 8위 안 3일 연속
tops = [t for t in act if new[t]["st"] == "🟢 TOP5"]
cand = sorted([t for t in act if new[t]["st"] == "🔵 후보" and new[t]["m"].get("t5", 0) >= 2], key=lambda t: new[t]["m"]["rank"])
cand += sorted([t for t in act if new[t]["st"] == "🔵 후보" and new[t]["m"].get("t5", 0) < 2 and new[t]["m"].get("t8", 0) >= 3],
               key=lambda t: new[t]["m"]["rank"])
for t in cand:
    if len(tops) >= N_TOP:
        break
    if secn(tops).get(str(scx.loc[t, "sector_etf"]), 0) >= CAP_TOP:
        continue
    new[t]["st"] = "🟢 TOP5"; tops.append(t)
if len(tops) > N_TOP:  # 기존 TOP이 넘치면(안 생기지만 방어) 순위 나쁜 것부터 🔵
    for t in sorted(tops, key=lambda t: new[t]["m"]["rank"])[N_TOP:]:
        new[t]["st"] = "🔵 후보"

# ---------- 주의 표시 · 매수 판단 ----------
def flags_of(t):
    r = scx.loc[t]; fl = []
    ne = r.get("next_earnings")
    if isinstance(ne, str) and ne[:10] >= D and (date.fromisoformat(ne[:10]) - Dd).days <= 5:
        fl.append("실적 임박")
    if (r.rsi14 or 0) >= 75 or (nz(r.vs_sma20_pct) and nz(r.atr20_pct) and r.vs_sma20_pct > 2 * r.atr20_pct):
        fl.append("과열")
    if nz(r.eps_1y_chg_30d_pct) and r.eps_1y_chg_30d_pct <= 0:
        fl.append("추정치 정체")
    ets = [str(r.sector_etf)] + sorted(themes_of(r.yf_industry))
    if any(sec_info.get(e, {}).get("cat") == "차기 후퇴" for e in ets):
        fl.append("섹터 후퇴")
    if nz(spy_rs21.get(str(r.sector_etf))) and spy_rs21[str(r.sector_etf)] > 3:
        fl.append("추격 주의")
    if (nz(r.fund_age) and r.fund_age > 7) or data_missing(t):
        fl.append("데이터 오래됨")
    if r.close < r.sma50:
        fl.append("50일선 아래")
    if nz(r.target_upside_pct) and r.target_upside_pct < 0:
        fl.append("목표가 넘음")
    return fl


def action(st, fl, rank=None):
    if st == "🔴 탈락":
        return "⛔ 정리"
    if st == "🟡 탈락 경고":
        return "⚠️ 신규 금지"
    if st == "🟢 TOP5":
        if "실적 임박" in fl:
            return "⏸ 실적 후"
        if "데이터 오래됨" in fl:
            return "👀 관찰"
        if {"과열", "추격 주의", "50일선 아래", "목표가 넘음"} & set(fl):
            return "⏳ 눌림 대기"
        return "✅ 매수 가능"
    if st == "🔵 후보" and rank is not None and rank <= TOP_FILL and not fl:
        return "🪑 빈자리 후보"   # nr-v1.3: ③이 REV 5종목 미만이면 사는 종목(nr_book.py 빈자리 채움과 같은 조건)
    return "👀 관찰"


def r2(x, n=2):
    return None if not nz(x) else round(float(x), n)


updates, creates, snaps = [], [], []
order = {"🟢 TOP5": 0, "🔵 후보": 1, "🟡 탈락 경고": 2, "🔴 탈락": 3, "⚪ 진입 대기": 4, "⚫ 제외": 5}
for t, v in sorted(new.items(), key=lambda kv: (order[kv[1]["st"]], kv[1]["m"].get("rank", 9999))):
    st, m = v["st"], v["m"]
    if st != v["prev"]:
        m["st_since"] = D
    hidden = st == "⚫ 제외"
    if t not in scx.index:
        props = {"상태": st, "date:기준일:start": D, "date:기준일:is_datetime": 0, "엔진 메모": json.dumps(m, ensure_ascii=False),
                 "한 줄 판단": v["why"] or "데이터 없음"}
    else:
        r = scx.loc[t]; inU = t in U.index
        fl = flags_of(t)
        stop = min(20.0, max(12.0, 3 * (r.atr20_pct or 4)))
        h = m.get("hist", [])
        ne = r.get("next_earnings") if isinstance(r.get("next_earnings"), str) else None
        oneline = (v["why"] + " · " if v["why"] else "") + (
            f"추정치 30일 {r.eps_1y_chg_30d_pct:+.1f}%·90일 {r.eps_1y_chg_90d_pct:+.1f}% · 상향 {int(r.rev_1y_up30 or 0)}/하향 {int(r.rev_1y_down30 or 0)}"
            f" · 목표가 {r.target_upside_pct:+.0f}%" if nz(r.eps_1y_chg_90d_pct) and nz(r.target_upside_pct) else "")
        props = {
            "상태": st, "매수 판단": action(st, fl, m.get("rank")), "순위": m.get("rank") if m.get("rank", 9999) < 9999 else None,
            "점수": r2(m.get("S"), 1), "오늘 점수": r2(U.loc[t, "R"], 1) if inU else None,
            "점수 5일 변화": r2(h[-1] - h[0], 1) if len(h) >= 2 else None,
            "REV 점수": r2(U.loc[t, "REV"], 0) if inU else None, "실적 점수": r2(U.loc[t, "EARN"], 0) if inU else None,
            "모멘텀 점수": r2(U.loc[t, "MOM"], 0) if inU else None,
            "추정치 30일(%)": r2(r.eps_1y_chg_30d_pct), "추정치 90일(%)": r2(r.eps_1y_chg_90d_pct),
            "상향−하향(30일)": int((r.rev_1y_up30 or 0) - (r.rev_1y_down30 or 0)) if nz(r.rev_1y_up30) or nz(r.rev_1y_down30) else None,
            "목표가 여지(%)": r2(r.target_upside_pct, 1), "손절폭(%)": round(stop, 1), "현재가(USD)": r2(r.close),
            "20일 수익(%)": r2(r.ret_21d_pct, 1), "RSI": r2(r.rsi14, 0), "시총(B$)": r2(r.mcap_b, 1),
            "섹터": str(r.sector_etf) if nz(r.sector_etf) else None, "섹터 분류": cat_of(r) if inU else "-",
            "주의": fl, "상태 유지(일)": None if hidden else (Dd - date.fromisoformat(m.get("st_since", D))).days,
            "탈락 경고": f"{m.get('out', 0)}/{OUT_DAYS}" if st == "🟡 탈락 경고" else None,
            "한 줄 판단": oneline, "date:기준일:start": D, "date:기준일:is_datetime": 0,
            "엔진 메모": json.dumps(m, ensure_ascii=False),
        }
        if ne:
            props.update({"date:실적일:start": ne[:10], "date:실적일:is_datetime": 0})
        if m.get("since") and st in ACTIVE:
            props.update({"date:편입일:start": m["since"], "date:편입일:is_datetime": 0,
                          "편입 후(%)": r2((r.close / m["p0"] - 1) * 100, 1) if m.get("p0") else None})
        if not hidden:
            snaps.append({"기록": f"{D[5:].replace('-', '/')} {t}", "티커": t, "상태": st, "매수 판단": props["매수 판단"],
                          "순위": props["순위"], "점수": props["점수"], "오늘 점수": props["오늘 점수"], "현재가(USD)": props["현재가(USD)"],
                          "추정치 30일(%)": props["추정치 30일(%)"], "목표가 여지(%)": props["목표가 여지(%)"],
                          "date:기준일:start": D, "date:기준일:is_datetime": 0})
    if t in prev:
        updates.append({"page_id": prev[t]["url"].rstrip("/").split("/")[-1].split("?")[0], "티커": t, "properties": props})
    elif not hidden:
        creates.append({"티커": t, **props})

# ---------- 요약·알림 ----------
lst = lambda s: [t for t, v in new.items() if v["st"] == s]
top = sorted(lst("🟢 TOP5"), key=lambda t: new[t]["m"]["rank"])
cands = sorted(lst("🔵 후보"), key=lambda t: new[t]["m"]["rank"])
warn = lst("🟡 탈락 경고"); red = [t for t in lst("🔴 탈락") if new[t]["prev"] != "🔴 탈락"]
moves = [f"{t} {v['prev']}→{v['st']}" for t, v in new.items() if v["prev"] != v["st"] and v["st"] not in ("⚫ 제외",) and v["prev"] != "(신규)"]
entr = [t for t, v in new.items() if v["prev"] == "(신규)" and v["st"] != "⚫ 제외"]
L = [f"[뉴 REV ②] {D} 후보 {len(top) + len(cands) + len(warn)}개 · TOP5: " + ", ".join(
    f"{t}({new[t]['m']['rank']}위·{(new[t]['m']['S']):.0f})" for t in top)]
for t in top:
    p = next((x.get("properties", x) for x in updates + creates if x.get("티커") == t), {})
    L.append(f"  {p.get('매수 판단', '')} {t} — {p.get('한 줄 판단', '')}" + (f" ⚑{','.join(p['주의'])}" if p.get("주의") else ""))
if moves:
    L.append("바뀐 것: " + "; ".join(moves[:12]))
if entr and not boot:
    L.append("새로 진입 대기: " + ", ".join(entr[:8]))
if warn:
    L.append("탈락 경고: " + ", ".join(f"{t}({new[t]['m']['out']}/{OUT_DAYS})" for t in warn))
hold_d = [f"{t}({v['m']['miss']}/{MISS_DAYS}일)" for t, v in new.items() if v["m"].get("miss") and v["st"] in ACTIVE]
if hold_d:
    L.append("데이터 대기(탈락 보류): " + ", ".join(hold_d))
if red:
    L.append("탈락: " + "; ".join(f"{t} — {new[t]['why']}" for t in red))
if boot:
    L.append("첫 실행: 오늘 점수 상위 15개로 시작(다음 실행부터 2일 확인 규칙 적용)")
L.append("가상 판단 정보이며 투자 권유가 아닙니다")
plan = dict(version=VERSION, asof=D, updates=updates, creates=creates, snapshots=snaps, message="\n".join(L),
            summary=f"② {D} TOP5 {','.join(top)} · 후보 {len(cands)} · 경고 {len(warn)} · 탈락 {len(red)}",
            top5=top, universe=len(u))
json.dump(plan, open(OUT, "w"), ensure_ascii=False, indent=1, default=float)
print(plan["summary"])