"""뉴 REV ① 시장 엔진 (v1, 2026-12-07).

숫자로 판단하는 부분만 계산한다. 정책·뉴스 해석은 ① 리포터가 웹으로 보탠다(이 결과의 숫자는 바꾸지 않음).

출력(market.json)
  regime      시장 성격: 상승 추세 / 상승 중 흔들림 / 박스권 / 하락 추세 (+ 근거)
  thermo      위험 온도: 약세장 / 공포 / 회복 / 과열 / 순환 / 보통 (core_v6 온도계와 같은 정의)
  core_share  SPY 코어 비중(계좌 대비, 공격 프로필): 보통·공포·회복 0.15 · 과열·순환 0.25 · 약세장 또는 SPY<200일선 0.35
  buy_mult    REV 신규 매수 배수: 약세장 0.5 · 과열·순환 0.75 · 그 외 1.0
  sectors     21개 섹터 ETF 지표 + 분류(현 대장 / 차기 대장 / 차기 후퇴 / 의외 / -)
  tilt        섹터 분류 → ② 점수 가감(차기 대장 +3 · 현 대장 +1 · 의외 +1 · 차기 후퇴 −3)

사용: python3 -I nr_market.py DATA_DIR STORE_DIR OUT_JSON
근거: 시스템 페이지 v6.0·v6.1(온도계·200일선), 2026-12-07 시험(SPY 30~50% + REV 혼합이 REV 단독보다 수익·낙폭 모두 나음).
"""
import json, sys, os
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import SECTORS, sector_members, liquid  # noqa: E402

DATA, STORE, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
sc = pd.read_csv(f"{DATA}/screen.csv")
o = pd.read_parquet(f"{STORE}/ohlcv.parquet", columns=["date", "ticker", "close", "adj_close"])
o["px"] = o["adj_close"].fillna(o["close"])
PX = o.pivot(index="date", columns="ticker", values="px").sort_index()
PX = PX[PX["SPY"].notna()].ffill()
D = str(PX.index[-1])[:10]
spy = PX["SPY"]


def pctile(s, look=400):
    s = s.dropna().tail(look)
    return float((s <= s.iloc[-1]).mean() * 100) if len(s) > 60 else 50.0


# ---------- 위험 온도(core_v6 정의) ----------
credit = (PX["HYG"] / PX["IEF"]).pct_change(20)
breadth_rs = (PX["RSP"] / PX["SPY"]).pct_change(20)
vix5 = PX["VIXY"].pct_change(5) if "VIXY" in PX else None
st = liquid(sc[~sc.ticker.isin({e for _, e in SECTORS} | {"SPY", "QQQ", "KRW=X"})])
st = st[st["vs_sma200_pct"].notna()]
b200 = float((st["vs_sma200_pct"] > 0).mean() * 100)
b50 = float((st["vs_sma50_pct"] > 0).mean() * 100)
# 10거래일 전 시장 폭(50일선 위 비율) — 변화 방향
tick = [t for t in st.ticker if t in PX.columns]
P50 = PX[tick].rolling(50).mean()
b50_10 = float((PX[tick].iloc[-11] > P50.iloc[-11]).mean() * 100) if len(PX) > 61 else b50
c_p, br_p = pctile(credit), pctile(breadth_rs)
spy20 = float(spy.iloc[-1] / spy.iloc[-21] - 1) * 100
sma200 = float(spy.rolling(200).mean().iloc[-1])
sma50 = float(spy.rolling(50).mean().iloc[-1])
spy_vs200 = (float(spy.iloc[-1]) / sma200 - 1) * 100
# 공포가 최근 1~5거래일 전에 끝났는지
fear_hist = [pctile(credit.iloc[: len(credit) - k]) <= 20 for k in range(0, 7)]
if b200 < 40:
    thermo = "약세장"
elif c_p <= 20:
    thermo = "공포"
elif any(fear_hist[1:6]) and not fear_hist[0]:
    thermo = "회복"
elif (br_p >= 80 or b200 > 70) and spy20 > 0:
    thermo = "과열"
elif br_p >= 80 and spy20 <= 0:
    thermo = "순환"
else:
    thermo = "보통"
