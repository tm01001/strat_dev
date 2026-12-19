/* Crypto touch monitor - renders site/data/*.json (written hourly by model/monitor.py). Vanilla JS, inline SVG.
   All text from the data files goes in through textContent, never innerHTML. */
"use strict";

const SVGNS = "http://www.w3.org/2000/svg";
const COINS = ["BTC", "ETH", "SOL"];
const NAMES_JS = { BTC: "Bitcoin", ETH: "Ethereum", SOL: "Solana" };
const REGIMES = ["Calm", "Post-shock decay", "Trending up", "Trending down", "Stressed", "All"];
const state = { latest: null, regime: null, backtest: null, coin: "all", kind: "all", showAll: false };

// ------------------------------------------------------------------ small helpers
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return e;
}
function sv(tag, attrs, ...kids) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) e.setAttribute(k, v);
  for (const c of kids.flat()) if (c != null) e.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return e;
}
const isNum = (v) => typeof v === "number" && isFinite(v);
function fmtC(v, plus) {
  if (!isNum(v)) return "–";
  const a = Math.abs(v), s = a < 1 ? v.toFixed(2) : a < 10 ? v.toFixed(1) : v.toFixed(0);
  return (plus && v > 0 ? "+" : "") + s + "c";
}
function fmtN(v, d = 0) {
  if (!isNum(v)) return "–";
  return v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtPrice(v) {
  if (!isNum(v)) return "–";
  return v >= 1000 ? fmtN(v, 0) : v >= 10 ? fmtN(v, 2) : fmtN(v, 4);
}
function fmtPct(v, d = 1, plus) { return isNum(v) ? (plus && v > 0 ? "+" : "") + v.toFixed(d) + "%" : "–"; }
function fmtVol(v) { return isNum(v) ? v.toFixed(1) : "–"; }
function fmtTime(iso) {
  if (!iso) return "–";
  const d = new Date(iso.length <= 17 ? iso.replace("Z", ":00Z") : iso);
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
}
function safeUrl(u) {
  return typeof u === "string" && /^https:\/\/(polymarket\.com|github\.com)\//.test(u) ? u : null;
}
function link(text, url) { const u = safeUrl(url); return u ? el("a", { href: u, target: "_blank", rel: "noopener", text }) : text; }
function lineKey(color, dash) {
  return sv("svg", { width: 18, height: 10, "aria-hidden": "true" },
    sv("line", { x1: 1, y1: 5, x2: 17, y2: 5, stroke: color, "stroke-width": 2, "stroke-linecap": "round", "stroke-dasharray": dash }));
}
function rectKey(color, opacity) {
  return sv("svg", { width: 12, height: 12, "aria-hidden": "true" },
    sv("rect", { x: 1, y: 1, width: 10, height: 10, rx: 2, fill: color, "fill-opacity": opacity == null ? 1 : opacity }));
}
function legend(items) {
  return el("div", { class: "legend" }, items.map(([key, text]) => el("span", { class: "key" }, key, text)));
}
function table(cols, rows, rowClass) {
  const thead = el("thead", {}, el("tr", {}, cols.map((c) => el("th", { class: c.cls, title: c.title, text: c.h }))));
  const tbody = el("tbody", {}, rows.map((r) => el("tr", { class: rowClass ? rowClass(r) : null },
    cols.map((c) => { const v = c.f(r); return el("td", { class: c.cls }, v instanceof Node ? v : String(v)); }))));
  return el("table", {}, thead, tbody);
}
function inScope(m) { return state.showAll || isNum(m.edge_view_c); }   // tradeable range, hurdles computed
function coinOn(c) { return state.coin === "all" || state.coin === c; }
function kindOn(k) { return state.kind === "all" || state.kind === k; }
function slugTitles() {
  const m = {};
  for (const b of Object.values(state.latest.coins)) for (const l of b.ladders || []) m[l.event] = l.title;
  return m;
}

// log / linear scales and ticks
function scale(d0, d1, r0, r1, log) {
  const f = log ? Math.log : (x) => x, a = f(d0), b = f(d1);
  const s = (x) => r0 + ((f(x) - a) / (b - a)) * (r1 - r0);
  s.inv = (p) => { const t = a + ((p - r0) / (r1 - r0)) * (b - a); return log ? Math.exp(t) : t; };
  return s;
}
function logTicks(lo, hi, max) {
  const out = [];
  for (let e = Math.floor(Math.log10(lo)) - 1; e <= Math.ceil(Math.log10(hi)) + 1; e++)
    for (const m of [1, 2, 2.5, 5]) { const v = m * Math.pow(10, e); if (v >= lo && v <= hi) out.push(v); }
  let step = 1; while (out.length / step > max) step++;
  return out.filter((_, i) => i % step === 0);
}
function linTicks(lo, hi, n) {
  const raw = (hi - lo) / n, p = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * p).reduce((a, b) => (Math.abs((hi - lo) / b - n) < Math.abs((hi - lo) / a - n) ? b : a));
  const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}
function levelLabel(v) {
  if (v >= 1e6) return "$" + v / 1e6 + "M";
  if (v >= 1e4) return "$" + +(v / 1e3).toFixed(1) + "k";
  if (v >= 1000) return "$" + fmtN(v, 0);
  return "$" + +v.toFixed(2);
}
function centLabel(v) { return v >= 1 ? v + "c" : v.toFixed(v < 0.1 ? 2 : 1) + "c"; }

