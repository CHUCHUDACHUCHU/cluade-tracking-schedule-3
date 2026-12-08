"""뉴 REV 백테스트용 주간 특징량(2012~2026). 과거 EPS 추정치가 없어 애널리스트 목표가 변경을 REV 대용으로 씀."""
import pandas as pd, numpy as np, sys
LT, OUT, FUND = sys.argv[1], sys.argv[2], sys.argv[3]   # 장기 데이터 폴더, 출력 폴더, fundamentals.parquet
o = pd.read_parquet(f"{LT}/ohlcv_long.parquet"); o["date"] = pd.to_datetime(o.date)
o = o[o.date >= "2011-06-01"]
pv = lambda c: o.pivot(index="date", columns="ticker", values=c).sort_index().astype("float32")
CL, OP, HI, LO, AC, VO = pv("close"), pv("open"), pv("high"), pv("low"), pv("adj_close"), pv("volume")
fu = pd.read_parquet(FUND).set_index("ticker")
etf = set(fu.index[fu.quote_type == "ETF"]) | {"SPY"}
stocks = [t for t in CL.columns if t in fu.index and t not in etf and fu.loc[t, "quote_type"] == "EQUITY"]
print("종목", len(stocks), "일수", len(CL))
# 일간 파생
P = CL[stocks].ffill(limit=3)
tr = pd.concat([(HI[stocks] - LO[stocks]), (HI[stocks] - CL[stocks].shift()).abs(), (LO[stocks] - CL[stocks].shift()).abs()]).groupby(level=0).max()
atr = (tr.rolling(20).mean() / P * 100)
dv = (P * VO[stocks]).rolling(20).mean()
sma50, sma200 = P.rolling(50).mean(), P.rolling(200).mean()
hist = P.notna().cumsum()
A = AC[stocks].ffill(limit=3)
mom = A.shift(21) / A.shift(126) - 1
mcap = P * fu.loc[stocks, "shares_out"].astype("float32")
# 주간(금요일) 날짜
days = CL.index
wk = pd.Series(days, index=days).groupby(days.to_period("W-FRI")).max().values
wk = pd.DatetimeIndex(wk); wk = wk[wk >= "2012-06-01"]
# 애널리스트 이벤트 → 주
r = pd.read_parquet(f"{LT}/ratings_hist.parquet"); r = r[r.ticker.isin(stocks)].copy()
r["date"] = pd.to_datetime(r.date).dt.tz_localize(None) if pd.to_datetime(r.date).dt.tz is not None else pd.to_datetime(r.date)
r["w"] = r.date.dt.to_period("W-FRI").dt.end_time.dt.normalize()
pp = r.pt_prior.where(r.pt_prior > 0); pn = r.pt_now.where(r.pt_now > 0)
r["chg"] = (pn / pp - 1).clip(-0.5, 0.5)
r["raise"] = ((r.pt_action == "Raises") | (r.chg > 0)).astype(int)
r["lower"] = ((r.pt_action == "Lowers") | (r.chg < 0)).astype(int)
r["up"] = (r.action == "up").astype(int); r["down"] = (r.action == "down").astype(int)
wfull = pd.date_range(r.w.min(), wk.max(), freq="W-FRI")
def wsum(col):
    g = r.groupby(["w", "ticker"])[col].sum().unstack().reindex(wfull).fillna(0)
    return g.reindex(columns=stocks, fill_value=0)
S = {c: wsum(c) for c in ["chg", "raise", "lower", "up", "down"]}
roll = lambda m, n: m.rolling(n, min_periods=1).sum()
# 커버리지: 최근 52주 안에 행동한 서로 다른 증권사 수
rf = r.dropna(subset=["firm"])[["ticker", "firm", "w"]].drop_duplicates()
widx = {d: i for i, d in enumerate(wfull)}
rf["i"] = rf.w.map(widx)
ex = rf.loc[rf.index.repeat(52)].copy(); ex["i"] = ex["i"] + np.tile(np.arange(52), len(rf))
ex = ex[ex.i < len(wfull)].drop_duplicates(["ticker", "firm", "i"])
cov = ex.groupby(["i", "ticker"]).size().unstack().reindex(range(len(wfull))).fillna(0)
cov.index = wfull; cov = cov.reindex(columns=stocks, fill_value=0)
covn = cov.clip(lower=1)
F = dict(
    pt30=roll(S["chg"], 4) / covn, pt90=roll(S["chg"], 13) / covn,
    net30=(roll(S["raise"], 4) - roll(S["lower"], 4)) / (roll(S["raise"], 4) + roll(S["lower"], 4) + 2),
    ptnet90=(roll(S["raise"], 13) - roll(S["lower"], 13)) / (roll(S["raise"], 13) + roll(S["lower"], 13) + 2),
    ud90=roll(S["up"], 13) - roll(S["down"], 13),
    up30=roll(S["raise"], 4), dn30=roll(S["lower"], 4), cov=cov)
# 실적: 직전 서프라이즈·최근 4분기 상회
e = pd.read_parquet(f"{LT}/earnings_hist.parquet"); e = e[e.ticker.isin(stocks)].dropna(subset=["surprise_pct"]).copy()
ed = pd.to_datetime(e.earnings_date); e["d"] = ed.dt.tz_localize(None) if ed.dt.tz is not None else ed
e = e.sort_values(["ticker", "d"]); e["beat"] = (e.surprise_pct > 0).astype(int)
e["beats4"] = e.groupby("ticker").beat.transform(lambda s: s.rolling(4, min_periods=1).sum())
e["w"] = e.d.dt.to_period("W-FRI").dt.end_time.dt.normalize()
last = e.groupby(["w", "ticker"]).last()
sur = last.surprise_pct.unstack().reindex(wfull).ffill().reindex(columns=stocks)
b4 = last.beats4.unstack().reindex(wfull).ffill().reindex(columns=stocks)
# 주간 패널로
def at(m, idx=wk): return m.reindex(idx, method="ffill") if not m.index.equals(idx) else m
panel = {"close": P, "sma50": sma50, "sma200": sma200, "atr": atr, "dv": dv, "hist": hist, "mom": mom, "mcap": mcap}
rows = []
for k, m in {**panel}.items():
    rows.append(at(m).stack().rename(k))
for k, m in {**F, "sur": sur, "b4": b4}.items():
    rows.append(m.reindex(wk).stack(future_stack=True).rename(k))
W = pd.concat(rows, axis=1); W.index.names = ["date", "ticker"]
W = W[W.close.notna()]
W["sector"] = W.index.get_level_values(1).map(fu.yf_sector)
W.to_parquet(f"{OUT}/weekly.parquet")
# 일간 가격(시뮬레이션용)
keep = stocks + ["SPY"]
for k, m in {"open": OP, "close": CL, "low": LO, "adj": AC}.items():
    m[[c for c in keep if c in m.columns]].loc["2012-06-01":].to_parquet(f"{OUT}/d_{k}.parquet")
print(W.shape, W.index.get_level_values(0).min(), W.index.get_level_values(0).max())
print(W.describe().T[["count", "mean", "50%"]].round(3))