thermo_note = {
    "약세장": "200일선 위 종목이 40% 미만 — 넓은 하락",
    "공포": "신용(HYG/IEF(하이일드 회사채/중기 국채)) 20일 변화 하위 20% — 단기 흔들림 큼, 과거 평균 성과는 보통",
    "회복": "공포가 막 끝남 — 과거 평균 +1.2%",
    "과열": "넓은 상승이 빠르게 진행 — 과거 평균 −0.6%",
    "순환": "대형주가 빠지면서 동일가중이 상대적으로 강함 — 과열 아님(표본 적음)",
    "보통": "특이 신호 없음",
}[thermo]

# ---------- 시장 성격 ----------
slope200 = float(spy.rolling(200).mean().iloc[-1] / spy.rolling(200).mean().iloc[-21] - 1) * 100
if spy_vs200 > 0 and sma50 > sma200 and slope200 > 0:
    regime = "상승 추세" if float(spy.iloc[-1]) > sma50 else "상승 중 흔들림"
elif spy_vs200 < 0 and sma50 < sma200:
    regime = "하락 추세"
else:
    regime = "박스권(방향 탐색)"
regime_why = (f"SPY(S&P500 지수) 200일선 대비 {spy_vs200:+.1f}%, 50일선 {'위' if spy.iloc[-1] > sma50 else '아래'}, "
              f"200일선 기울기 {slope200:+.1f}%/월, 50일선 위 종목 {b50:.0f}%(10일 전 {b50_10:.0f}%)")

# ---------- 참고: QQQ(나스닥100) — 판단(코어·배수·시장 성격)에는 쓰지 않음 (2026-12-08 추가) ----------
qqq_vs200 = qqq_rs63 = None
if "QQQ" in PX.columns and PX["QQQ"].notna().sum() >= 200:
    q = PX["QQQ"]
    qqq_vs200 = (float(q.iloc[-1]) / float(q.rolling(200).mean().iloc[-1]) - 1) * 100
    rel = q / spy
    qqq_rs63 = (float(rel.iloc[-1]) / float(rel.iloc[-64]) - 1) * 100
    lead = "기술·성장주가 이끄는 장" if qqq_rs63 > 2 else ("넓게 퍼진 장(나스닥100 상대 약세)" if qqq_rs63 < -2 else "SPY와 비슷")
    regime_why += f" · 참고: QQQ(나스닥100) 200일선 대비 {qqq_vs200:+.1f}%, 63일 SPY 대비 {qqq_rs63:+.1f}%p — {lead}"

# 공격 프로필(2026-12-29): SPY 코어 하한을 낮춰 REV 비중↑ (하락·약세장엔 35%로 방어 유지)
core = 0.35 if (thermo == "약세장" or spy_vs200 < 0) else (0.25 if thermo in ("과열", "순환") else 0.15)
mult = 0.5 if thermo == "약세장" else (0.75 if thermo in ("과열", "순환") else 1.0)

# ---------- 섹터 ----------
mem = sector_members(sc)
rows = []
for name, etf in SECTORS:
    if etf not in PX.columns:
        continue
    p = PX[etf]
    m = liquid(mem.get(etf, pd.DataFrame(columns=sc.columns)))
    m = m[m["mcap_b"].fillna(0) >= 2]
    tk = [t for t in m.ticker if t in PX.columns]
    if tk:
        ma = PX[tk].rolling(50).mean()
        inb, inb10 = float((PX[tk].iloc[-1] > ma.iloc[-1]).mean() * 100), float((PX[tk].iloc[-11] > ma.iloc[-11]).mean() * 100)
    else:
        inb = inb10 = np.nan
    r = m.dropna(subset=["eps_1y_chg_30d_pct"])
    if len(r) >= 8:
        w = np.sqrt(r["mcap_b"].clip(lower=0.1)).values
        v = r["eps_1y_chg_30d_pct"].clip(-30, 30).values
        o_ = np.argsort(v); cw = np.cumsum(w[o_]) / w.sum()
        rev = float(v[o_][np.searchsorted(cw, 0.5)])
        up = float(((r["rev_1y_up30"].fillna(0) - r["rev_1y_down30"].fillna(0)) > 0).mean() * 100)
    else:
        rev, up = np.nan, np.nan
    rows.append(dict(sector=name, etf=etf, n=len(m),
                     rs63=round((p.iloc[-1] / p.iloc[-64] - spy.iloc[-1] / spy.iloc[-64]) * 100, 2),
                     rs21=round((p.iloc[-1] / p.iloc[-22] - spy.iloc[-1] / spy.iloc[-22]) * 100, 2),
                     ret21=round((p.iloc[-1] / p.iloc[-22] - 1) * 100, 2),
                     vs200=round((p.iloc[-1] / p.rolling(200).mean().iloc[-1] - 1) * 100, 2),
                     breadth=None if np.isnan(inb) else round(inb), d_breadth=None if np.isnan(inb) else round(inb - inb10),
                     rev30=None if np.isnan(rev) else round(rev, 2), up_share=None if np.isnan(up) else round(up)))