// a chart wrapper with a tooltip that follows keyboard focus as well as the pointer
function chartShell(label) {
  const wrap = el("div", { class: "chart", tabindex: "0", role: "img", "aria-label": label });
  const tip = el("div", { class: "tooltip", role: "status" });
  wrap.append(tip);
  return { wrap, tip };
}
function showTip(wrap, tip, x, y, head, rows, note) {
  tip.replaceChildren(el("div", { class: "t-head", text: head }),
    ...rows.map(([key, k, v]) => el("div", { class: "t-row" }, el("span", { class: "k" }, key, k), el("span", { class: "v", text: v }))),
    ...(note ? [el("div", { class: "t-note", text: note })] : []));
  tip.style.display = "block";
  const W = wrap.clientWidth, tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = Math.max(0, Math.min(W - tw, x + 14 > W - tw ? x - tw - 14 : x + 14)) + "px";
  tip.style.top = Math.max(0, y - th / 2) + "px";
}

// ------------------------------------------------------------------ header and filters
function renderHeader() {
  const L = state.latest, asof = new Date(L.asof), ageH = (Date.now() - asof.getTime()) / 3.6e6;
  const ago = ageH < 1 ? Math.round(ageH * 60) + " min ago" : ageH.toFixed(1) + " h ago";
  document.getElementById("asof").textContent =
    `Market data as of ${fmtTime(L.asof)} (${ago}). Refreshed hourly. Read-only public data; not advice.`;
  const notes = document.getElementById("notices"); notes.replaceChildren();
  if (ageH > 3) notes.append(el("div", { class: "notice", text: `The data is ${ageH.toFixed(1)} hours old: the hourly job may have failed.` }));
  for (const [c, b] of Object.entries(L.coins)) for (const e of b.errors || []) notes.append(el("div", { class: "notice", text: `${c}: ${e}` }));
}
function renderFilters() {
  const seg = document.getElementById("coin-filter"); seg.replaceChildren();
  for (const c of ["all", ...COINS.filter((c) => state.latest.coins[c])]) {
    seg.append(el("button", { type: "button", "aria-pressed": String(state.coin === c), text: c === "all" ? "All coins" : c,
      onclick: () => { state.coin = c; renderFilters(); renderBody(); } }));
  }
}

