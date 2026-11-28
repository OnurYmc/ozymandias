const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};
const getJSON = (url) => fetch(url).then((r) => r.json());
const pct = (x) => Math.round(x * 100) + "%";
const short = (d) => (d || "").slice(5); // 2026-11-28 -> 11-28

const OPEN_SHOWN = 6;

function fillList(id, items) {
  const list = $(id);
  list.replaceChildren();
  if (!items || !items.length) list.append(el("li", "muted", "—"));
  for (const item of items || []) list.append(el("li", null, item));
}

/* ---- the wall ---- */

function renderWall(data) {
  const wall = $("wall");
  wall.replaceChildren();
  if (!data.screens.length) {
    wall.append(el("p", "empty", "No stories yet. Run: python -m ozymandias run-all"));
    return;
  }
  data.screens.forEach((s, i) => {
    const screen = el("button", "screen" + (i < 2 ? " big" : ""));
    const image = s.articles.find((a) => a.image)?.image;
    if (image) screen.style.backgroundImage = `url("${encodeURI(image)}")`;

    const tag = el("div", "tag", s.category || "story");
    if (s.first_seen === data.day) tag.append(el("span", "new", "new"));
    screen.append(
      tag,
      el("div", "headline", s.headline || s.articles[0]?.title || ""),
      el("div", "count", `${s.n_sources} outlets`)
    );
    screen.addEventListener("click", () => showDetail(s));
    wall.append(screen);
  });
}

function showDetail(s) {
  const body = $("detail-body");
  body.replaceChildren();
  body.append(el("h3", null, s.headline || "Unlabelled story"));
  body.append(
    el(
      "div",
      "meta",
      [s.category, s.region, (s.moods || []).join(", "), `first seen ${s.first_seen}`]
        .filter(Boolean)
        .join(" · ")
    )
  );
  if (s.summary) body.append(el("p", null, s.summary));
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
  body.append(list);
  $("detail").showModal();
}

/* ---- the reading ---- */

function renderReading(data) {
  const r = data.reading;
  $("mood").textContent = r ? r.mood : "No reading for this day yet";
  $("overview").textContent = r ? r.overview : "";
  const themes = $("themes");
  themes.replaceChildren();
  for (const t of r?.themes || []) {
    const li = el("li");
    li.append(el("b", null, t.name), el("span", null, " — " + t.detail));
    themes.append(li);
  }
  fillList("rising", r?.rising);
  fillList("fading", r?.fading);
  $("status").textContent = r ? `read by ${data.model}` : "";
}

/* ---- predictions ---- */

function why(p) {
  const d = el("details");
  d.append(el("summary", null, "why"));
  d.append(el("p", null, p.reasoning));
  if (p.implication) {
    const imp = el("p");
    imp.append(el("b", null, "If so: "), document.createTextNode(p.implication));
    d.append(imp);
  }
  return d;
}

function renderPredictions(data) {
  const t = data.tally;
  const score = $("score");
  score.replaceChildren();
  for (const [key, label] of [["hit", "hit"], ["miss", "miss"], ["unclear", "unclear"], ["open", "open"]]) {
    const box = el("div", key);
    box.append(el("b", null, t[key]), el("span", null, label));
    score.append(box);
  }

  // Judged: newest verdict first.
  const judged = data.predictions
    .filter((p) => p.outcome)
    .sort((a, b) => (b.scored_on || "").localeCompare(a.scored_on || ""));
  const jl = $("judged");
  jl.replaceChildren();
  if (!judged.length) jl.append(el("li", "muted", "Nothing judged yet."));
  for (const p of judged) {
    const li = el("li", p.outcome);
    li.append(el("div", null, p.claim));
    const meta = el("div", "meta");
    meta.append(
      el("span", "badge", p.outcome),
      document.createTextNode(` · said ${pct(p.confidence)} on ${short(p.day)}`)
    );
    li.append(meta, el("div", "verdict", p.verdict));
    jl.append(li);
  }

  // Open: the ones due soonest first; the rest behind a button.
  const open = data.predictions
    .filter((p) => !p.outcome)
    .sort((a, b) => a.check_by.localeCompare(b.check_by));
  const ol = $("open");
  ol.replaceChildren();
  if (!open.length) ol.append(el("li", "muted", "None."));
  open.forEach((p, i) => {
    const li = el("li");
    if (i >= OPEN_SHOWN) li.hidden = true;
    li.append(el("div", null, p.claim));
    li.append(el("div", "meta", `${pct(p.confidence)} · due ${short(p.check_by)}`));
    li.append(why(p));
    ol.append(li);
  });
  if (open.length > OPEN_SHOWN) {
    const more = el("button", "more", `show all ${open.length}`);
    more.addEventListener("click", () => {
      ol.querySelectorAll("li[hidden]").forEach((li) => (li.hidden = false));
      more.remove();
    });
    ol.append(more);
  }
}

/* ---- coverage share ---- */

function renderTrendList(id, series) {
  const box = $(id);
  box.replaceChildren();
  const shown = series.filter((s) => s.shares[s.shares.length - 1] > 0).slice(0, 6);
  if (!shown.length) return;
  const max = Math.max(...shown.map((s) => s.shares[s.shares.length - 1]), 0.01);
  for (const s of shown) {
    const today = s.shares[s.shares.length - 1];
    const prev = s.shares.length > 1 ? s.shares[s.shares.length - 2] : null;
    const change = prev == null ? null : Math.round((today - prev) * 100);
    const row = el("div", "trend-row");
    row.title = "Change is percentage points since the previous day";
    const fill = el("div", "fill");
    fill.style.width = (today / max) * 100 + "%";
    const track = el("div");
    track.append(fill);
    row.append(
      el("span", "name", s.name),
      track,
      el("span", "num", pct(today)),
      el("span", "delta", change == null || change === 0 ? "" : (change > 0 ? "+" : "−") + Math.abs(change))
    );
    box.append(row);
  }
}

function renderTrends(data) {
  renderTrendList("trend-categories", data.categories);
  renderTrendList("trend-moods", data.moods);
}

/* ---- loading ---- */

async function load(day) {
  const q = day ? `?day=${encodeURIComponent(day)}` : "";
  try {
    const [wall, reading, predictions, trends] = await Promise.all([
      getJSON("/api/wall" + q),
      getJSON("/api/reading" + q),
      getJSON("/api/predictions"),
      getJSON("/api/trends"),
    ]);
    renderWall(wall);
    renderReading(reading);
    renderPredictions(predictions);
    renderTrends(trends);
  } catch (err) {
    $("status").textContent = "could not load data: " + err.message;
  }
}

async function init() {
  const select = $("day");
  const days = await getJSON("/api/days").catch(() => []);
  for (const d of days) select.append(new Option(d, d));
  select.addEventListener("change", () => load(select.value));
  await load(days[0]);
  // Pick up new data without a manual reload while viewing the latest day.
  setInterval(() => {
    if (select.selectedIndex <= 0) load(select.value || undefined);
  }, 5 * 60 * 1000);
}

init();
