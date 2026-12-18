"""
run_alts.py - ETH and SOL vol regimes (same rules as BTC), plus a BTC/ETH/SOL comparison over the common window.

ETH implied = Deribit ETH DVOL. SOL has no DVOL, so its implied series is an ESTIMATE:
  SOL proxy_t = ETH DVOL_t x RV60_SOL,t / RV60_ETH,t  (ETH's implied level, scaled by SOL's 60-day realised vol
  relative to ETH's; no look-ahead). Its premium, regimes and P&L are therefore estimates too.
History: 31 Dec 2025 - 17 Dec 2026 for ETH and SOL (one year; regimes need 60 days of warm-up, SOL ~120).
"""
import json, os, sys
from datetime import datetime, timezone
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "alts"))
import regime_core as rc
from eth_w3 import W3 as EW3, W4 as EW4
from sol_bars import W3 as SW3, W4 as SW4
from eth_dvol import FIRST as EDV0, CLOSE as EDV
from deribit_daily_raw import PERP as BPERP, DVOL as BDVOL

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "regime_core.py")).read() + "\n\n# ---- run_alts.py\n" + open(os.path.abspath(__file__)).read()
day = lambda t: datetime.fromtimestamp(t / 1000, tz=timezone.utc).date()

eth_iv = {day(EDV0 + j * rc.D): v for j, v in enumerate(EDV)}
btc_iv = {}
for t0, vals in BDVOL:
    for j, v in enumerate(vals): btc_iv[day(t0 + j * rc.D)] = v

E = rc.features(*rc.bars_from_windows([EW3, EW4]), eth_iv)
B = rc.features(*rc.bars_from_windows(BPERP), btc_iv)

# SOL proxy implied vol
sts, shi, slo, scl = rc.bars_from_windows([SW3, SW4])
sdates = [day(t) for t in sts]
assert sdates == E["dates"], "SOL and ETH bars must share dates"
rs = np.full(len(scl), np.nan); rs[1:] = np.diff(np.log(scl))
rv60_s = rc.ann(rc.roll_mean(rs ** 2, 60)); rv60_e = rc.ann(rc.roll_mean(E["r"] ** 2, 60))
sol_iv = {d: float(E["iv"][i] * rv60_s[i] / rv60_e[i]) for i, d in enumerate(sdates)
          if not np.isnan(rv60_s[i]) and not np.isnan(rv60_e[i]) and not np.isnan(E["iv"][i])}
S = rc.features(sts, shi, slo, scl, sol_iv)

notes = {
    "ETH": "Deribit ETH-PERPETUAL daily bars and ETH DVOL, 31 Dec 2025 to 17 Dec 2026 (public API, pulled 18 Dec 2026)",
    "SOL": "Deribit SOL_USDC-PERPETUAL daily bars, 31 Dec 2025 to 17 Dec 2026; implied = estimate (ETH DVOL x SOL/ETH 60-day realised vol), "
           "since Deribit publishes no SOL DVOL (public API, pulled 18 Dec 2026)",
}
outs = {}
for asset, f, name in (("ETH", E, "ETH DVOL"), ("SOL", S, "Proxy: ETH DVOL x SOL/ETH 60-day realised")):
    outs[asset] = rc.run(asset, f, name, notes[asset], src, os.path.join(HERE, f"out_{asset.lower()}"))

# ---- comparison over the dates where all three coins have a regime and a 14-day outcome
common = sorted(set(d for f in (E, S, B) for d in [f["dates"][i] for i in range(f["N"]) if f["REG"][i] and not np.isnan(f["HARV"][i])]))
common = [d for d in common if all(d in set(f["dates"][i] for i in range(f["N"]) if f["REG"][i] and not np.isnan(f["HARV"][i])) for f in (E, S, B))]
cmp_rows = []
for asset, f in (("BTC", B), ("ETH", E), ("SOL", S)):
    pos = {d: i for i, d in enumerate(f["dates"])}
    idx = [pos[d] for d in common]
    keep = set(idx)
    tr, _ = rc.trades(f, keep=lambda i: i in keep)
    rows = rc.summarise(f, tr, idx)
    hv = np.array([f["HARV"][i] for i in idx]); allt = [t["pnl"] for t in tr]
    rows.append(dict(regime="All", days=len(idx), share_pct=100.0, harvest_mean=rc.r2(hv.mean()), harvest_median=rc.r2(np.median(hv)),
                     harvest_pos_pct=rc.r2((hv > 0).mean() * 100, 1), harvest_worst=rc.r2(hv.min()),
                     touch_pnl_c=rc.r2(np.mean(allt) * 100), touch_hit_pct=rc.r2(np.mean([t["hit"] for t in tr]) * 100, 1), touch_worst_day_c=None))
    for r in rows:
        r["asset"] = asset; r["id"] = f"{asset}|{r['regime']}"
        r["implied"] = "DVOL" if asset != "SOL" else "Proxy (estimate)"
    cmp_rows += rows
cmeta = [dict(label="regime_core.py + run_alts.py", value=src, type="code", lang="python"),
         dict(label="Window", value=f"{common[0]} to {common[-1]}, {len(common)} days where BTC, ETH and SOL all have a regime and a 14-day outcome")]
for a in ("eth", "sol"):
    json.dump(dict(rows=cmp_rows, meta=cmeta), open(os.path.join(HERE, f"out_{a}", "compare.json"), "w"), indent=0)

for a in ("ETH", "SOL"):
    print(a, json.dumps(outs[a]["current"][0]))
    for r in outs[a]["summary"]: print("  ", r)
print("common window", common[0], common[-1], len(common))
for r in cmp_rows: print(r["asset"], r["regime"], r["days"], r["harvest_mean"], r["harvest_pos_pct"], r["touch_pnl_c"])
i = len(sdates) - 1
print("SOL proxy last", sdates[i], round(sol_iv.get(sdates[i], float('nan')), 2), "ETH DVOL", E["iv"][i], "rv60 S/E", round(rv60_s[i], 1), round(rv60_e[i], 1))
print("first SOL regime", next(S["dates"][k] for k in range(S["N"]) if S["REG"][k]), "first ETH regime", next(E["dates"][k] for k in range(E["N"]) if E["REG"][k]))