// ------------------------------------------------------------------ overview: regime and strategy per coin
const REGIME_ORDER = ["Stressed", "Trending down", "Trending up", "Post-shock decay", "Calm"];
const REGIME_WHEN = {
  "Stressed": "HAR realised-vol forecast above implied (VRP < 0), or 7-day realised vol over 1.3 × the 30-day",
  "Trending down": "more than 20% below its 30-day high",
  "Trending up": "more than 20% above its 30-day low",
  "Post-shock decay": "7-day realised vol under 0.85 × the 30-day, and implied above the 60th percentile of its year",
  "Calm": "none of the above",
};
const signed = (v, d = 1) => isNum(v) ? (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d) : "–";
function regimeWhy(r) {
  const vol = `implied ${fmtVol(r.implied)}, HAR forecast ${fmtVol(r.har)}`;
  switch (r.regime) {
    case "Stressed": {
      const why = [];
      if (isNum(r.vrp) && r.vrp < 0) why.push(`the HAR realised-vol forecast (${fmtVol(r.har)}) is above implied vol (${fmtVol(r.implied)}), so VRP is ${signed(r.vrp)}`);
      if (isNum(r.ratio) && r.ratio > 1.3) why.push(`7-day realised vol is ${r.ratio.toFixed(2)} × the 30-day`);
      return why.length ? "Why: " + why.join("; and ") + "." : "";
    }
    case "Trending down": return `Why: ${signed(r.dd30)}% from its 30-day high (below −20%), and not Stressed (${vol}).`;
    case "Trending up": return `Why: ${signed(r.ru30)}% from its 30-day low (above +20%), and not Stressed (${vol}).`;
    case "Post-shock decay": return `Why: 7-day realised vol is ${isNum(r.ratio) ? r.ratio.toFixed(2) : "–"} × the 30-day and implied is at the ${isNum(r.implied_pct) ? r.implied_pct.toFixed(0) : "–"}th percentile of its year.`;
    case "Calm": return `Why: no Stressed, trend or post-shock signal (VRP ${signed(r.vrp)}, ${signed(r.dd30)}% from its high, ${signed(r.ru30)}% from its low).`;
    default: return r.error ? `Regime unavailable: ${r.error}` : "";
  }
}
function ruleFor(regime) {
  const L = state.latest, rr = (L.regime_rules || {})[regime];
  if (rr) return rr;
  const own = Object.values(L.coins).find((b) => (b.regime || {}).regime === regime && b.best_rule);
  return own ? own.best_rule : { rule: "two_hurdles", name: `Two hurdles, view edge ≥ ${fmtC((L.config || {}).min_edge_c)}`, backtest: null };
}
function stratBacktest(rule, coin) {
  const S = ((state.backtest || {}).strategies || {})[rule.backtest || ""];
  return S ? { S, row: (S.by_coin || {})[coin] } : null;
}
const usd = (v) => isNum(v) ? "$" + Math.round(v).toLocaleString("en-US") : "–";
function bookLine(coin) {
  const B = (state.backtest || {}).live_book, r = B && (B.by_coin || {})[coin];
  if (!r) return null;
  return el("p", { class: "strat-note" }, `$10,000 in ${coin === "All coins" ? "all three coins" : coin} running ${B.label}, 1% of the account a signal → `,
    el("b", { text: usd(r.final_usd) }), ` in ${isNum(r.years) ? r.years.toFixed(1) : "–"} years, Sharpe ${isNum(r.sharpe) ? r.sharpe.toFixed(2) : "–"}, ` +
    `worst drawdown ${signed(r.max_drawdown_pct)}%. `, link("Report", B.report_url), ".");
}
function backtestLine(rule, regime, coin) {
  const bt = stratBacktest(rule, coin);
  if (!bt || !bt.row) return [el("span", { class: "tag plain", text: "not backtested" }),
    el("p", { class: "strat-note", text: "This rule predates the backtests and has not been tested on its own. It stays until a tested rule replaces it." })];
  const r = bt.row;
  return [el("span", { class: "tag tested", text: "backtested" }), [
    el("p", { class: "strat-note" }, `Backtest of this rule on ${bt.S.days || regime + " days"}, ${coin} monthly ladders: `,
      el("b", { text: `${signed(r.pnl_c)}c per $1` }), ` over ${fmtN(r.trades)} trades in ${fmtN(r.months)} months` +
      (isNum(r.t_stat) ? ` (t ${r.t_stat.toFixed(1)}). ` : " (too few months for a t-stat). "), link("Report", bt.S.report_url), "."),
    bookLine(coin)]];
}
function renderOverview() {
  const box = document.getElementById("coin-cards"); box.replaceChildren();
  for (const [c, b] of Object.entries(state.latest.coins)) {
    if (!coinOn(c)) continue;
    const r = b.regime || {}, nb = (b.best || []).length, rule = b.best_rule || ruleFor(r.regime);
    const a30note = b.atm30_how && b.atm30_how !== "interpolated" ? `30-day, ${b.atm30_how} (estimate)` : "30-day ATM (derived)";
    const [tag, note] = backtestLine(rule, r.regime, c);  // note: element or [elements]
    box.append(el("div", { class: "card coin" },
      el("div", { class: "card-head" }, el("h3", { text: NAMES_JS[c] ? `${c} · ${NAMES_JS[c]}` : c }),
        el("span", { class: "muted small", text: `Index ${fmtPrice(b.index)} (Deribit, reported)` })),
      el("div", { class: "kicker", text: "Regime" }),
      el("div", { class: "regime-big", text: r.regime || "–" }),
      el("p", { class: "why", text: regimeWhy(r) }),
      el("p", { class: "muted small", text: `From the daily bar of ${r.bar_date || "–"}, closed ${fmtTime(r.bar_close_utc)}.` }),
      el("div", { class: "strat" },
        el("div", { class: "kicker" }, "Strategy in use", tag),
        el("div", { class: "strat-name", text: rule.name || rule.label || "–" }),
        rule.detail ? el("p", { class: "strat-note", text: rule.detail }) : null,
        note),
      el("div", { class: "tiles" },
        tile("Best bets now", String(nb), nb ? "pass this coin's rule" : "none pass right now"),
        tile("ATM vol", fmtVol(b.atm30), a30note),
        tile("HAR forecast", fmtVol(r.har), "realised-vol view (derived)"))));
  }
  renderStrategyMap();
}
function renderStrategyMap() {
  const box = document.getElementById("strategy-map"); box.replaceChildren();
  const now = {};
  for (const [c, b] of Object.entries(state.latest.coins)) if (coinOn(c)) { const g = (b.regime || {}).regime; if (g) (now[g] = now[g] || []).push(c); }
  const rows = REGIME_ORDER.map((g) => ({ g, rule: ruleFor(g), coins: now[g] || [] }));
  const btCell = (rule) => {
    const bt = stratBacktest(rule, "All coins");
    if (!bt || !bt.row) return el("span", { class: "muted", text: "not backtested" });
    const r = bt.row;
    return el("span", {}, `${signed(r.pnl_c)}c per $1 over ${fmtN(r.trades)} trades, ${fmtN(r.months)} months, t ${isNum(r.t_stat) ? r.t_stat.toFixed(1) : "–"}`);
  };
  box.append(el("h3", { text: "Which rule runs in which regime" }),
    el("div", { class: "facts", text: "Regimes are checked top to bottom and the first that applies wins. Backtest: the rule's own trades, all coins pooled, Polymarket monthly ladders on that regime's days, filled at mid − 1c." }),
    el("div", { class: "table-wrap" }, el("table", { class: "map" },
      el("thead", {}, el("tr", {}, ["Regime", "When", "Selling rule", "Backtest", "Coins now"].map((h) => el("th", { class: "l", text: h })))),
      el("tbody", {}, rows.map((x) => el("tr", { class: x.coins.length ? "best" : null },
        el("td", { class: "l" }, el("b", { text: x.g })),
        el("td", { class: "l wrap", text: REGIME_WHEN[x.g] }),
        el("td", { class: "l wrap", text: x.rule.name || x.rule.label }),
        el("td", { class: "l wrap" }, btCell(x.rule)),
        el("td", { class: "l" }, x.coins.length ? el("b", { text: x.coins.join(", ") }) : el("span", { class: "muted", text: "–" }))))))),
    bookLine("All coins"),
    el("p", { class: "strat-note", text: "Weekly ladders were not in either backtest: best bets on them are shown but flagged as untested. " +
      "The trending rule's t-stat is flattered by unusually alike months (18 of 19 positive); the whole sample is a falling market." }));
}
function tile(label, value, note) {
  return el("div", { class: "tile" }, el("div", { class: "label", text: label }), el("div", { class: "value", text: value }), el("div", { class: "note", text: note }));
}

