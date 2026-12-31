// AgentAiNewsReddit - frontend
const $ = (id) => document.getElementById(id);
let cfg = null;
let nextRunAt = null;
let persistent = true;   // il server ha un archivio che resta (database o disco locale)
let running = false;     // un'analisi avviata da questa pagina è in corso
let notice = null;       // errore di un'azione dell'utente, mostrato finché non riprova

// Copia delle impostazioni nel browser: serve solo quando il server non ha un database.
let userConfig = null;
try { userConfig = JSON.parse(localStorage.getItem("userConfig") || "null"); } catch (e) {}

const STATUS_LABEL = {
  idle: "In attesa",
  needs_config: "Configura API key",
  running: "Analisi in corso…",
  ok: "Operativo",
  error: "Errore",
};

const ARROW = { up: "▲", down: "▼", neutral: "▬" };
const DIRLABEL = { up: "RIALZO", down: "RIBASSO", neutral: "NEUTRO" };
const BIAS_LABEL = { up: "RISK-ON", down: "RISK-OFF", neutral: "MISTO" };

let intervalMin = 180;
const openBreakdowns = new Set();

// Senza database ogni richiesta può colpire un'istanza diversa di Vercel, con dati vuoti
// o più vecchi: in quel caso resta visibile l'analisi più recente già vista.
let lastGood = null;
const runTime = (s) => (s && s.last_run ? Date.parse(s.last_run) : 0);
function hasData(s) {
  return !!(s && (s.last_run || (s.consensus && s.consensus.length) || (s.news && s.news.length)));
}

async function fetchState() {
  try {
    const r = await fetch("/api/state");
    const s = await r.json();
    if (!r.ok) throw new Error(s.error || "Errore del server");
    let view = s;
    if (!s.persistent && s.status !== "running" && runTime(s) < runTime(lastGood)) {
      view = Object.assign({}, lastGood, { config: s.config, persistent: false,
        calls_today: s.calls_today, calls_limit: s.calls_limit });
    }
    render(view);
  } catch (e) {
    $("statusDot").className = "dot error";
    $("statusPill").className = "status-pill error";
    $("statusText").textContent = "Server non raggiungibile";
  }
}

// Poco traffico quando non succede nulla, aggiornamenti rapidi durante un'analisi.
let pollTimer = null;
async function poll() {
  clearTimeout(pollTimer);
  if (!document.hidden) await fetchState();
  pollTimer = setTimeout(poll, running || lastStatus === "running" ? 4000 : 30000);
}
let lastStatus = "";

function showBanner(kind, text) {
  const b = $("banner");
  b.className = text ? "banner" + (kind === "error" ? " error" : "") : "banner hidden";
  b.textContent = text || "";
}

function render(s) {
  if (hasData(s)) {
    lastGood = s;
    try { localStorage.setItem("lastState", JSON.stringify(s)); } catch (e) {}
  }
  cfg = s.config;
  persistent = s.persistent !== false;
  lastStatus = s.status;
  intervalMin = (cfg && cfg.interval_minutes) || 180;
  $("statusDot").className = "dot " + s.status;
  $("statusPill").className = "status-pill " + s.status;
  $("statusText").textContent = STATUS_LABEL[s.status] || s.status;
  $("lastRun").textContent = "Ultima: " + fmtTime(s.last_run);
  $("callsToday").textContent = s.calls_limit ? `Chiamate AI oggi: ${s.calls_today}/${s.calls_limit}` : "";
  nextRunAt = s.next_run ? new Date(s.next_run) : null;

  if (notice) showBanner("error", notice);
  else if (s.status === "needs_config") {
    showBanner("warn", "🔑 Manca la chiave: imposta la variabile d'ambiente OPENROUTER_API_KEY (su Vercel: Settings → Environment Variables).");
  } else if (s.status === "error") showBanner("error", "Errore: " + (s.last_error || "analisi non riuscita"));
  else if (s.last_error) showBanner("warn", "⚠️ " + s.last_error);
  else if (!persistent) showBanner("warn", "💾 Nessun database collegato: storico, avvisi e pagella si perdono. Collega Upstash Redis al progetto su Vercel.");
  else showBanner();

  renderHero(s.consensus || [], s.market_bias, s.last_run, s.status);
  renderConsensus(s.consensus || [], s.charts || {});
  renderScorecard(s.scorecard);
  renderAlerts(s.alerts || []);
  renderMacro(s.macro_summary, s.relevant_news || []);
  renderAgents(s.agent_reports || []);
  renderNews(s.news || []);
  $("logs").textContent = (s.logs || []).join("\n");
  $("logs").scrollTop = $("logs").scrollHeight;
}

