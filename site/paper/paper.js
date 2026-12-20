/* Paper trading book - renders site/data/paper.json (written by model/paper.py on every monitor run).
   Vanilla JS, inline SVG. All text from the data files goes in through textContent, never innerHTML. */
"use strict";

const SVGNS = "http://www.w3.org/2000/svg";
const COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
const state = { data: null, backtest: null, book: null };

// ------------------------------------------------------------------ helpers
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
function fmtN(v, d = 0) { return isNum(v) ? v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }) : "–"; }
function fmtUsd(v, plus, d = 0) { return isNum(v) ? (v < 0 ? "−$" : plus && v > 0 ? "+$" : "$") + fmtN(Math.abs(v), d) : "–"; }
function fmtPct(v, d = 1, plus) { return isNum(v) ? (v < 0 ? "−" : plus && v > 0 ? "+" : "") + Math.abs(v).toFixed(d) + "%" : "–"; }
function fmtC(v, plus) {
  if (!isNum(v)) return "–";
  const a = Math.abs(v), s = a < 1 ? a.toFixed(2) : a < 10 ? a.toFixed(1) : a.toFixed(0);
  return (v < 0 ? "−" : plus && v > 0 ? "+" : "") + s + "c";
}
function fmtTime(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
}
function fmtDate(s) {
  if (!s) return "–";
  return new Date(s.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}
function sign(v) { return isNum(v) ? (v > 0 ? "pos" : v < 0 ? "neg" : null) : null; }
function safeUrl(u) { return typeof u === "string" && /^https:\/\/(polymarket\.com|github\.com)\//.test(u) ? u : null; }
function link(text, url) { const u = safeUrl(url); return u ? el("a", { href: u, target: "_blank", rel: "noopener", text }) : text; }
function lineKey(color, dash) {
  return sv("svg", { width: 18, height: 10, "aria-hidden": "true" },
    sv("line", { x1: 1, y1: 5, x2: 17, y2: 5, stroke: color, "stroke-width": 2, "stroke-linecap": "round", "stroke-dasharray": dash }));
}
function rectKey(color, opacity) {
  return sv("svg", { width: 12, height: 12, "aria-hidden": "true" },
    sv("rect", { x: 1, y: 1, width: 10, height: 10, rx: 2, fill: color, "fill-opacity": opacity == null ? 1 : opacity }));
}
function legend(items) { return el("div", { class: "legend" }, items.map(([key, text]) => el("span", { class: "key" }, key, text))); }
function table(cols, rows, rowClass) {
  const thead = el("thead", {}, el("tr", {}, cols.map((c) => el("th", { class: c.cls, title: c.title, text: c.h }))));
  const tbody = el("tbody", {}, rows.map((r) => el("tr", { class: rowClass ? rowClass(r) : null },
    cols.map((c) => { const v = c.f(r); const cls = [c.cls, c.tone ? sign(c.tone(r)) : null].filter(Boolean).join(" ");
      return el("td", { class: cls || null }, v instanceof Node ? v : String(v)); }))));
  return el("table", {}, thead, tbody);
}
function empty(text) { return el("div", { class: "empty", text }); }
function scale(d0, d1, r0, r1) {
  const s = (x) => r0 + ((x - d0) / (d1 - d0 || 1)) * (r1 - r0);
  s.inv = (p) => d0 + ((p - r0) / (r1 - r0)) * (d1 - d0);
  return s;
}
function linTicks(lo, hi, n) {
  const raw = (hi - lo) / n || 1, p = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * p).reduce((a, b) => (Math.abs((hi - lo) / b - n) < Math.abs((hi - lo) / a - n) ? b : a));
  const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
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
function tile(label, value, note, cls, tone) {
  return el("div", { class: "tile" + (cls ? " " + cls : "") }, el("div", { class: "label", text: label }),
    el("div", { class: "value" + (tone ? " " + tone : ""), text: value }), note ? el("div", { class: "note", text: note }) : null);
}
const books = () => state.data.books;
const bookOf = (id) => books().find((b) => b.id === id);
const colorOf = (id) => COLORS[Math.max(0, books().findIndex((b) => b.id === id)) % COLORS.length];
const dashOf = (b) => (b.scope === "all" ? "5 4" : null);

// ------------------------------------------------------------------ header and book picker
function renderHeader() {
  const D = state.data, asof = new Date(D.asof), ageH = (Date.now() - asof.getTime()) / 3.6e6;
  const ago = ageH < 1 ? Math.round(ageH * 60) + " min ago" : ageH.toFixed(1) + " h ago";
  document.getElementById("asof").textContent = D.first_day
    ? `Updated ${fmtTime(D.asof)} (${ago}). Started ${fmtDate(D.first_day)} with ${fmtUsd(D.start_usd)}: day ${D.calendar_days}. Next daily step: ${D.next_step}.`
    : `Updated ${fmtTime(D.asof)} (${ago}). The book starts with ${fmtUsd(D.start_usd)} at its first daily step: ${D.next_step}.`;
  const box = document.getElementById("notices"); box.replaceChildren();
  if (ageH > 4) box.append(el("div", { class: "notice", text: `The data is ${ageH.toFixed(1)} hours old: the hourly job may have failed or been delayed.` }));
  const missed = Object.entries(D.missed_days || {}).filter(([, n]) => n > 0);
  if (missed.length) box.append(el("div", { class: "notice", text: "Days with no daily step (no run after 12:00 UTC): " + missed.map(([c, n]) => `${c} ${n}`).join(", ") + "." }));
  const notes = document.getElementById("notes"); notes.replaceChildren(...(D.notes || []).map((n) => el("li", { text: n })));
}
function renderPicker() {
  const box = document.getElementById("book-filter"); box.replaceChildren();
  for (const b of books()) box.append(el("button", { type: "button", "aria-pressed": String(b.id === state.book), title: b.name,
    onclick: () => { state.book = b.id; renderPicker(); renderBook(); } }, lineKey(colorOf(b.id), dashOf(b)), " " + (b.short || b.id)));
}

// ------------------------------------------------------------------ the selected book
function renderHero(b) {
  const s = b.stats, bt = b.backtest;
  document.getElementById("book-name").textContent = b.name;
  document.getElementById("book-sub").textContent = (b.note ? b.note + " " : "") +
    `Stake ${b.stake_pct}% of the coin's sub-account per signal` + (isNum(b.market_cap_pct) ? `, at most ${b.market_cap_pct}% in one market` : ", no market cap") +
    (b.fill === "top" ? "; the whole stake fills at the best bid." : "; fills only as deep as the order book allows at prices that still pass the rule.");
  const early = (s.days || 0) < 30;
  const box = document.getElementById("hero");
  box.replaceChildren(
    tile("Equity, marked now", fmtUsd(s.value), `${fmtUsd(s.pnl, true)} (${fmtPct(s.return_pct, 2, true)}) since start`, "big", sign(s.pnl)),
    tile("Realised P&L", fmtUsd(s.realised, true), `${s.settled} settled: ${s.won} won, ${s.lost} lost`, null, sign(s.realised)),
    tile("Unrealised P&L", fmtUsd(s.unrealised, true), `${s.open_positions} open positions at the mid`, null, sign(s.unrealised)),
    tile("Cash", fmtUsd(s.cash), `${fmtPct(s.deployed_pct, 1)} of equity in positions`),
    tile("Max drawdown", fmtPct(s.max_drawdown_pct, 1), `now ${fmtPct(s.drawdown_pct, 1)}` + (bt ? `; backtest ${fmtPct(bt.max_drawdown_pct, 1)}` : "")),
    tile("Sharpe", early ? "–" : fmtN(s.sharpe, 2), early ? `after 30 days (now ${s.days})` : (bt ? `backtest ${fmtN(bt.sharpe, 2)}` : "annualised")),
    tile("Annual return", early ? "–" : fmtPct(s.ann_return_pct, 1, true), early ? "after 30 days" : (bt ? `backtest ${fmtPct(bt.ann_return_pct, 1, true)}` : "compounded")),
    tile("Fill rate", fmtPct(s.fill_rate_pct, 0), `${fmtUsd(s.filled_usd)} filled of ${fmtUsd(s.capped_usd)} after caps`),
    tile("P&L per $1 payout", fmtC(s.pnl_per_payout_c, true), s.settled_fills ? `${s.settled_fills} settled fills` : "no settled fills yet"),
  );
}

function renderEquity() {
  const box = document.getElementById("equity"); box.replaceChildren();
  const D = state.data, bs = books().filter((b) => b.equity && b.equity.date.length);
  if (!bs.length) { box.append(empty("The curve starts at the first daily step.")); return; }
  const dates = bs[0].equity.date, n = dates.length, start = D.start_usd;
  const main = books().find((b) => b.headline) || books()[0], bt = main.backtest;
  // backtest band: start x (1 + r)^t, times exp(+-sd sqrt t), t in years since the first day
  const band = bt && isNum(bt.ann_return_pct) && isNum(bt.ann_vol_pct) ? dates.map((_, i) => {
    const t = i / 365, mu = Math.log(1 + bt.ann_return_pct / 100), sd = (bt.ann_vol_pct / 100) * Math.sqrt(t);
    return [start * Math.exp(mu * t - sd), start * Math.exp(mu * t), start * Math.exp(mu * t + sd)];
  }) : null;
  let lo = start, hi = start;
  for (const b of bs) for (const v of b.equity.value) if (isNum(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  if (band) for (const [a, , c] of band) { lo = Math.min(lo, a); hi = Math.max(hi, c); }
  const pad = Math.max((hi - lo) * 0.08, start * 0.002); lo -= pad; hi += pad;
  const W = Math.max(320, box.clientWidth - 32), H = 300, m = { l: 64, r: 16, t: 12, b: 28 };
  const x = scale(0, Math.max(1, n - 1), m.l, W - m.r), y = scale(lo, hi, H - m.b, m.t);
  const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, "aria-hidden": "true" });
  for (const v of linTicks(lo, hi, 5)) {
    svg.append(sv("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
    svg.append(sv("text", { class: "lbl", x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, "$" + (v >= 1e4 ? +(v / 1e3).toFixed(1) + "k" : fmtN(v))));
  }
  svg.append(sv("line", { class: "baseline", x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
  const step = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(W / 80))));
  for (let i = 0; i < n; i += step) svg.append(sv("text", { class: "lbl", x: x(i), y: H - 8, "text-anchor": n === 1 ? "middle" : i === 0 ? "start" : "middle" }, fmtDate(dates[i])));
  if (band && n > 1) {
    const d = band.map((q, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(q[2]).toFixed(1)).join("") +
      band.slice().reverse().map((q, j) => "L" + x(n - 1 - j).toFixed(1) + "," + y(q[0]).toFixed(1)).join("") + "Z";
    svg.append(sv("path", { d, fill: "var(--text-secondary)", "fill-opacity": 0.12, stroke: "none" }));
    svg.append(sv("path", { d: band.map((q, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(q[1]).toFixed(1)).join(""),
      fill: "none", stroke: "var(--text-secondary)", "stroke-width": 1.5, "stroke-dasharray": "2 4" }));
  }
  for (const b of bs.slice().reverse()) {
    const v = b.equity.value, c = colorOf(b.id);
    if (n > 1) svg.append(sv("path", { d: v.map((q, i) => (i ? "L" : "M") + x(i).toFixed(1) + "," + y(q).toFixed(1)).join(""),
      fill: "none", stroke: c, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round", "stroke-dasharray": dashOf(b) }));
    svg.append(sv("circle", { cx: x(n - 1), cy: y(v[n - 1]), r: 4, fill: c, stroke: "var(--surface)", "stroke-width": 2 }));
  }
  const cross = sv("line", { class: "crosshair", y1: m.t, y2: H - m.b, visibility: "hidden" });
  svg.append(cross);
  const wrap = el("div", { class: "chart", tabindex: "0", role: "img", "aria-label": "Equity of each paper book by day; values are in the table below." });
  const tip = el("div", { class: "tooltip", role: "status" }); wrap.append(svg, tip);
  let cur = n - 1;
  const show = (i) => {
    cur = Math.max(0, Math.min(n - 1, i)); const px = x(cur), sc = wrap.clientWidth / W;
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    const rows = bs.map((b) => [lineKey(colorOf(b.id), dashOf(b)), b.short || b.id, fmtUsd(b.equity.value[cur])]);
    if (band) rows.push([rectKey("var(--text-secondary)", 0.3), "Backtest range, main book", `${fmtUsd(band[cur][0])} – ${fmtUsd(band[cur][2])}`]);
    showTip(wrap, tip, px * sc, y(bs[0].equity.value[cur]) * sc, fmtDate(dates[cur]) + (cur === n - 1 ? " (now)" : ""), rows);
  };
  const hide = () => { tip.style.display = "none"; cross.setAttribute("visibility", "hidden"); };
  wrap.addEventListener("pointermove", (ev) => {
    const r = svg.getBoundingClientRect(); show(Math.round(x.inv(((ev.clientX - r.left) / r.width) * W)));
  });
  wrap.addEventListener("pointerleave", hide);
  wrap.addEventListener("focus", () => show(cur)); wrap.addEventListener("blur", hide);
  wrap.addEventListener("keydown", (ev) => { if (ev.key === "ArrowLeft") { show(cur - 1); ev.preventDefault(); } if (ev.key === "ArrowRight") { show(cur + 1); ev.preventDefault(); } });
  box.append(legend([...bs.map((b) => [lineKey(colorOf(b.id), dashOf(b)), b.short || b.id]),
    ...(band ? [[rectKey("var(--text-secondary)", 0.3), `Backtest ±1 sd, main book (${fmtPct(bt.ann_return_pct, 0, true)} a year)`]] : [])]), wrap);
  if (n < 3) box.append(el("p", { class: "sub small", text: "Only a few days so far: the curve fills in one point a day." }));
}

function renderBooks() {
  const box = document.getElementById("books-table"); box.replaceChildren();
  box.append(table([
    { h: "Book", f: (b) => el("span", { class: "key" }, lineKey(colorOf(b.id), dashOf(b)), " " + (b.short || b.id)), cls: "l" },
    { h: "Equity", f: (b) => fmtUsd(b.stats.value) },
    { h: "P&L", f: (b) => fmtUsd(b.stats.pnl, true), tone: (b) => b.stats.pnl },
    { h: "Return", f: (b) => fmtPct(b.stats.return_pct, 2, true), tone: (b) => b.stats.return_pct },
    { h: "Realised", f: (b) => fmtUsd(b.stats.realised, true) },
    { h: "Max DD", f: (b) => fmtPct(b.stats.max_drawdown_pct, 1) },
    { h: "Sharpe", f: (b) => fmtN(b.stats.sharpe, 2), title: "After 30 days of history" },
    { h: "In positions", f: (b) => fmtPct(b.stats.deployed_pct, 1) },
    { h: "Open", f: (b) => b.stats.open_positions },
    { h: "Fills", f: (b) => b.stats.fills },
    { h: "Fill rate", f: (b) => fmtPct(b.stats.fill_rate_pct, 0), title: "Dollars filled / dollars the sizing and caps allowed" },
    { h: "Won / lost", f: (b) => `${b.stats.won} / ${b.stats.lost}` },
    { h: "c per $1", f: (b) => fmtC(b.stats.pnl_per_payout_c, true), title: "P&L per $1 payout on settled fills" },
  ], books(), (b) => (b.id === state.book ? "best" : null)));
  const cmp = document.getElementById("cmp-table"); cmp.replaceChildren();
  const withBt = books().filter((b) => b.backtest);
  if (!withBt.length) return;
  const rows = [["Annual return", (s) => fmtPct(s.ann_return_pct, 1, true), (t) => fmtPct(t.ann_return_pct, 1, true)],
    ["Annual volatility", (s) => fmtPct(s.ann_vol_pct, 1), (t) => fmtPct(t.ann_vol_pct, 1)],
    ["Sharpe", (s) => fmtN(s.sharpe, 2), (t) => fmtN(t.sharpe, 2)],
    ["Max drawdown", (s) => fmtPct(s.max_drawdown_pct, 1), (t) => fmtPct(t.max_drawdown_pct, 1)],
    ["Days", (s) => fmtN(s.days), (t) => "~740"]];
  const cols = [{ h: "", f: (r) => r[0], cls: "l" }];
  for (const b of withBt) {
    cols.push({ h: `${b.short}: paper`, f: (r) => r[1](b.stats) });
    cols.push({ h: "backtest", f: (r) => r[2](b.backtest), title: b.backtest.source });
  }
  cmp.append(el("h3", { text: "Paper against backtest" }), table(cols, rows, () => "cmp"),
    el("p", { class: "sub small" }, "Backtests: ", ...withBt.filter((b, i, a) => a.findIndex((q) => q.backtest.url === b.backtest.url) === i)
      .flatMap((b, i) => [i ? "; " : "", link(b.backtest.label, b.backtest.url), ` (${b.backtest.period}, ${b.backtest.source})`]),
      ". The backtests fill any size at mid − 1c; the paper books fill at real bids."));
}

function renderOpen(b) {
  const D = state.data, box = document.getElementById("open-table"); box.replaceChildren();
  const rows = D.open_positions.filter((p) => p.book === b.id);
  const maxPay = rows.reduce((a, p) => a + (p.max_payout_usd || 0), 0), cost = rows.reduce((a, p) => a + (p.cost_usd || 0), 0);
  document.getElementById("open-sub").textContent = rows.length
    ? `${rows.length} NO positions costing ${fmtUsd(cost)}; they pay ${fmtUsd(maxPay)} if no level is touched. Marked at the Polymarket mid now.`
    : "No open positions.";
  if (!rows.length) return;
  box.append(table([
    { h: "Coin", f: (p) => p.coin, cls: "l" },
    { h: "Market", f: (p) => link(`${p.side || ""} ${p.label || p.key}`, p.url), cls: "l" },
    { h: "Ladder", f: (p) => p.ladder || "–", cls: "l" },
    { h: "Distance", f: (p) => fmtPct(p.distance_pct, 1, true), title: "Level vs Deribit index now" },
    { h: "Days left", f: (p) => fmtN(p.days_left, 1) },
    { h: "Entries", f: (p) => p.entries, title: "Daily signals filled in this market" },
    { h: "NO shares", f: (p) => fmtN(p.shares, 0) },
    { h: "Avg NO cost", f: (p) => fmtC(p.avg_no_c) },
    { h: "Cost", f: (p) => fmtUsd(p.cost_usd) },
    { h: "YES mid now", f: (p) => fmtC(p.mark_yes_c) },
    { h: "Value", f: (p) => fmtUsd(p.value_usd) },
    { h: "Unrealised", f: (p) => fmtUsd(p.unrealised_usd, true), tone: (p) => p.unrealised_usd },
    { h: "Pays if untouched", f: (p) => fmtUsd(p.max_payout_usd) },
    { h: "Rule", f: (p) => (p.tested === false ? "untested" : (p.rule || "").split(":")[0]), cls: "l" },
    { h: "Note", f: (p) => (p.touched_on_perp ? "touched on Deribit perp, awaiting resolution" : ""), cls: "l" },
  ], rows, (p) => (p.touched_on_perp ? "dim" : null)));
}

function renderCoinRule(b) {
  const cb = document.getElementById("coin-table"); cb.replaceChildren();
  const coins = state.data.coins;
  cb.append(table([
    { h: "Coin", f: (c) => c, cls: "l" },
    { h: "Equity", f: (c) => fmtUsd(b.by_coin[c].value) },
    { h: "P&L", f: (c) => fmtUsd(b.by_coin[c].pnl, true), tone: (c) => b.by_coin[c].pnl },
    { h: "Realised", f: (c) => fmtUsd(b.by_coin[c].realised, true) },
    { h: "Cash", f: (c) => fmtUsd(b.by_coin[c].cash) },
    { h: "Open", f: (c) => b.by_coin[c].open_positions },
    { h: "Fills", f: (c) => b.by_coin[c].fills },
    { h: "Max DD", f: (c) => fmtPct(b.by_coin[c].max_drawdown_pct, 1) },
  ], coins.filter((c) => b.by_coin[c])));
  const rb = document.getElementById("rule-table"); rb.replaceChildren();
  const rules = Object.entries(b.by_rule || {});
  if (!rules.length) { rb.append(empty("No fills yet.")); return; }
  const bt = state.data.backtest_rules || (state.backtest && state.backtest.strategies) || {};
  rb.append(table([
    { h: "Rule", f: ([r]) => r === "R3c:stressed" ? "R3c, Stressed" : r === "E14:trend" ? "E14, Trending" : r + " (untested)", cls: "l" },
    { h: "Fills", f: ([, v]) => v.fills }, { h: "Settled", f: ([, v]) => v.settled },
    { h: "Staked", f: ([, v]) => fmtUsd(v.staked) },
    { h: "c per $1, paper", f: ([, v]) => fmtC(v.pnl_per_payout_c, true), tone: ([, v]) => v.pnl_per_payout_c },
    { h: "backtest", f: ([r]) => { const a = bt[r] && bt[r].by_coin && bt[r].by_coin["All coins"]; return a ? `${fmtC(a.pnl_c, true)} (${a.trades} trades)` : "–"; } },
  ], rules));
}

function renderClosed(b) {
  const box = document.getElementById("closed-table"); box.replaceChildren();
  const rows = state.data.closed_positions.filter((p) => p.book === b.id);
  if (!rows.length) { box.append(empty("Nothing has settled yet.")); return; }
  box.append(table([
    { h: "Resolved", f: (p) => fmtDate(p.resolved_at), cls: "l" },
    { h: "Coin", f: (p) => p.coin, cls: "l" },
    { h: "Market", f: (p) => link(`${p.side || ""} ${p.label || p.key}`, p.url), cls: "l" },
    { h: "Ladder", f: (p) => p.ladder || "–", cls: "l" },
    { h: "Outcome", f: (p) => p.outcome, cls: "l" },
    { h: "Entries", f: (p) => p.entries },
    { h: "Cost", f: (p) => fmtUsd(p.cost_usd) },
    { h: "Payout", f: (p) => fmtUsd(p.payout_usd) },
    { h: "P&L", f: (p) => fmtUsd(p.pnl_usd, true), tone: (p) => p.pnl_usd },
    { h: "Per $1 staked", f: (p) => fmtC(p.pnl_per_dollar_c, true) },
  ], rows));
}

function renderFills(b) {
  const box = document.getElementById("fills-table"); box.replaceChildren();
  const rows = state.data.fills.filter((f) => f.book === b.id).slice(0, 150);
  if (!rows.length) { box.append(empty("No signals yet.")); return; }
  box.append(table([
    { h: "Time", f: (f) => fmtTime(f.ts), cls: "l" },
    { h: "Coin", f: (f) => f.coin, cls: "l" },
    { h: "Market", f: (f) => link(`${f.side || ""} ${f.label || f.key}`, f.url), cls: "l" },
    { h: "Rule", f: (f) => (f.tested === false ? "untested" : (f.rule || "").split(":")[0]), cls: "l" },
    { h: "Bid", f: (f) => fmtC(f.bid_c) }, { h: "Fair", f: (f) => fmtC(f.fair_c) },
    { h: "Edge", f: (f) => fmtC(f.edge_c, true), title: "bid − fee − smile fair (or the view edge for the two-hurdle rule)" },
    { h: "Limit", f: (f) => fmtC(f.limit_c), title: "Lowest YES price at which the rule still passes" },
    { h: "Depth to limit", f: (f) => fmtUsd(f.depth_usd), title: "NO cost available in the order book at or above the limit" },
    { h: "Wanted", f: (f) => fmtUsd(f.wanted_usd) },
    { h: "After caps", f: (f) => fmtUsd(f.capped_usd) },
    { h: "Filled", f: (f) => fmtUsd(f.filled_usd) },
    { h: "Avg YES", f: (f) => fmtC(f.avg_yes_c) },
    { h: "Limited by", f: (f) => f.limited_by || "", cls: "l" },
  ], rows, (f) => (f.filled_usd > 0 ? null : "dim")));
}

function renderDays() {
  const D = state.data, box = document.getElementById("days-table"); box.replaceChildren();
  document.getElementById("days-sub").textContent = `Each coin's daily step: settle, mark, then enter. The book's first day was ${fmtDate(D.first_day)}.`;
  const rows = (D.days || []).slice().reverse().slice(0, 60);
  if (!rows.length) { box.append(empty(`No daily step yet. The first one is ${D.next_step}.`)); return; }
  box.append(table([
    { h: "Date", f: (r) => fmtDate(r.date), cls: "l" }, { h: "Coin", f: (r) => r.coin, cls: "l" },
    { h: "Run", f: (r) => fmtTime(r.ts), cls: "l" }, { h: "Regime", f: (r) => r.regime || "–", cls: "l" },
    { h: "Signals", f: (r) => r.signals }, { h: "From tested rules", f: (r) => r.tested_signals },
    { h: "Status", f: (r) => r.status, cls: "l" },
  ], rows));
}

function renderBook() {
  const b = bookOf(state.book);
  renderHero(b); renderBooks(); renderOpen(b); renderCoinRule(b); renderClosed(b); renderFills(b);
}

// ------------------------------------------------------------------ main
async function getJSON(name) {
  const r = await fetch(`../data/${name}?t=${Math.floor(Date.now() / 300000)}`, { cache: "no-store" });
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
    const [data, backtest] = await Promise.all([getJSON("paper.json"), getJSON("backtest.json").catch(() => null)]);
    Object.assign(state, { data, backtest });
  } catch (e) {
    document.getElementById("asof").textContent = `Could not load the paper book (${e.message}). It appears after the first monitor run with the paper book.`;
    return;
  }
  state.book = (books().find((b) => b.headline) || books()[0]).id;
  renderHeader(); renderPicker(); renderEquity(); renderBook(); renderDays();
  let rt; window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(renderEquity, 200); });
}
main();