S = pd.DataFrame(rows)
z = lambda s: (s - s.mean()) / (s.std() or 1)
S["rev_f"] = S["rev30"].fillna(0); S["db_f"] = S["d_breadth"].fillna(0); S["b_f"] = S["breadth"].fillna(50)
S["lead_sc"] = z(S.rs63) + 0.5 * z(S.b_f)
S["next_sc"] = z(S.rev_f) + z(S.db_f) + z(S.rs21 - S.rs63 / 3)
S["fade_sc"] = z(S.rs63) - z(S.rev_f) - z(S.db_f)
S["cat"] = "-"
lead = S[(S.rs63 > 0) & (S.b_f >= 45)].nlargest(3, "lead_sc").etf.tolist()
S.loc[S.etf.isin(lead), "cat"] = "현 대장"
nxt = S[(~S.etf.isin(lead)) & (S.rev_f >= 0.5) & (S.db_f >= 0) & ((S.rs21 > S.rs63 / 3) | (S.db_f >= 10))].nlargest(3, "next_sc").etf.tolist()
S.loc[S.etf.isin(nxt), "cat"] = "차기 대장"
top6 = S.nlargest(6, "rs63").etf.tolist()
fade = S[S.etf.isin(top6) & (S.cat == "-") | S.etf.isin(lead) & ((S.rev_f <= 0) | (S.db_f <= -10))]
fade = fade[(fade.rev_f <= 0.5) | (fade.db_f < 0)].nlargest(2, "fade_sc").etf.tolist()
S.loc[S.etf.isin(fade), "cat"] = "차기 후퇴"
low = S[(S.cat == "-") & (S.rs63 < S.rs63.median()) & (S.rev_f > 0)]
sur = low.nlargest(1, "next_sc").etf.tolist()
S.loc[S.etf.isin(sur), "cat"] = "의외"
TILT = {"차기 대장": 3, "현 대장": 1, "의외": 1, "차기 후퇴": -3, "-": 0}
S["tilt"] = S.cat.map(TILT)

def why(r):
    return (f"63일 SPY 대비 {r.rs63:+.1f}%p · 21일 {r.rs21:+.1f}%p · 내부 폭 {r.breadth if r.breadth is not None else '-'}%"
            f"({'+' if (r.d_breadth or 0) >= 0 else ''}{r.d_breadth if r.d_breadth is not None else '-'}) · 추정치 30일 {r.rev30 if r.rev30 is not None else '-'}%")

S["why"] = S.apply(why, axis=1)
out = dict(asof=D, regime=regime, regime_why=regime_why, thermo=thermo, thermo_note=thermo_note,
           core_share=core, buy_mult=mult,
           indicators=dict(spy=round(float(spy.iloc[-1]), 2), spy_vs200=round(spy_vs200, 2), spy_20d=round(spy20, 2),
                           breadth200=round(b200, 1), breadth50=round(b50, 1), breadth50_10d_ago=round(b50_10, 1),
                           credit_pctile=round(c_p), rsp_spy_pctile=round(br_p),
                           vixy_5d=None if vix5 is None else round(float(vix5.iloc[-1]) * 100, 1),
                           qqq_vs200=None if qqq_vs200 is None else round(qqq_vs200, 2),
                           qqq_spy_rs63=None if qqq_rs63 is None else round(qqq_rs63, 2)),
           sectors=S[["sector", "etf", "cat", "tilt", "rs63", "rs21", "ret21", "vs200", "breadth", "d_breadth", "rev30", "up_share", "n", "why"]]
           .sort_values(["tilt", "rs63"], ascending=False).to_dict("records"),
           tilt={r.etf: int(r.tilt) for r in S.itertuples()})
json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=float)
print(json.dumps({k: out[k] for k in ("asof", "regime", "thermo", "core_share", "buy_mult")}, ensure_ascii=False))
for c in ("현 대장", "차기 대장", "차기 후퇴", "의외"):
    print(c, [f"{r['etf']}({r['sector']})" for r in out["sectors"] if r["cat"] == c])