function renderHero(items, marketBias, lastRun, status) {
  const up = items.filter(c => c.direction === "up").length;
  const down = items.filter(c => c.direction === "down").length;
  const neutral = items.filter(c => c.direction === "neutral").length;
  const total = items.length || 0;
  $("heroUp").textContent = up;
  $("heroDown").textContent = down;
  $("heroNeutral").textContent = neutral;

  const bias = marketBias ? marketBias.direction : "neutral";

  const heroBias = $("heroBias");
  const heroLabel = $("heroBiasLabel");
  if (total === 0) {
    heroBias.className = "hero-bias";
    heroLabel.textContent = status === "needs_config" ? "Configura API key" : "In attesa";
    $("heroMeta").textContent = "Nessuna analisi ancora";
  } else {
    heroBias.className = "hero-bias " + bias;
    heroLabel.textContent = marketBias ? BIAS_LABEL[bias] : "N/D";
    $("heroMeta").textContent = (marketBias
      ? `Calcolato su ${marketBias.based_on} indici e azioni, su ${total} asset`
      : "Nessun indice o azione fra gli asset") + ` · aggiornato ${fmtTime(lastRun)}`;
  }

  const pct = (n) => total ? (n / total * 100) : 0;
  $("segUp").style.width = pct(up) + "%";
  $("segNeutral").style.width = pct(neutral) + "%";
  $("segDown").style.width = pct(down) + "%";
}

const fmtNum = (v) => Number(v).toLocaleString("it-IT", { maximumFractionDigits: Math.abs(v) < 10 ? 4 : 2 });
const fmtPct = (v) => (v > 0 ? "+" : "") + Number(v).toLocaleString("it-IT", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + "%";
const fmtDay = (d) => d.split("-").reverse().slice(0, 2).join("/");

// Grafico delle chiusure: una sola serie, con lettura del valore al passaggio del mouse.
const CW = 220, CH = 56, CP = 6;
function chartXY(bars) {
  const v = bars.map(b => b[1]);
  const lo = Math.min(...v), span = (Math.max(...v) - lo) || 1;
  return bars.map((b, i) => [CP + i * (CW - 2 * CP) / Math.max(1, bars.length - 1),
                             CH - CP - (b[1] - lo) / span * (CH - 2 * CP)]);
}
function chartHtml(ch, i) {
  if (!ch || !ch.bars || ch.bars.length < 2) return '<div class="chart-none">Prezzo non disponibile</div>';
  const bars = ch.bars, xy = chartXY(bars), end = xy[xy.length - 1];
  const chg = (ch.price / bars[0][1] - 1) * 100;
  return `<div class="price-row"><b>${fmtNum(ch.price)} <small>${esc(ch.currency)}</small></b>
      <span>${fmtPct(chg)} dal ${fmtDay(bars[0][0])}</span></div>
    <div class="chart" data-chart="${i}" tabindex="0" role="img" aria-label="Chiusure dal ${fmtDay(bars[0][0])} al ${fmtDay(bars[bars.length - 1][0])}, variazione ${fmtPct(chg)}">
      <svg viewBox="0 0 ${CW} ${CH}" preserveAspectRatio="none">
        <polyline points="${xy.map(p => p.map(n => n.toFixed(1)).join(",")).join(" ")}"/>
        <line class="cross" y1="0" y2="${CH}" x1="${end[0]}" x2="${end[0]}"/>
      </svg><div class="chart-tip"></div></div>`;
}
function bindChart(el, ch) {
  const line = el.querySelector(".cross"), tip = el.querySelector(".chart-tip");
  const xy = chartXY(ch.bars);
  let at = ch.bars.length - 1;
  const show = (i) => {
    at = Math.max(0, Math.min(ch.bars.length - 1, i));
    line.setAttribute("x1", xy[at][0]); line.setAttribute("x2", xy[at][0]);
    tip.textContent = `${fmtNum(ch.bars[at][1])} · ${fmtDay(ch.bars[at][0])}`;
    el.classList.add("on");
  };
  el.addEventListener("pointermove", (e) => {
    const r = el.getBoundingClientRect();
    show(Math.round(((e.clientX - r.left) / r.width * CW - CP) / (CW - 2 * CP) * (ch.bars.length - 1)));
  });
  el.addEventListener("focus", () => show(at));
  el.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") show(at - 1);
    else if (e.key === "ArrowRight") show(at + 1);
    else return;
    e.preventDefault();
  });
  ["pointerleave", "blur"].forEach(n => el.addEventListener(n, () => el.classList.remove("on")));
}

