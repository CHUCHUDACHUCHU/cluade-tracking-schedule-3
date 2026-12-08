"""뉴 REV 백테스트 시뮬레이터 (nr-v1.1 재현 + 변형). 주간 순위, 일간 손절, 다음 개장 시가 체결, 편도 비용 0.15%.
계좌 = SPY 코어 + REV 종목(한 자리 = REV 한도/6, 최대 8). REV에 안 쓴 돈은 SPY, 현금 2%."""
import pandas as pd, numpy as np
import os
B = os.environ.get("NRBT_DIR", "bt_data")   # features.py 출력 폴더
W = pd.read_parquet(f"{B}/weekly.parquet")
D = {k: pd.read_parquet(f"{B}/d_{k}.parquet") for k in ["open", "close", "low", "adj"]}
DAYS = D["close"].index
pr = lambda s: s.rank(pct=True) * 100

BASE = dict(mcap=2e9, cov=3, dv=2e7, px=5, gate200=None, core=0.5, slots=6, maxn=8, maxnew=2, cost=0.0015,
            stop=True, w_rev=0.70, w_earn=0.15, w_mom=0.15, out_rank=30, out_weeks=2, top=5, fill=8,
            volsize=False, cap=None, cap_to=None, smooth=0.5, cap_list=4, cap_top=2, start="2013-01-01", end="2026-11-12", maxpt=None)

def scores(cfg):
    w = W
    u = (w.mcap >= cfg["mcap"]) & (w.dv >= cfg["dv"]) & (w.close >= cfg["px"]) & (w["hist"] >= 120) & (w["cov"] >= cfg["cov"]) & w.mom.notna() & np.isfinite(w.mom)
    u = w[u].copy()
    g = u.groupby(level=0)
    rk = lambda c: g[c].rank(pct=True) * 100
    u["REV"] = 0.3 * rk("pt30") + 0.3 * rk("pt90") + 0.2 * rk("net30") + 0.1 * rk("ptnet90") + 0.1 * rk("ud90")
    u["sur_c"] = u.sur.fillna(u.groupby(level=0).sur.transform("median")).clip(-50, 50); u["b4c"] = u.b4.fillna(2)
    u["EARN"] = 0.5 * u.groupby(level=0).sur_c.rank(pct=True) * 100 + 0.5 * u.groupby(level=0).b4c.rank(pct=True) * 100
    u["MOM"] = rk("mom")
    u["R"] = cfg["w_rev"] * u.REV + cfg["w_earn"] * u.EARN + cfg["w_mom"] * u.MOM
    gate = (u.close > u.sma50) & (u.pt30 > 0) & (u.up30 >= 1)
    if cfg["gate200"] is not None:
        gate &= u.close > u.sma200 * (1 + cfg["gate200"])
    if cfg["maxpt"] is not None:
        gate &= u.pt30 <= cfg["maxpt"]
    u["gate"] = gate
    u["dead"] = (u.pt30 <= -0.03) & (u.dn30 > u.up30)
    return u