// ------------------------------------------------------------------ best bets
function renderBest() {
  const L = state.latest;
  const rows = (L.best || []).filter((x) => coinOn(x.coin) && kindOn(x.kind));
  let near = 0; const rules = [];
  for (const [c, b] of Object.entries(L.coins)) if (coinOn(c)) {
    rules.push(`${c} (${(b.regime || {}).regime || "no regime"}): ${(b.best_rule || {}).label || "two hurdles"}`);
    for (const l of b.ladders || []) if (kindOn(l.kind)) near += isNum(l.near_best) ? l.near_best : (l.passes_both || 0) - (l.best_bets || 0);
  }
  document.getElementById("best-sub").textContent =
    `Each coin's rule follows its regime (see the map above). Now: ${rules.join("; ")}. ` +
    `Ranked by the rule's edge / capital per day; capital per $1 NO = 100c − YES bid. ` +
    (near > 0 ? `${near} more have a positive edge but miss their rule's minimum or window (see the ladder tables).` : "");
  const box = document.getElementById("best-table"); box.replaceChildren();
  if (!rows.length) { box.append(el("div", { class: "empty", text: "No market passes its coin's rule right now for this filter." })); return; }
  box.append(table([
    { h: "Coin", f: (r) => r.coin, cls: "l" },
    { h: "Market", f: (r) => link(`${r.side} ${r.label}`, r.url), cls: "l" },
    { h: "Ladder", f: (r) => r.ladder, cls: "l" },
    { h: "YES bid", f: (r) => fmtC(r.bid_c) },
    { h: "YES ask", f: (r) => fmtC(r.ask_c) },
    { h: "LV fair", f: (r) => fmtC(r.fair_c), title: "Deribit smile local-vol fair value (derived)" },
    { h: "Rule", f: (r) => r.rule_note ? el("span", {}, r.best_rule || "two hurdles", el("br"), el("span", { class: "muted small", text: r.rule_note })) : (r.best_rule || "two hurdles"), cls: "l" },
    { h: "Edge", f: (r) => fmtC(isNum(r.best_edge_c) ? r.best_edge_c : r.edge_view_c, true), title: "the edge the coin's rule uses: market edge in Stressed, view edge otherwise" },
    { h: "Market edge", f: (r) => fmtC(r.market_edge_c, true), title: "bid − taker fee − LV fair" },
    { h: "View edge", f: (r) => fmtC(r.edge_view_c, true), title: "bid − view fair − taker fee − wick allowance (information in Stressed)" },
    { h: "Per day", f: (r) => fmtPct(isNum(r.best_ret_pct_day) ? r.best_ret_pct_day : r.ret_pct_day, 3), title: "the rule's edge / capital per day" },
    { h: "Distance", f: (r) => fmtPct(r.distance_pct, 1, true) },
  ], rows));
}