let consensusShown = "";
function renderConsensus(items, charts) {
  const grid = $("consensusGrid");
  $("consensusEmpty").classList.toggle("hidden", items.length > 0);
  $("assetCount").textContent = items.length ? items.length + " asset" : "";
  // Ridisegnare a ogni aggiornamento chiuderebbe il grafico che si sta leggendo.
  const sig = JSON.stringify([items, charts]);
  if (sig === consensusShown) return;
  consensusShown = sig;
  grid.innerHTML = items.map((c, i) => {
    const d = c.direction, key = c.asset, isOpen = openBreakdowns.has(key);
    const voted = (c.breakdown || []).length > 0;
    const bd = (c.breakdown || []).map(b =>
      `<div class="bd"><b>${esc(b.agent)}</b> · <span class="dirlabel ${b.direction}">${DIRLABEL[b.direction]}</span> (${b.confidence}%)<br><span class="muted">${esc(b.rationale)}</span></div>`
    ).join("");
    const ch = charts[c.asset];
    const closes = ch && ch.bars ? `<table class="closes"><caption>Ultime chiusure</caption>${ch.bars.slice(-5).reverse()
      .map(b => `<tr><td>${fmtDay(b[0])}</td><td>${fmtNum(b[1])}</td></tr>`).join("")}</table>` : "";
    return `<div class="card ${d}${isOpen ? " open" : ""}" id="card${i}">
      <div class="card-top">
        <span class="asset">${esc(c.asset)}</span>
        <span class="arrow ${d}">${voted ? ARROW[d] : ""}</span>
      </div>
      <span class="dirlabel ${d}">${voted ? DIRLABEL[d] : "NESSUN VOTO"}</span>
      <div class="confbar ${d}"><span style="width:${c.confidence}%"></span></div>
      <div class="conftxt">Forza consenso: ${c.confidence}%</div>
      ${chartHtml(ch, i)}
      <div class="votes">
        <span class="vu">▲ ${c.votes_up||0}</span>
        <span class="vd">▼ ${c.votes_down||0}</span>
        <span class="vn">▬ ${c.votes_neutral||0}</span>
      </div>
      ${bd ? `<button type="button" class="toggle-bd" data-i="${i}" data-key="${esc(key)}">${isOpen ? "▾ nascondi dettaglio" : "▸ dettaglio"}</button><div class="breakdown">${bd}${closes}</div>` : ""}
    </div>`;
  }).join("");
  grid.querySelectorAll("[data-chart]").forEach(el => bindChart(el, charts[items[+el.dataset.chart].asset]));

  grid.querySelectorAll(".toggle-bd").forEach(el => {
    el.addEventListener("click", () => {
      const card = $("card" + el.dataset.i);
      const isOpen = card.classList.toggle("open");
      if (isOpen) openBreakdowns.add(el.dataset.key);
      else openBreakdowns.delete(el.dataset.key);
      el.textContent = isOpen ? "▾ nascondi dettaglio" : "▸ dettaglio";
    });
  });
}

