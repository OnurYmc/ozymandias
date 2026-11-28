const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};
const getJSON = (url) => fetch(url).then((r) => r.json());
const pct = (x) => Math.round(x * 100) + "%";
const SVG = "http://www.w3.org/2000/svg";

const TOPIC_COLORS = {
  politics: "#7fb2f0",
  technology: "#b79cf2",
  conflict: "#e0796b",
  economy: "#e8b04a",
  business: "#d9c27a",
  health: "#6bdca6",
  climate: "#7fd08a",
  disaster: "#f2a65a",
  science: "#5fc8d0",
  society: "#c9a3e8",
  culture: "#d58bc4",
  sports: "#a6c86b",
};
const topicColor = (name) => TOPIC_COLORS[name] || "#8f9bab";

function fmtDay(iso, opts = { day: "numeric", month: "short" }) {
  if (!iso) return "";
  const d = new Date(iso + "T12:00:00");
  return d.toLocaleDateString("en-GB", opts);
}

function relDue(iso) {
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  const days = Math.round((new Date(iso + "T12:00:00") - today) / 86400000);
  if (days <= 0) return "due today";
  if (days === 1) return "due tomorrow";
  return `due ${fmtDay(iso)} · in ${days} days`;
}

function icon(d, size = 12) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", d);
  svg.append(path);
  return svg;
}
const ICON_HIT = "M5 12l5 5 9-10";
const ICON_MISS = "M6 6l12 12M18 6L6 18";

const bgImage = (node, url) => {
  if (url) node.style.backgroundImage = `url("${encodeURI(url)}")`;
};

/* ---- the wall ---- */

function renderWall(data) {
  const wall = $("wall");
  wall.replaceChildren();
  if (!data.screens.length) {
    wall.append(el("p", "empty", "No stories yet. Run: python -m ozymandias run-all"));
    return;
  }
  const maxOutlets = Math.max(...data.screens.map((s) => s.n_sources), 1);
  data.screens.forEach((s, i) => {
    const card = el("button", "story" + (i < 2 ? " lead" : ""));
    const image = s.articles.find((a) => a.image)?.image;

    const photo = el("div", "photo" + (image ? "" : " none"), image ? null : s.category || "");
    if (image) {
      bgImage(photo, image);
      // If the picture fails to load, fall back to the plain tile.
      const probe = new Image();
      probe.onerror = () => {
        photo.style.backgroundImage = "";
        photo.classList.add("none");
        photo.textContent = s.category || "";
      };
      probe.src = image;
    }

    const meta = el("div", "meta");
    const dot = el("span", "dot");
    dot.style.background = topicColor(s.category);
    meta.append(dot, el("span", "cat", s.category || "story"));
    if (s.region) meta.append(el("span", "region", "· " + s.region));
    if (s.first_seen === data.day) meta.append(el("span", "new", "New"));

    const reach = el("div", "reach");
    const track = el("div", "track");
    const fill = el("div", "fill");
    fill.style.width = (s.n_sources / maxOutlets) * 100 + "%";
    track.append(fill);
    reach.append(track, el("span", null, `${s.n_sources} outlets`));

    const body = el("div", "body");
    body.append(meta, el("div", "headline", s.headline || s.articles[0]?.title || ""), reach);
    card.append(photo, body);
    card.addEventListener("click", () => showDetail(s, image));
    wall.append(card);
  });
}