// ------------------------------------------------------------------ regime
function renderRegime() {
  const box = document.getElementById("regime-cards"); box.replaceChildren();
  for (const c of COINS) {
    const R = (state.regime || {})[c]; if (!R || !coinOn(c)) continue;
    const r = R.current || {};
    const card = el("div", { class: "card" },
      el("div", { class: "card-head" },
        el("h3", {}, `${c}: `, el("span", { class: "regime-name", text: r.regime || "–" })),
        el("span", { class: "muted small", text: `bar ${r.bar_date || "–"}, closed ${fmtTime(r.bar_close_utc)}` })),
      el("div", { class: "tiles" },
        tile("Implied vol", fmtVol(r.implied), c === "SOL" ? "30-day ATM, smiles (derived)" : "DVOL (reported)"),
        tile("HAR forecast", fmtVol(r.har), "realised, derived"),
        tile("VRP", isNum(r.vrp) ? (r.vrp > 0 ? "+" : "") + r.vrp.toFixed(1) : "–", "implied − HAR; < 0 is Stressed"),
        tile("RATIO", isNum(r.ratio) ? r.ratio.toFixed(2) : "–", "> 1.3 is Stressed"),
        tile("DD30", fmtPct(r.dd30, 1), "< −20% is Trending down"),
        tile("RU30", fmtPct(r.ru30, 1, true), "> +20% is Trending up"),
        tile("Implied rank", isNum(r.implied_pct) ? r.implied_pct.toFixed(0) + "%" : "–", "percentile in its year")),
      el("div", { class: "facts" }, el("span", { text: `Implied: ${r.implied_source || "–"}` }),
        r.implied_filled_days && r.implied_filled_days.length ? el("span", { text: `carried forward on ${r.implied_filled_days.join(", ")} (estimate)` }) : null));
    if (R.history && R.history.date && R.history.date.length > 5) {
      card.append(regimeChart(c, R.history));
      card.append(regimeSpells(R.history));
    }
    box.append(card);
  }
}
function regimeChart(coin, H) {
  const n = H.date.length, pts = H.date.map((d, i) => ({ d, t: Date.parse(d + "T00:00:00Z"), iv: H.implied[i], har: H.har[i], reg: H.regime[i], vrp: H.vrp[i], cl: H.close[i] }));
  const { wrap, tip } = chartShell(`${coin} implied vol and HAR realised-vol forecast, last ${n} daily bars. Values in the table below.`);
  const W = Math.max(320, Math.min(1200, (document.getElementById("regime-cards").clientWidth || 900) - 34)), Hh = 220;
  const m = { l: 40, r: 12, t: 10, b: 26 };
  const vals = pts.flatMap((p) => [p.iv, p.har]).filter(isNum);
  const lo = Math.max(0, Math.floor(Math.min(...vals) / 10) * 10), hi = Math.ceil(Math.max(...vals) / 10) * 10;
  const x = scale(pts[0].t, pts[n - 1].t, m.l, W - m.r), y = scale(lo, hi, Hh - m.b, m.t);
  const svg = sv("svg", { viewBox: `0 0 ${W} ${Hh}`, "aria-hidden": "true" });
  for (const v of linTicks(lo, hi, 5)) {
    svg.append(sv("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
    svg.append(sv("text", { class: "lbl", x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, String(v)));
  }
  svg.append(sv("line", { class: "baseline", x1: m.l, x2: W - m.r, y1: Hh - m.b, y2: Hh - m.b }));
  const months = []; for (const p of pts) { const k = p.d.slice(0, 7); if (!months.length || months[months.length - 1].k !== k) months.push({ k, t: p.t }); }
  const step = Math.ceil(months.length / Math.max(2, Math.floor(W / 90)));
  months.forEach((mo, i) => {
    if (i % step) return;
    const dt = new Date(mo.t);
    svg.append(sv("text", { class: "lbl", x: x(mo.t), y: Hh - 8, "text-anchor": "middle" },
      dt.toLocaleString("en-GB", { month: "short", timeZone: "UTC" }) + (dt.getUTCMonth() === 0 || i === 0 ? " " + dt.getUTCFullYear() : "")));
  });
  const path = (key) => { let d = "", pen = false; for (const p of pts) { if (!isNum(p[key])) { pen = false; continue; } d += (pen ? "L" : "M") + x(p.t).toFixed(1) + "," + y(p[key]).toFixed(1); pen = true; } return d; };
  svg.append(sv("path", { d: path("har"), fill: "none", stroke: "var(--series-2)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  svg.append(sv("path", { d: path("iv"), fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
  const cross = sv("line", { class: "crosshair", y1: m.t, y2: Hh - m.b, visibility: "hidden" });
  const dots = [sv("circle", { r: 4, fill: "var(--series-1)", stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" }),
                sv("circle", { r: 4, fill: "var(--series-2)", stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" })];
  svg.append(cross, ...dots);
  wrap.prepend(svg);
  let cur = n - 1;
  const show = (i) => {
    cur = Math.max(0, Math.min(n - 1, i)); const p = pts[cur], px = x(p.t);
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    [["iv", dots[0]], ["har", dots[1]]].forEach(([k, d]) => { if (isNum(p[k])) { d.setAttribute("cx", px); d.setAttribute("cy", y(p[k])); d.setAttribute("visibility", "visible"); } else d.setAttribute("visibility", "hidden"); });
    const sc = wrap.clientWidth / W;
    showTip(wrap, tip, px * sc, y(isNum(p.iv) ? p.iv : lo) * sc, `Bar ${p.d}: ${p.reg || "no regime"}`,
      [[lineKey("var(--series-1)"), "Implied", fmtVol(p.iv)], [lineKey("var(--series-2)"), "HAR", fmtVol(p.har)],
       ["", "VRP", isNum(p.vrp) ? p.vrp.toFixed(1) : "–"], ["", "Close", fmtPrice(p.cl)]]);
  };
  const hide = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); };
  wrap.addEventListener("pointermove", (ev) => {
    const rect = svg.getBoundingClientRect(), t = x.inv(((ev.clientX - rect.left) / rect.width) * W);
    let best = 0; for (let i = 1; i < n; i++) if (Math.abs(pts[i].t - t) < Math.abs(pts[best].t - t)) best = i;
    show(best);
  });
  wrap.addEventListener("pointerleave", hide);
  wrap.addEventListener("focus", () => show(cur)); wrap.addEventListener("blur", hide);
  wrap.addEventListener("keydown", (ev) => { if (ev.key === "ArrowLeft") { show(cur - 1); ev.preventDefault(); } if (ev.key === "ArrowRight") { show(cur + 1); ev.preventDefault(); } });
  return el("div", {}, legend([[lineKey("var(--series-1)"), coin === "SOL" ? "Implied: 30-day ATM vol (derived)" : "Implied: DVOL (reported)"],
    [lineKey("var(--series-2)"), "HAR realised-vol forecast (derived)"]]), wrap);
}
function regimeSpells(H) {
  const spells = [];
  H.date.forEach((d, i) => {
    const r = H.regime[i] || "No regime", last = spells[spells.length - 1];
    if (last && last.regime === r) { last.to = d; last.days++; } else spells.push({ regime: r, from: d, to: d, days: 1, iv0: H.implied[i] });
  });
  const rows = spells.slice(-12).reverse();
  const counts = {}; H.regime.forEach((r) => { counts[r || "No regime"] = (counts[r || "No regime"] || 0) + 1; });
  return el("details", {}, el("summary", { text: `Regime spells and table view (${H.date.length} bars: ` +
      Object.entries(counts).map(([k, v]) => `${k} ${v}`).join(", ") + ")" }),
    el("div", { class: "table-wrap" }, table([
      { h: "Regime", f: (r) => r.regime, cls: "l" }, { h: "From bar", f: (r) => r.from }, { h: "To bar", f: (r) => r.to }, { h: "Days", f: (r) => r.days },
    ], rows)),
    el("div", { class: "table-wrap" }, table([
      { h: "Bar", f: (r) => r.d, cls: "l" }, { h: "Regime", f: (r) => r.reg || "–", cls: "l" }, { h: "Close", f: (r) => fmtPrice(r.cl) },
      { h: "Implied", f: (r) => fmtVol(r.iv) }, { h: "HAR", f: (r) => fmtVol(r.har) }, { h: "VRP", f: (r) => (isNum(r.vrp) ? r.vrp.toFixed(1) : "–") },
    ], H.date.slice(-30).map((d, j) => { const i = H.date.length - 30 + j; return { d, reg: H.regime[i], cl: H.close[i], iv: H.implied[i], har: H.har[i], vrp: H.vrp[i] }; }).reverse())));
}

// ------------------------------------------------------------------ ladders
function renderLadders() {
  const box = document.getElementById("ladder-cards"); box.replaceChildren();
  let any = false;
  for (const [c, b] of Object.entries(state.latest.coins)) {
    if (!coinOn(c)) continue;
    for (const l of b.ladders || []) {
      if (!kindOn(l.kind)) continue;
      any = true; box.append(ladderCard(c, b, l));
    }
  }
  if (!any) box.append(el("div", { class: "card empty", text: "No live ladder for this filter." }));
}
function ladderCard(coin, b, l) {
  const priced = l.markets.filter((m) => inScope(m) && isNum(m.fair_c));
  const facts = [
    `window ${fmtTime(l.window_start)} – ${fmtTime(l.window_end)}`, `${fmtN(l.days_left, 1)} days left`,
    l.deribit_expiry ? `priced on Deribit ${l.deribit_expiry} (expiry ${fmtN(l.expiry_after_window_h, 0)} h after the window end)` : "not priced",
    l.forward ? `forward ${fmtPrice(l.forward)}` : null, isNum(l.atm_iv) ? `ATM vol ${fmtVol(l.atm_iv)}` : null,
    isNum(l.calib_rmse_pts) ? `smile fit error ${l.calib_rmse_pts.toFixed(2)} vol pts` : null,
    l.closed_markets ? `${l.closed_markets} resolved markets hidden` : null,
  ].filter(Boolean);
  const card = el("div", { class: "card" },
    el("div", { class: "card-head" }, el("h3", {}, link(l.title, l.url)),
      el("span", { class: "muted small", text: `${coin} · ${l.kind}` + (l.best_bets ? ` · ${l.best_bets} best bet${l.best_bets > 1 ? "s" : ""}` : "") })),
    el("div", { class: "facts" }, facts.map((f) => el("span", { text: f }))));
  if (priced.length >= 2) card.append(ladderChart(coin, b, l));
  const rows = l.markets.slice().sort((a, c) => c.level - a.level).filter(inScope);
  const hidden = l.markets.length - rows.length;
  card.append(el("div", { class: "table-wrap" }, rows.length ? table([
    { h: "Market", f: (m) => el("span", {}, `${m.side} ${m.label} `, m.best_bet ? el("span", { class: "pill", text: "best bet" }) : null), cls: "l" },
    { h: "Distance", f: (m) => fmtPct(m.distance_pct, 1, true) },
    { h: "Bid", f: (m) => fmtC(m.bid_c), title: "Polymarket YES best bid (reported)" },
    { h: "Ask", f: (m) => fmtC(m.ask_c), title: "Polymarket YES best ask (reported)" },
    { h: "LV fair", f: (m) => fmtC(m.fair_c), title: "Deribit smile local-vol fair (derived)" },
    { h: "Band", f: (m) => (isNum(m.fair_lo_c) ? `${fmtC(m.fair_lo_c)}–${fmtC(m.fair_hi_c)}` : "–"), title: "fair on the bid and ask smiles" },
    { h: "Bid − fair", f: (m) => fmtC(m.market_margin_c, true), title: "market hurdle passes if ≥ 0" },
    { h: "− fee", f: (m) => fmtC(m.market_edge_c, true), title: "market edge = bid − taker fee − LV fair; Stressed best bet if ≥ 1c" },
    { h: "View fair", f: (m) => fmtC(m.q_view_c) },
    { h: "Fee + wick", f: (m) => (isNum(m.fee_c) ? fmtC(m.fee_c + m.wick_c) : "–") },
    { h: "View edge", f: (m) => fmtC(m.edge_view_c, true), title: "view hurdle passes if > 0" },
    { h: "At −10 / +10 vols", f: (m) => (isNum(m.edge_dn10_c) ? `${fmtC(m.edge_dn10_c, true)} / ${fmtC(m.edge_up10_c, true)}` : "–") },
    { h: "Per day", f: (m) => (m.edge_view_c > 0 ? fmtPct(m.ret_pct_day, 3) : "–"), title: "view edge / capital per day, where the view edge is positive" },
    { h: "Status", f: (m) => m.status + (isNum(m.perp_crossed_by_pct) ? ` (near touch: perp crossed by ${m.perp_crossed_by_pct.toFixed(2)}%)` : ""), cls: "l wrap" },
  ], rows, (m) => (m.best_bet ? "best" : isNum(m.edge_view_c) ? null : "dim")) : el("div", { class: "empty", text: "No market in the tradeable range." })));
  if (hidden) card.append(el("div", { class: "muted small", text: `${hidden} markets hidden: no two-sided quote, touched since they started, or mid outside 0.3c–99.7c. Tick “Show every market” to list them.` }));
  return card;
}
function ladderChart(coin, b, l) {
  const ms = l.markets.filter((m) => inScope(m) && isNum(m.fair_c) && isNum(m.bid_c) && isNum(m.ask_c)).sort((a, c) => a.level - c.level);
  const spot = b.index;
  const { wrap, tip } = chartShell(`${l.title}: Polymarket bid-ask against fair values by level, log scales. Values in the table below.`);
  const W = Math.max(320, Math.min(1200, (document.getElementById("ladder-cards").clientWidth || 900) - 34)), H = 260;
  const m = { l: 44, r: 14, t: 18, b: 28 };
  const lv = ms.map((x) => x.level).concat(isNum(spot) ? [spot] : []);
  const x0 = Math.min(...lv) / 1.04, x1 = Math.max(...lv) * 1.04;
  const vals = ms.flatMap((x) => [x.bid_c, x.ask_c, x.fair_c, x.fair_lo_c, x.q_view_c]).filter((v) => isNum(v) && v > 0);
  const y0 = Math.max(0.03, Math.min(...vals) / 1.6), y1 = 100;
  const x = scale(x0, x1, m.l, W - m.r, true), y = scale(y0, y1, H - m.b, m.t, true);
  const cy = (v) => y(Math.max(y0, Math.min(y1, v)));
  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true" });
  for (const v of [0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30, 100].filter((v) => v >= y0 && v <= y1)) {
    svg.append(sv("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
    svg.append(sv("text", { class: "lbl", x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, centLabel(v)));
  }
  svg.append(sv("line", { class: "baseline", x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
  const nx = Math.max(3, Math.floor(W / 90));
  for (const v of (x1 / x0 < 3 ? linTicks(x0, x1, nx) : logTicks(x0, x1, nx)))
    svg.append(sv("text", { class: "lbl", x: x(v), y: H - 8, "text-anchor": "middle" }, levelLabel(v)));
  for (const side of ["Dip", "Reach"]) {
    const s = ms.filter((q) => q.side === side); if (!s.length) continue;
    const band = s.filter((q) => isNum(q.fair_lo_c) && isNum(q.fair_hi_c));
    if (band.length > 1) {
      const d = band.map((q, i) => (i ? "L" : "M") + x(q.level).toFixed(1) + "," + cy(q.fair_hi_c).toFixed(1)).join("") +
        band.slice().reverse().map((q) => "L" + x(q.level).toFixed(1) + "," + cy(q.fair_lo_c).toFixed(1)).join("") + "Z";
      svg.append(sv("path", { d, fill: "var(--series-2)", "fill-opacity": 0.12, stroke: "none" }));
    }
    const line = (key, color) => {
      const p = s.filter((q) => isNum(q[key])); if (p.length < 2) return;
      svg.append(sv("path", { d: p.map((q, i) => (i ? "L" : "M") + x(q.level).toFixed(1) + "," + cy(q[key]).toFixed(1)).join(""),
        fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    };
    line("fair_c", "var(--series-2)"); line("q_view_c", "var(--series-3)");
  }
  if (isNum(spot)) {
    svg.append(sv("line", { class: "refline", x1: x(spot), x2: x(spot), y1: m.t, y2: H - m.b }));
    svg.append(sv("text", { class: "lbl", x: x(spot) + 4, y: m.t - 6, "text-anchor": x(spot) > W - 120 ? "end" : "start" }, `Index ${fmtPrice(spot)}`));
  }
  for (const q of ms) {
    const top = cy(q.ask_c), bot = cy(q.bid_c), hgt = Math.max(8, bot - top), mid = (top + bot) / 2;
    svg.append(sv("rect", { x: x(q.level) - 4, y: Math.min(top, mid - hgt / 2), width: 8, height: hgt, rx: 4,
      fill: "var(--series-1)", stroke: "var(--surface)", "stroke-width": 2 }));
    if (q.best_bet) svg.append(sv("text", { class: "lbl", x: x(q.level), y: Math.min(top, mid - hgt / 2) - 6, "text-anchor": "middle" }, "best bet"));
  }
  const cross = sv("line", { class: "crosshair", y1: m.t, y2: H - m.b, visibility: "hidden" });
  svg.append(cross);
  wrap.prepend(svg);
  let cur = 0;
  const show = (i) => {
    cur = Math.max(0, Math.min(ms.length - 1, i)); const q = ms[cur], px = x(q.level), sc = wrap.clientWidth / W;
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    showTip(wrap, tip, px * sc, cy(q.ask_c) * sc, `${q.side} ${q.label} (${fmtPct(q.distance_pct, 1, true)})`, [
      [rectKey("var(--series-1)"), "Polymarket bid–ask", `${fmtC(q.bid_c)} – ${fmtC(q.ask_c)}`],
      [lineKey("var(--series-2)"), "LV fair (band)", `${fmtC(q.fair_c)} (${fmtC(q.fair_lo_c)}–${fmtC(q.fair_hi_c)})`],
      [lineKey("var(--series-3)"), "View fair", fmtC(q.q_view_c)],
      ["", "View edge", fmtC(q.edge_view_c, true)]], q.status);
  };
  const hide = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); };
  wrap.addEventListener("pointermove", (ev) => {
    const rect = svg.getBoundingClientRect(), px = ((ev.clientX - rect.left) / rect.width) * W;
    let best = 0; ms.forEach((q, i) => { if (Math.abs(x(q.level) - px) < Math.abs(x(ms[best].level) - px)) best = i; });
    show(best);
  });
  wrap.addEventListener("pointerleave", hide);
  wrap.addEventListener("focus", () => show(cur)); wrap.addEventListener("blur", hide);
  wrap.addEventListener("keydown", (ev) => { if (ev.key === "ArrowLeft") { show(cur - 1); ev.preventDefault(); } if (ev.key === "ArrowRight") { show(cur + 1); ev.preventDefault(); } });
  return el("div", {}, legend([
    [rectKey("var(--series-1)"), "Polymarket YES bid–ask (reported)"],
    [lineKey("var(--series-2)"), "Local-vol fair on Deribit's smile, with bid/ask-smile band (derived)"],
    [lineKey("var(--series-3)"), `Fair at view vol ${fmtVol(b.view_vol)} (derived)`]]), wrap);
}

// ------------------------------------------------------------------ arbitrage
function renderArbs() {
  const box = document.getElementById("arb-table"); box.replaceChildren();
  const T = slugTitles();
  const rows = Object.values(state.latest.coins).flatMap((b) => b.arbs || []).filter((a) => coinOn(a.coin)).sort((a, b) => b.locked_c - a.locked_c);
  if (!rows.length) { box.append(el("div", { class: "empty", text: "None at the quoted prices." })); return; }
  box.append(table([
    { h: "Coin", f: (r) => r.coin, cls: "l" }, { h: "Level", f: (r) => r.pair, cls: "l" },
    { h: "Buy YES in", f: (r) => T[r.buy_yes_in] || r.buy_yes_in, cls: "l" }, { h: "at", f: (r) => fmtC(r.buy_at_c) },
    { h: "Sell YES in", f: (r) => T[r.sell_yes_in] || r.sell_yes_in, cls: "l" }, { h: "at", f: (r) => fmtC(r.sell_at_c) },
    { h: "Locked, net of fees", f: (r) => fmtC(r.locked_c) }, { h: "Annualised", f: (r) => fmtPct(r.annualised_pct, 1) },
  ], rows));
}

// ------------------------------------------------------------------ backtest heatmaps (HTML tables: the table view is the chart)
function renderBacktest() {
  const B = state.backtest; if (!B) return;
  document.getElementById("bt-sub").replaceChildren(`Mean P&L per $1 payout for a seller of YES, by the regime on the day before the trade (${B.period}). ` +
    "Blue: the seller made money; red: lost. Cells with fewer than 5 settlement months show only the mean (†) and are anecdotal, " +
    "as is anything under about 10 months. Full report: ", link("reports/backtest_v2.md", B.report_url), ".");
  const box = document.getElementById("bt-heatmaps"); box.replaceChildren();
  box.append(heatCard("Model: sell every month-end touch at the smile's local-vol fair",
    "Step 3, round-number levels, no spread; Binance settlement.", B.step3_by_regime.filter((r) => r.set === "round"), "months"));
  box.append(heatCard("Polymarket monthly: sell only where bid − fee > smile fair",
    "Step 4, at mid − 1c, 12:00 UTC prices, completed events.", B.pm_pnl_rich_only, "windows"));
  box.append(heatCard("Polymarket monthly: sell every market",
    "Step 4, at mid − 1c, for comparison.", B.pm_pnl_by_regime, "windows"));
}
function heatCard(title, sub, rows, clusterKey) {
  const coins = COINS.filter((c) => coinOn(c) && rows.some((r) => r.coin === c));
  const regs = REGIMES.filter((g) => rows.some((r) => r.regime === g));
  const vmax = 10;
  const cell = (r) => {
    if (!r || !isNum(r.pnl_c)) return el("td", { class: "cell na", text: "–" });
    const f = Math.min(1, Math.abs(r.pnl_c) / vmax), pole = r.pnl_c >= 0 ? "var(--div-pos)" : "var(--div-neg)";
    const td = el("td", { class: "cell", tabindex: "0" });
    td.style.background = `color-mix(in oklab, ${pole} ${Math.round(f * 100)}%, var(--div-mid))`;
    td.style.color = f > 0.55 ? "#ffffff" : "var(--text-primary)";
    const few = !isNum(r.se_c);
    td.textContent = fmtC(r.pnl_c, true) + (few ? " †" : "");
    td.title = `${r.coin}, ${r.regime}: ${fmtC(r.pnl_c, true)} per $1` + (few ? "" : `, se ${fmtC(r.se_c)}, t ${r.t_stat.toFixed(2)}`) +
      `; ${fmtN(r.trades)} trades over ${r[clusterKey]} ${clusterKey === "months" ? "settlement months" : "events"}`;
    td.setAttribute("aria-label", td.title);
    return td;
  };
  const t = el("table", { class: "heat" },
    el("thead", {}, el("tr", {}, el("th", { class: "l", text: "Regime" }), coins.map((c) => el("th", { text: c })))),
    el("tbody", {}, regs.map((g) => el("tr", {}, el("th", { class: "l", text: g }), coins.map((c) => cell(rows.find((r) => r.coin === c && r.regime === g)))))));
  const tt = el("table", {},
    el("thead", {}, el("tr", {}, ["Coin", "Regime", "P&L c/$1", "se", "t", "Trades", clusterKey === "months" ? "Months" : "Events", "Hit %"].map((h, i) => el("th", { class: i < 2 ? "l" : null, text: h })))),
    el("tbody", {}, rows.filter((r) => coins.includes(r.coin)).map((r) => el("tr", {},
      el("td", { class: "l", text: r.coin }), el("td", { class: "l", text: r.regime }), el("td", { text: fmtC(r.pnl_c, true) }),
      el("td", { text: isNum(r.se_c) ? fmtC(r.se_c) : "–" }), el("td", { text: isNum(r.t_stat) ? r.t_stat.toFixed(2) : "–" }),
      el("td", { text: fmtN(r.trades) }), el("td", { text: String(r[clusterKey]) }), el("td", { text: fmtPct(r.hit_pct, 1) })))));
  return el("div", { class: "card" }, el("h3", { text: title }), el("div", { class: "facts", text: sub }),
    el("div", { class: "table-wrap" }, t),
    el("div", { class: "legend" }, el("span", { class: "key" }, rectKey("var(--div-neg)"), `lost ${vmax}c or more`),
      el("span", { class: "key" }, rectKey("var(--div-mid)"), "0"), el("span", { class: "key" }, rectKey("var(--div-pos)"), `made ${vmax}c or more`)),
    el("details", {}, el("summary", { text: "Standard errors, t-stats and trade counts" }), el("div", { class: "table-wrap" }, tt)));
}

// ------------------------------------------------------------------ main
function renderBody() { renderOverview(); renderBest(); renderRegime(); renderLadders(); renderArbs(); renderBacktest(); }
async function getJSON(name) {
  const r = await fetch(`data/${name}?t=${Math.floor(Date.now() / 300000)}`, { cache: "no-store" });
  if (!r.ok) throw new Error(`${name}: HTTP ${r.status}`);
  return r.json();
}
function initTheme() {
  const btn = document.getElementById("theme-btn"), root = document.documentElement;
  const saved = localStorage.getItem("theme"); if (saved) root.dataset.theme = saved;
  const label = () => { const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches; btn.textContent = dark ? "Light theme" : "Dark theme"; return dark; };
  label();
  btn.addEventListener("click", () => { const dark = label(); root.dataset.theme = dark ? "light" : "dark"; localStorage.setItem("theme", root.dataset.theme); label(); });
}
async function main() {
  initTheme();
  try {
    const [latest, regime, backtest] = await Promise.all([getJSON("latest.json"), getJSON("regime.json").catch(() => ({})), getJSON("backtest.json").catch(() => null)]);
    Object.assign(state, { latest, regime, backtest });
  } catch (e) {
    document.getElementById("asof").textContent = `Could not load the data files (${e.message}). The hourly job may not have run yet.`;
    return;
  }
  document.getElementById("kind-filter").addEventListener("change", (ev) => { state.kind = ev.target.value; renderBody(); });
  document.getElementById("show-all").addEventListener("change", (ev) => { state.showAll = ev.target.checked; renderLadders(); });
  let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { renderRegime(); renderLadders(); }, 200); });
  renderHeader(); renderFilters(); renderBody();
}
main();