function scoreRow(name, t, min) {
  if (!t.n) return `<tr><td>${esc(name)}</td><td>0</td><td colspan="3" class="muted">solo voti neutri (${t.neutral})</td></tr>`;
  const few = t.n < min ? ' <span class="few" title="Troppo poche previsioni per trarre conclusioni">pochi dati</span>' : "";
  return `<tr><td>${esc(name)}</td><td>${t.n}${few}</td><td><b>${fmtNum(t.hit)}%</b></td>
    <td>${fmtNum(t.always_up)}%</td><td>${fmtPct(t.avg_ret)}</td></tr>`;
}
function renderScorecard(sc) {
  const has = sc && Object.values(sc.horizons).some(h => h.total.n || h.total.neutral);
  $("scoreEmpty").classList.toggle("hidden", !!has);
  $("scoreDays").textContent = sc && sc.days ? `${sc.days} ${sc.days === 1 ? "giorno registrato" : "giorni registrati"}` : "";
  $("scoreTables").innerHTML = !has ? "" : Object.entries(sc.horizons).map(([h, d]) => {
    if (!d.total.n && !d.total.neutral) return "";
    const rows = (o) => Object.entries(o).map(([k, t]) => scoreRow(k, t, sc.min_sample)).join("");
    return `<div class="score"><h3>Dopo ${h} ${h === "1" ? "seduta" : "sedute"}</h3><div class="table-wrap"><table>
      <thead><tr><th></th><th>Previsioni</th><th>Azzeccate</th><th>Se dicesse sempre rialzo</th><th>Rendimento medio</th></tr></thead>
      <tbody class="tot">${scoreRow("Consenso", d.total, sc.min_sample)}</tbody>
      <tbody><tr class="grp"><td colspan="5">Per agente</td></tr>${rows(d.agents)}</tbody>
      <tbody><tr class="grp"><td colspan="5">Per asset</td></tr>${rows(d.assets)}</tbody></table></div></div>`;
  }).join("");
}

function renderAlerts(alerts) {
  $("alertsList").innerHTML = alerts.map(a =>
    `<li><b>${esc(a.asset)}</b> <span class="dirlabel ${a.from}">${DIRLABEL[a.from]}</span> → <span class="dirlabel ${a.to}">${DIRLABEL[a.to]}</span>
     <span class="rel-why">${fmtTime(a.ts)} · forza ${a.confidence}%</span></li>`
  ).join("") || '<li class="muted">Nessun cambio di consenso finora.</li>';
}

function renderMacro(summary, relevant) {
  $("macroSummary").textContent = summary || "—";
  $("relevantNews").innerHTML = (relevant || []).map(r =>
    `<li><span class="tag ${r.impact||'medium'}">${r.impact||'?'}</span>${esc(r.title)}
     ${r.why ? `<span class="rel-why">${esc(r.why)}</span>` : ""}</li>`
  ).join("");
}

function renderAgents(reports) {
  $("agentReports").innerHTML = reports.map(rep => {
    const sent = rep.overall_sentiment || "mixed";
    return `<div class="agent">
      <div class="agent-head">
        <div><div class="nm">${esc(rep.name)}</div><div class="md">${esc(rep.model)}</div></div>
        <span class="sentiment ${sent}">${esc(sent)}</span>
      </div>
      <div class="cm">${esc(rep.comment || "")}</div>
    </div>`;
  }).join("") || '<p class="muted">Nessun parere ancora.</p>';
}

function renderNews(news) {
  const srcCount = new Set(news.map(n => n.source)).size;
  $("newsCount").textContent = news.length ? `${news.length} titoli · ${srcCount} fonti` : "";
  $("newsList").innerHTML = news.map(n =>
    `<li><span class="src-badge">${esc(n.source || "")}</span>` +
    (/^https?:\/\//i.test(n.url || "")
      ? `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)}</a>`
      : `<span>${esc(n.title)}</span>`) +
    (n.published ? `<time>${fmtTime(n.published)}</time>` : "") + `</li>`
  ).join("");
}