def run(cfg_over=None, label=""):
    cfg = {**BASE, **(cfg_over or {})}
    u = scores(cfg)
    weeks = sorted(set(u.index.get_level_values(0)))
    weeks = [d for d in weeks if cfg["start"] <= str(d.date()) <= cfg["end"]]
    Sprev, hist_rank = {}, {}
    cash, spy_q, pos = 1.0, 0.0, {}   # pos[t] = dict(q, entry, stop_pct, be, since)
    cool, equity, trades = {}, [], []
    O, C, L = D["open"], D["close"], D["low"]
    pend_buy, pend_sell, pend_trim = [], set(), set()
    widx = 0; next_week = weeks[0]
    d0 = DAYS[DAYS >= weeks[0]]
    d0 = d0[d0 <= pd.Timestamp(cfg["end"])]
    last_rank = {}
    for di, d in enumerate(d0):
        # 1) 체결(오늘 시가): 매도 → 매수 → SPY 리밸런스
        def px_o(t):
            v = O.at[d, t] if t in O.columns else np.nan
            return v if np.isfinite(v) else C[t].loc[:d].ffill().iloc[-1]
        E_open = cash + spy_q * px_o("SPY") + sum(p["q"] * px_o(t) for t, p in pos.items())
        for t in list(pend_sell):
            if t in pos:
                p = pos.pop(t); v = p["q"] * px_o(t); cash += v * (1 - cfg["cost"])
                trades.append(dict(t=t, ret=px_o(t) / p["entry"] - 1, d0=p["since"], d1=d, why=p.get("why")))
                cool[t] = di + 10
        pend_sell = set()
        if cfg["cap"]:
            for t in list(pend_trim):
                if t in pos:
                    px = px_o(t); exq = pos[t]["q"] - (cfg["cap_to"] or cfg["cap"]) * E_open / px
                    if exq > 0:
                        pos[t]["q"] -= exq; cash += exq * px * (1 - cfg["cost"])
        pend_trim = set()
        slot = E_open * (1 - cfg["core"]) / cfg["slots"]
        for t, wgt in pend_buy:
            if t in pos or len(pos) >= cfg["maxn"]: continue
            px = px_o(t)
            if not np.isfinite(px) or px <= 0: continue
            amt = slot * wgt
            need = amt * (1 + cfg["cost"])
            if cash < need:   # SPY 일부 팔아 마련
                sell = (need - cash) / (1 - cfg["cost"]); q = min(spy_q, sell / px_o("SPY")); spy_q -= q; cash += q * px_o("SPY") * (1 - cfg["cost"])
            if cash < need * 0.99: continue
            q = amt / px; cash -= need
            pos[t] = dict(q=q, entry=px, stop_pct=pend_stop[t], be=False, since=d)
        pend_buy = []
        # SPY 코어 = 계좌 − 종목 − 현금 2% (차이 3% 넘을 때)
        rev_v = sum(p["q"] * px_o(t) for t, p in pos.items())
        E_open = cash + spy_q * px_o("SPY") + rev_v
        tgt = max(E_open * cfg["core"], E_open - rev_v - 0.02 * E_open)
        cur = spy_q * px_o("SPY")
        if abs(tgt - cur) > 0.03 * E_open:
            dq = (tgt - cur) / px_o("SPY")
            if dq > 0: dq = min(dq, cash / (px_o("SPY") * (1 + cfg["cost"])))
            spy_q += dq; cash -= dq * px_o("SPY") + abs(dq) * px_o("SPY") * cfg["cost"]
        # 2) 종가 평가·손절
        def px_c(t):
            v = C.at[d, t] if t in C.columns else np.nan
            return v if np.isfinite(v) else C[t].loc[:d].ffill().iloc[-1]
        E = cash + spy_q * px_c("SPY") + sum(p["q"] * px_c(t) for t, p in pos.items())
        vals = {t: p["q"] * px_c(t) for t, p in pos.items()}; mt = max(vals, key=vals.get) if vals else ""
        equity.append((d, E, len(pos), sum(vals.values()) / E, (vals.get(mt, 0) / E), mt))
        if cfg["cap"]:
            for t, v in vals.items():
                if v > cfg["cap"] * E: pend_trim.add(t)
        if cfg["stop"]:
            for t, p in pos.items():
                c = px_c(t); sp = p["stop_pct"] / 100
                if c >= p["entry"] * (1 + sp): p["be"] = True
                stop_px = max(p["entry"] * (1 - sp), p["entry"] if p["be"] else 0)
                if c <= stop_px: pend_sell.add(t); p["why"] = "stop"
        # 3) 주간 순위(금요일 종가 기준) → 다음 개장 주문
        if d in u.index.get_level_values(0):
            x = u.loc[d].copy()
            x["S"] = [cfg["smooth"] * Sprev[t] + (1 - cfg["smooth"]) * r if t in Sprev else r for t, r in zip(x.index, x.R)]
            Sprev = dict(zip(x.index, x.S))
            elig = x[x.gate | x.index.isin(list(pos))].sort_values("S", ascending=False)
            rank = {t: i + 1 for i, t in enumerate(elig.index)}
            for t, p in pos.items():
                rk = rank.get(t, 9999)
                p["outw"] = p.get("outw", 0) + 1 if rk > cfg["out_rank"] else 0
                if (p["outw"] >= cfg["out_weeks"]) or (t in x.index and x.at[t, "dead"]) or (t not in x.index):
                    pend_sell.add(t); p["why"] = "out"
            hold_after = len(pos) - len(pend_sell & set(pos))
            secs = pd.Series([W.at[(d, t), "sector"] if (d, t) in W.index else None for t in pos if t not in pend_sell]).value_counts().to_dict()
            new = []
            pend_stop = {}
            for t in elig.index:
                rk, rk_prev = rank[t], last_rank.get(t, 9999)
                ok = (rk <= cfg["top"] and rk_prev <= cfg["top"]) or (hold_after + len(new) < 5 and rk <= cfg["fill"] and rk_prev <= cfg["fill"])
                if rk > cfg["fill"]: break
                if not ok or t in pos or cool.get(t, -1) > di: continue
                s = x.at[t, "sector"]
                if secs.get(s, 0) >= cfg["cap_top"]: continue
                if hold_after + len(new) >= cfg["maxn"] or len(new) >= cfg["maxnew"]: break
                atrp = x.at[t, "atr"] if np.isfinite(x.at[t, "atr"]) else 4
                pend_stop[t] = min(20.0, max(12.0, 3 * atrp))
                wgt = 1.0
                if cfg["volsize"]:
                    wgt = float(np.clip(np.median(x.atr.dropna()) / atrp, 0.5, 1.5))
                new.append((t, wgt)); secs[s] = secs.get(s, 0) + 1
            pend_buy = new
            last_rank = rank
    eq = pd.DataFrame(equity, columns=["d", "E", "n", "revw", "maxw", "maxt"]).set_index("d")
    return eq, pd.DataFrame(trades), cfg

def stats(eq, tr, a=None, b=None):
    e = eq.E
    if a: e = e[e.index >= a]
    if b: e = e[e.index <= b]
    spy = D["adj"]["SPY"].reindex(e.index)
    r = e.pct_change().dropna(); rs = spy.pct_change().dropna()
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    cagr = (e.iloc[-1] / e.iloc[0]) ** (1 / yrs) - 1; scagr = (spy.iloc[-1] / spy.iloc[0]) ** (1 / yrs) - 1
    mdd = (e / e.cummax() - 1).min(); smdd = (spy / spy.cummax() - 1).min()
    out = dict(CAGR=cagr * 100, SPY=scagr * 100, 초과=(cagr - scagr) * 100, 변동성=r.std() * np.sqrt(252) * 100,
               MDD=mdd * 100, SPY_MDD=smdd * 100, 샤프=r.mean() / r.std() * np.sqrt(252), 상관=r.corr(rs),
               평균종목=eq.n.loc[e.index].mean(), REV비중=eq.revw.loc[e.index].mean() * 100)
    if tr is not None and len(tr):
        t = tr[(tr.d1 >= e.index[0]) & (tr.d1 <= e.index[-1])]
        out.update(거래_연=len(t) / yrs, 승률=(t.ret > 0).mean() * 100, 평균수익=t.ret.mean() * 100)
    return {k: round(float(v), 2) for k, v in out.items()}