function showDetail(s, image) {
  const body = $("detail-body");
  body.replaceChildren();
  if (image) {
    const photo = el("div", "photo");
    bgImage(photo, image);
    body.append(photo);
  }
  const inner = el("div", "inner");
  inner.append(
    el("div", "meta", [s.category, s.region, (s.moods || []).join(", "), `first seen ${fmtDay(s.first_seen)}`]
      .filter(Boolean).join(" · ")),
    el("h3", null, s.headline || "Unlabelled story")
  );
  if (s.summary) inner.append(el("p", null, s.summary));
  const list = el("ul");
  for (const a of s.articles) {
    const li = el("li");
    const link = el("a", null, a.title);
    if (/^https?:\/\//.test(a.url)) link.href = a.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    li.append(el("span", null, a.source), link);
    list.append(li);
  }
  inner.append(list);
  body.append(inner);
  $("detail").showModal();
}

/* ---- the reading ---- */

function fillList(id, items) {
  const list = $(id);
  list.replaceChildren();
  if (!items || !items.length) list.append(el("li", "dim", "—"));
  for (const item of items || []) list.append(el("li", null, item));
}

function renderReading(data, nStories) {
  const r = data.reading;
  $("mood").textContent = r ? r.mood : "No reading for this day yet";
  $("overview").textContent = r ? r.overview : "The daily reading appears a few minutes after the PC starts.";
  const themes = $("themes");
  themes.replaceChildren();
  (r?.themes || []).forEach((t, i) => {
    const li = el("li");
    const text = el("div");
    text.append(el("div", "name", t.name), el("div", "detail", t.detail));
    li.append(el("span", "num", String(i + 1).padStart(2, "0")), text);
    themes.append(li);
  });
  fillList("rising", r?.rising);
  fillList("fading", r?.fading);
  const parts = [`${nStories} stories`];
  if (r) parts.push(`read by ${data.model}`);
  $("status").textContent = parts.join(" · ");
}

/* ---- coverage share ---- */

function renderShares(trends, day) {
  const box = $("shares");
  box.replaceChildren();
  const i = trends.days.indexOf(day);
  if (i < 0) return;
  const rows = trends.categories
    .map((c) => ({ name: c.name, now: c.shares[i], prev: i > 0 ? c.shares[i - 1] : null }))
    .filter((c) => c.now > 0)
    .sort((a, b) => b.now - a.now)
    .slice(0, 6);
  const max = Math.max(...rows.map((r) => r.now), 0.01);
  for (const r of rows) {
    const row = el("div", "share");
    const track = el("div", "track");
    const fill = el("div", "fill");
    fill.style.width = (r.now / max) * 100 + "%";
    fill.style.background = topicColor(r.name);
    track.append(fill);
    const change = r.prev == null ? 0 : Math.round((r.now - r.prev) * 100);
    const delta = el("span", "delta" + (change > 0 ? " up" : ""),
      change === 0 ? "·" : (change > 0 ? "+" : "−") + Math.abs(change));
    row.append(el("span", "name", r.name), track, el("span", "pct", pct(r.now)), delta);
    box.append(row);
  }
}

/* ---- predictions ---- */

const OPEN_SHOWN = 4;
let showAllOpen = false;

function renderRecord(data) {
  const t = data.tally;
  $("n-hit").textContent = t.hit;
  $("n-miss").textContent = t.miss;
  $("n-open").textContent = t.open;
  const first = data.predictions.map((p) => p.day).sort()[0];
  $("record-since").textContent = first ? `since ${fmtDay(first)}` : "";

  const bar = $("record-bar");
  bar.replaceChildren();
  for (const k of ["hit", "miss", "unclear"]) {
    if (!t[k]) continue;
    const seg = el("div", k);
    seg.style.flex = t[k];
    bar.append(seg);
  }

  const judged = data.predictions.filter((p) => p.outcome === "hit" || p.outcome === "miss");
  let line = "Nothing has been judged yet. Each prediction is checked on its due date.";
  if (judged.length) {
    const avg = judged.reduce((s, p) => s + p.confidence, 0) / judged.length;
    const rate = judged.filter((p) => p.outcome === "hit").length / judged.length;
    line = `Average confidence on the ${judged.length} judged was ${pct(avg)}; ${pct(rate)} came true.`;
    if (t.unclear) line += ` ${t.unclear} could not be settled.`;
  }
  $("calibration").textContent = line;
}

function renderJudged(data) {
  const box = $("judged");
  box.replaceChildren();
  const judged = data.predictions
    .filter((p) => p.outcome)
    .sort((a, b) => (b.scored_on || "").localeCompare(a.scored_on || "") || b.id - a.id);
  if (!judged.length) box.append(el("p", "dim", "Nothing judged yet."));
  for (const p of judged) {
    const card = el("article", "card verdict");
    const head = el("div", "head");
    const chip = el("span", "chip " + p.outcome);
    if (p.outcome === "hit") chip.append(icon(ICON_HIT));
    if (p.outcome === "miss") chip.append(icon(ICON_MISS));
    chip.append(document.createTextNode(p.outcome));
    head.append(chip, el("span", "mono dim small", `said ${pct(p.confidence)} on ${fmtDay(p.day)}`));
    card.append(head, el("div", "claim", p.claim), el("div", "because", p.verdict));
    box.append(card);
  }
}

function renderOpen(data) {
  const box = $("open");
  box.replaceChildren();
  const open = data.predictions
    .filter((p) => !p.outcome)
    .sort((a, b) => a.check_by.localeCompare(b.check_by) || b.confidence - a.confidence);
  if (!open.length) box.append(el("p", "dim", "No open predictions."));
  const shown = showAllOpen ? open : open.slice(0, OPEN_SHOWN);
  for (const p of shown) {
    const card = el("article", "forecast");
    const odds = el("div", "odds");
    odds.append(el("b", null, pct(p.confidence)), el("span", null, "likely"));
    const text = el("div", "text");
    text.append(el("div", "due", relDue(p.check_by)), el("div", "claim", p.claim));
    if (p.implication) {
      const ifso = el("div", "because");
      ifso.append(el("b", null, "If so: "), document.createTextNode(p.implication));
      text.append(ifso);
    }
    if (p.reasoning) {
      const why = el("details");
      why.append(el("summary", null, "Why"), el("p", null, p.reasoning));
      text.append(why);
    }
    card.append(odds, text);
    box.append(card);
  }
  const btn = $("all-open");
  btn.hidden = open.length <= OPEN_SHOWN;
  btn.textContent = showAllOpen ? "Show fewer" : `All ${open.length} open`;
}

/* ---- loading ---- */

let days = [];
let current = 0; // index into days; 0 is the latest
let predictionsCache = null;

function renderDayNav() {
  $("day-label").textContent = days[current]
    ? fmtDay(days[current], { weekday: "short", day: "numeric", month: "short", year: "numeric" })
    : "";
  $("prev").disabled = current >= days.length - 1;
  $("next").disabled = current <= 0;
}

async function load() {
  const day = days[current];
  const q = day ? `?day=${encodeURIComponent(day)}` : "";
  try {
    const [wall, reading, predictions, trends] = await Promise.all([
      getJSON("/api/wall" + q),
      getJSON("/api/reading" + q),
      getJSON("/api/predictions"),
      getJSON("/api/trends"),
    ]);
    predictionsCache = predictions;
    renderDayNav();
    renderWall(wall);
    renderReading(reading, wall.screens.length);
    renderShares(trends, wall.day);
    renderRecord(predictions);
    renderJudged(predictions);
    renderOpen(predictions);
  } catch (err) {
    $("status").textContent = "could not load data: " + err.message;
  }
}

async function init() {
  days = await getJSON("/api/days").catch(() => []);
  $("prev").addEventListener("click", () => { current++; load(); });
  $("next").addEventListener("click", () => { current--; load(); });
  $("all-open").addEventListener("click", () => {
    showAllOpen = !showAllOpen;
    if (predictionsCache) renderOpen(predictionsCache);
  });
  await load();
  // Pick up new data without a manual reload while viewing the latest day.
  setInterval(async () => {
    if (current !== 0) return;
    days = await getJSON("/api/days").catch(() => days);
    load();
  }, 5 * 60 * 1000);
}

init();