function tickCountdown() {
  const el = $("nextRun");
  const bar = $("headProgress");
  if (!nextRunAt) { el.textContent = "Prossima: —"; bar.style.width = "0%"; return; }
  const diff = Math.max(0, Math.floor((nextRunAt - new Date()) / 1000));
  const h = Math.floor(diff / 3600);
  const m = String(Math.floor(diff % 3600 / 60)).padStart(2, "0");
  const s = String(diff % 60).padStart(2, "0");
  el.textContent = `Prossima: tra ${h ? h + ":" : ""}${m}:${s}`;
  const totalSec = intervalMin * 60;
  const elapsed = Math.max(0, Math.min(1, 1 - diff / totalSec));
  bar.style.width = (elapsed * 100).toFixed(1) + "%";
}

function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("it-IT", { dateStyle: "short", timeStyle: "medium" });
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---- Settings modal ----
let editSources = [];

function renderSources() {
  const box = $("sourcesList");
  box.innerHTML = editSources.map((s, i) =>
    `<div class="src-row ${s.enabled ? "on" : ""}">
      <input type="checkbox" data-i="${i}" ${s.enabled ? "checked" : ""}>
      <div class="si">
        <div class="sname">${esc(s.name || "(senza nome)")}</div>
        <div class="surl">${esc(s.url || "")}</div>
      </div>
      <button type="button" class="srm" data-rm="${i}" title="Rimuovi">✕</button>
    </div>`
  ).join("") || '<small style="color:var(--faint)">Nessuna fonte. Aggiungine una qui sotto.</small>';

  box.querySelectorAll('input[type=checkbox]').forEach(cb => {
    cb.addEventListener("change", () => {
      editSources[+cb.dataset.i].enabled = cb.checked;
      renderSources();
    });
  });
  box.querySelectorAll('.srm').forEach(b => {
    b.addEventListener("click", () => { editSources.splice(+b.dataset.rm, 1); renderSources(); });
  });
}

// Con un database valgono le impostazioni del server; senza, quelle salvate nel browser.
function effectiveCfg() {
  return Object.assign({}, cfg || {}, persistent ? {} : userConfig || {});
}

// ---- Accesso ----
// La password resta in questo browser, così non va riscritta ogni volta.
let password = "";
try { password = localStorage.getItem("adminPassword") || ""; } catch (e) {}
let passwordDone = null;
function askPassword(message) {
  $("pwError").textContent = message || "";
  $("pwError").classList.toggle("hidden", !message);
  $("pwInput").value = "";
  $("pwModal").classList.remove("hidden");
  $("pwInput").focus();
  return new Promise(res => { passwordDone = res; });
}
function closePassword(value) {
  $("pwModal").classList.add("hidden");
  if (passwordDone) passwordDone(value);
  passwordDone = null;
}

// POST protetto: se il server rifiuta la password la chiede e riprova.
// Restituisce i dati, null se l'utente annulla, oppure lancia un errore leggibile.
async function post(path, payload) {
  for (;;) {
    let r;
    try {
      r = await fetch(path, { method: "POST", body: JSON.stringify(payload),
        headers: { "Content-Type": "application/json", "X-Admin-Password": encodeURIComponent(password) } });
    } catch (e) { throw new Error("Connessione interrotta. Riprova."); }
    if (r.status === 401) {
      const value = await askPassword(password ? "Password sbagliata, riprova." : "");
      if (value === null) return null;
      password = value;
      try { localStorage.setItem("adminPassword", value); } catch (e) {}
      continue;
    }
    const data = await r.json().catch(() => null);
    if (r.ok && data) return data;
    if (r.status === 504) throw new Error("L'analisi ha superato il tempo massimo di Vercel. Riprova, oppure riduci agenti e asset.");
    throw new Error((data && data.error) || `Il server ha risposto con un errore (${r.status}).`);
  }
}

