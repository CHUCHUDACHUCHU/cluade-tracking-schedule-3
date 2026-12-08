import sim, json, pandas as pd
from concurrent.futures import ProcessPoolExecutor
V = [("A 현행 nr-v1.1", {}),
     ("B 현행+상한15→12", dict(cap=0.15, cap_to=0.12)),
     ("C 10B+애널+상한 (추천)", dict(mcap=10e9, cov=8, cap=0.15, cap_to=0.12)),
     ("D C+변동성 비중", dict(mcap=10e9, cov=8, cap=0.15, cap_to=0.12, volsize=True))]
P = [("전체", None, None), ("13-19", "2013-01-01", "2019-12-31"), ("20-22", "2020-01-01", "2022-12-31"), ("23-26", "2023-01-01", "2026-11-12")]
def one(v):
    eq, tr, _ = sim.run(v[1]); eq.to_parquet(f"eqf_{v[0][0]}.parquet"); tr.to_parquet(f"trf_{v[0][0]}.parquet")
    return v[0], {p: sim.stats(eq, tr, a, b) for p, a, b in P}
if __name__ == "__main__":
    with ProcessPoolExecutor(2) as ex: res = dict(ex.map(one, V))
    json.dump(res, open("results_final.json", "w"), ensure_ascii=False, indent=1)
    for p, _, _ in P:
        print("=====", p); print(pd.DataFrame({k: v[p] for k, v in res.items()}).T[["CAGR", "SPY", "초과", "변동성", "MDD", "SPY_MDD", "샤프", "상관", "거래_연", "승률"]].to_string())
