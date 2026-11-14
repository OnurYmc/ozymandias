const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};
const getJSON = (url) => fetch(url).then((r) => r.json());

let tickers = [];
let tickTimer = null;

function fillList(id, items, emptyText) {
  const list = $(id);
  list.replaceChildren();
  if (!items || !items.length) {
    list.append(el("li", "why", emptyText));
    return;
  }
  for (const item of items) list.append(el("li", null, item));
}

function renderWall(data) {
  const wall = $("wall");
  wall.replaceChildren();
  tickers = [];
  if (!data.screens.length) {
    wall.append(el("p", "empty", "No stories yet. Run: python -m ozymandias run-all"));
    return;
  }
  data.screens.forEach((s, i) => {
    const screen = el("button", "screen" + (i < 2 ? " big" : i < 6 ? " wide" : ""));
    const image = s.articles.find((a) => a.image)?.image;
    if (image) screen.style.backgroundImage = `url("${encodeURI(image)}")`;

    const tag = el("div", "tag");
    tag.append(el("span", null, `${s.category || "story"} · ${s.region || ""}`));
    tag.append(
      s.first_seen === data.day
        ? el("span", "new", "new")
        : el("span", null, (s.moods || []).join(" "))
    );
    const ticker = el("div", "ticker", s.headline || s.articles[0]?.title || "");
    const src = el("div", "src", `${s.n_articles} articles · ${s.n_sources} outlets`);
    screen.append(el("div", "shade"), tag, ticker, src);
    screen.addEventListener("click", () => showDetail(s));
    wall.append(screen);

    // Each screen cycles through its own headline and the outlets' headlines.
    const lines = [
      { text: s.headline, src: `${s.n_articles} articles · ${s.n_sources} outlets` },
      ...s.articles.map((a) => ({ text: a.title, src: a.source })),
    ].filter((l) => l.text);
    if (lines.length > 1) tickers.push({ ticker, src, lines, at: 0 });
  });
}

function tick() {
  if (!tickers.length) return;
  const t = tickers[Math.floor(Math.random() * tickers.length)];
  t.at = (t.at + 1) % t.lines.length;
  t.ticker.classList.add("off");
  setTimeout(() => {
    t.ticker.textContent = t.lines[t.at].text;
    t.src.textContent = t.lines[t.at].src;
    t.ticker.classList.remove("off");
  }, 350);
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

function renderReading(data) {
  const r = data.reading;
  $("mood").textContent = r ? r.mood : "No reading for this day yet";
  $("overview").textContent = r ? r.overview : "";
  const themes = $("themes");
  themes.replaceChildren();
  for (const t of r?.themes || []) {
    const li = el("li");
    li.append(el("b", null, t.name), document.createTextNode(" — " + t.detail));
    themes.append(li);
  }
  fillList("rising", r?.rising, "—");
  fillList("fading", r?.fading, "—");
  $("status").textContent = r
    ? `reading for ${data.day} · ${data.model}`
    : `no reading for ${data.day || "any day"}`;
}

const SVG = "http://www.w3.org/2000/svg";
const pct = (x) => Math.round(x * 100) + "%";

function sparkline(shares, max) {
  const w = 64, h = 18, pad = 3;
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  svg.setAttribute("aria-hidden", "true");
  const x = (i) => (shares.length === 1 ? w - pad : pad + (i * (w - 2 * pad)) / (shares.length - 1));
  const y = (v) => h - pad - (v / max) * (h - 2 * pad);
  if (shares.length > 1) {
    const line = document.createElementNS(SVG, "polyline");
    line.setAttribute("points", shares.map((v, i) => `${x(i)},${y(v)}`).join(" "));
    svg.append(line);
  }
  const dot = document.createElementNS(SVG, "circle");
  dot.setAttribute("cx", x(shares.length - 1));
  dot.setAttribute("cy", y(shares[shares.length - 1]));
  dot.setAttribute("r", 2.5);
  svg.append(dot);
  return svg;
}

function renderTrendList(id, series, days) {
  const box = $(id);
  box.replaceChildren();
  const shown = series.filter((s) => s.shares.some((v) => v > 0)).slice(0, 8);
  if (!shown.length) {
    box.append(el("p", "note", "No labelled stories yet."));
    return;
  }
  const max = Math.max(...shown.flatMap((s) => s.shares), 0.01);
  for (const s of shown) {
    const today = s.shares[s.shares.length - 1];
    const prev = s.shares.length > 1 ? s.shares[s.shares.length - 2] : null;
    const change = prev == null ? null : Math.round((today - prev) * 100);
    const row = el("div", "trend-row");
    row.title = days.map((d, i) => `${d}: ${pct(s.shares[i])}`).join("\n");
    const track = el("div", "track");
    const fill = el("div", "fill");
    fill.style.width = (today / max) * 100 + "%";
    track.append(fill);
    row.append(
      el("span", "name", s.name),
      track,
      sparkline(s.shares, max),
      el("span", "num", pct(today)),
      el("span", "delta", change == null ? "" : (change > 0 ? "+" : change < 0 ? "−" : "±") + Math.abs(change))
    );
    box.append(row);
  }
}

function renderTrends(data) {
  $("trend-span").textContent =
    data.days.length > 1 ? `${data.days[0]} → ${data.days[data.days.length - 1]}` : data.days[0] || "";
  renderTrendList("trend-categories", data.categories, data.days);
  renderTrendList("trend-moods", data.moods, data.days);
}

function renderPredictions(data) {
  const t = data.tally;
  $("tally").textContent = `${t.hit} hit · ${t.miss} miss · ${t.unclear} unclear · ${t.open} open`;
  const list = $("predictions");
  list.replaceChildren();
  if (!data.predictions.length) {
    list.append(el("li", "why", "No predictions yet."));
    return;
  }
  for (const p of data.predictions) {
    const li = el("li", p.outcome || "open");
    li.append(el("div", null, p.claim));
    li.append(el("div", "why", p.outcome ? p.verdict : p.reasoning));
    if (p.implication) {
      const implies = el("div", "implies");
      implies.append(el("b", null, "If so: "), document.createTextNode(p.implication));
      li.append(implies);
    }
    const meta = el("div", "meta");
    if (p.outcome) meta.append(el("span", "badge", p.outcome), document.createTextNode(" · "));
    meta.append(
      document.createTextNode(
        `made ${p.day} · ${Math.round(p.confidence * 100)}% · ` +
          (p.outcome ? `judged ${p.scored_on}` : `check by ${p.check_by}`)
      )
    );
    li.append(meta);
    list.append(li);
  }
}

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
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    tickTimer = setInterval(tick, 1200);
  }
  // Pick up new data without a manual reload while viewing the latest day.
  setInterval(() => {
    if (select.selectedIndex <= 0) load(select.value || undefined);
  }, 5 * 60 * 1000);
}

init();