function openSettings() {
  const e = effectiveCfg();
  $("interval").value = e.interval_minutes || 180;
  $("newsLimit").value = e.news_limit || 12;
  $("autoRun").checked = !!e.auto_run;
  $("assets").value = (e.assets || []).join("\n");
  $("agents").value = JSON.stringify(e.agents || [], null, 2);
  editSources = JSON.parse(JSON.stringify(e.sources || []));
  renderSources();
  $("settingsError").classList.add("hidden");
  $("settingsModal").classList.remove("hidden");
}

function addSource() {
  const name = $("newSrcName").value.trim();
  const url = $("newSrcUrl").value.trim();
  if (!url) { $("newSrcUrl").focus(); return; }
  editSources.push({ name: name || url.replace(/^https?:\/\//, "").split("/")[0], url, enabled: true });
  $("newSrcName").value = ""; $("newSrcUrl").value = "";
  renderSources();
}
function closeSettings() { $("settingsModal").classList.add("hidden"); }

async function saveSettings() {
  const err = $("settingsError");
  let agents;
  try {
    agents = JSON.parse($("agents").value);
    if (!Array.isArray(agents)) throw new Error("Gli agenti devono essere una lista JSON []");
  } catch (e) {
    err.textContent = "JSON agenti non valido: " + e.message;
    err.classList.remove("hidden");
    return;
  }
  const payload = {
    interval_minutes: parseInt($("interval").value) || 180,
    news_limit: parseInt($("newsLimit").value) || 12,
    auto_run: $("autoRun").checked,
    assets: $("assets").value.split("\n").map(s => s.trim()).filter(Boolean),
    agents: agents,
    sources: editSources,
  };
  try {
    const data = await post("/api/config", payload);
    if (!data) return;
  } catch (e) {
    err.textContent = e.message;
    err.classList.remove("hidden");
    return;
  }
  userConfig = payload;
  try { localStorage.setItem("userConfig", JSON.stringify(payload)); } catch (e) {}
  closeSettings();
  fetchState();
}

function addItalianStocks() {
  const have = $("assets").value.split("\n").map(s => s.trim()).filter(Boolean);
  const known = new Set(have.map(s => s.split("|")[0].trim().toLowerCase()));
  const more = ["Intesa Sanpaolo", "UniCredit", "Enel", "Eni", "Ferrari", "Generali", "Stellantis",
    "Leonardo", "STMicroelectronics", "Poste Italiane"].filter(a => !known.has(a.toLowerCase()));
  $("assets").value = have.concat(more).join("\n");
}

async function runNow() {
  const btn = $("runNowBtn");
  btn.disabled = true; btn.textContent = "⏳ Analisi…";
  notice = null; running = true;
  setTimeout(poll, 1500);   // mostra subito l'avanzamento nel log
  try {
    const data = await post("/api/run-now", persistent ? {} : userConfig || {});
    if (data && data.state) render(data.state);
  } catch (e) {
    notice = e.message;
  } finally {
    running = false;
    btn.disabled = false; btn.textContent = "▶ Analizza ora";
    poll();
  }
}

$("settingsBtn").addEventListener("click", openSettings);
$("closeSettings").addEventListener("click", closeSettings);
$("cancelSettings").addEventListener("click", closeSettings);
$("saveSettings").addEventListener("click", saveSettings);
$("addSrcBtn").addEventListener("click", addSource);
$("newSrcUrl").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addSource(); } });
$("runNowBtn").addEventListener("click", runNow);
$("itStocksBtn").addEventListener("click", addItalianStocks);
$("pwForm").addEventListener("submit", (e) => { e.preventDefault(); if ($("pwInput").value) closePassword($("pwInput").value); });
$("pwCancel").addEventListener("click", () => closePassword(null));
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
$("settingsModal").addEventListener("click", (e) => { if (e.target.id === "settingsModal") closeSettings(); });

// All'avvio mostra subito l'ultima analisi vista, poi aggiorna dal server.
try {
  const cached = JSON.parse(localStorage.getItem("lastState") || "null");
  if (hasData(cached)) render(cached);
} catch (e) {}

poll();
setInterval(tickCountdown, 1000);
