/* MetroLink front end. No build step. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const PINK = "#C868A8", PURPLE = "#55528D";
const FACILITY = { lift: "Lift", escalator: "Escalator", parking: "Parking", auto_stand: "Auto stand", washroom: "Washroom" };
const EXAMPLES = [
  "I'm in Baner, need to reach Hinjewadi Phase 3 by 9:30",
  "मला 9:30 पर्यंत हिंजवडी Phase 3 ला पोहोचायचंय, मी बाणेरला आहे",
  "मुझे शिवाजीनगर से वाकड जाना है 6 बजे तक",
  "Pune University to Infosys by 10 am",
];

let CFG = null, MAP = null, lastPlan = null, lastQuery = "", voiceLang = "en-IN";

/* ---------------- state (Metro Points) ---------------- */
const STORE = "metrolink.v1";
function loadState() {
  try { return JSON.parse(localStorage.getItem(STORE)) || null; } catch { return null; }
}
let state = loadState() || { points: 100, history: [{ t: Date.now(), label: "Welcome bonus", delta: 100 }], active: null, coupons: [] };
function save() { localStorage.setItem(STORE, JSON.stringify(state)); renderPoints(); }
function addPoints(delta, label) {
  state.points += delta;
  state.history.unshift({ t: Date.now(), label, delta });
  save();
}

/* ---------------- boot ---------------- */
init();
async function init() {
  CFG = await fetch("/api/config").then((r) => r.json());
  $("#engine").textContent = CFG.gemini ? `AI: Gemini (${CFG.model}).` : "AI: offline mode (add GEMINI_API_KEY for Gemini).";
  if (!CFG.gemini) $("#scanBtn").title = "Needs a Gemini API key";

  EXAMPLES.forEach((t) => {
    const b = document.createElement("button");
    b.className = "chip"; b.textContent = t;
    b.onclick = () => { $("#askInput").value = t; ask(); };
    $("#examples").append(b);
  });

  bindUi();
  renderStations();
  renderPoints();
  MAP = await createMap(CFG);
  MAP.drawLine(CFG.stations);

  const q = new URLSearchParams(location.search).get("q");
  if (q) { $("#askInput").value = q; ask(); }
}

function bindUi() {
  $$(".tab").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));
  $("#pointsPill").onclick = () => showTab("points");
  $("#askBtn").onclick = ask;
  $("#askInput").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } });
  $$(".langs .chip").forEach((c) => (c.onclick = () => {
    $$(".langs .chip").forEach((x) => x.classList.remove("on"));
    c.classList.add("on"); voiceLang = c.dataset.lang;
  }));
  $("#micBtn").onclick = listen;
  $("#scanInput").onchange = scan;
  $("#tripBtn").onclick = tripButton;
  $("#shareBtn").onclick = share;
  $("#modalClose").onclick = closeModal;
  $("#modal").onclick = (e) => { if (e.target.id === "modal") closeModal(); };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
}

function showTab(name) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
}

function setStatus(msg, kind = "") {
  const el = $("#status");
  el.hidden = !msg; el.textContent = msg || ""; el.className = `status ${kind}`;
}

/* ---------------- ask ---------------- */
async function ask() {
  const text = $("#askInput").value.trim();
  if (!text) { setStatus("Type or say where you want to go.", "error"); return; }
  lastQuery = text;
  $("#askBtn").disabled = true;
  setStatus(CFG?.gemini ? "Gemini is planning your trip…" : "Planning your trip…");
  try {
    const r = await fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    const j = await r.json();
    if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : "Something went wrong.");
    setStatus("");
    showResult(j);
  } catch (e) {
    setStatus(e.message, "error");
  } finally {
    $("#askBtn").disabled = false;
  }
}

function showResult(j) {
  const p = j.plan; lastPlan = p;
  $("#result").hidden = false;
  const badge = $("#sourceBadge");
  badge.textContent = j.source === "gemini" ? "Gemini" : "Offline";
  badge.className = `badge ${j.source === "gemini" ? "" : "offline"}`;
  const langName = { en: "English", hi: "Hindi", mr: "Marathi" }[j.parsed.language] || j.parsed.language;
  $("#parsedLine").textContent = `${j.parsed.origin} → ${j.parsed.destination}${j.parsed.arrive_by ? " · by " + j.parsed.arrive_by : ""} · ${langName}`;
  const reply = $("#replyText");
  reply.textContent = j.reply;
  reply.lang = j.parsed.language;

  $("#leaveBy").textContent = p.leave_by;
  $("#arriveAt").textContent = p.arrive_at;
  $("#totalMin").textContent = `${p.totals.min} min`;

  $("#legs").innerHTML = p.legs.map(legHtml).join("");
  renderCompare(p);
  updateTripUi();
  MAP.drawTrip(p);
  $("#result").scrollIntoView({ behavior: "smooth", block: "start" });
}

function legHtml(l) {
  if (l.type === "metro") {
    return `<li class="leg metro"><div class="ico">M</div>
      <div class="what"><b>Pink Line: ${esc(l.from)} → ${esc(l.to)}</b>
      <span>Towards ${esc(l.towards)} · ${l.stops} stop${l.stops > 1 ? "s" : ""} · train every ~${l.wait * 2} min</span></div>
      <div class="meta"><b>${l.min} min</b>₹${l.cost}</div></li>`;
  }
  const icon = l.type === "walk" ? "🚶" : "🛺";
  const verb = l.type === "walk" ? "Walk" : "Auto";
  const toStation = CFG.stations.some((s) => s.name === l.to) && !l.exit;
  if (toStation) l = { ...l, to: `${l.to} station` };
  const exit = l.exit ? `<span class="exit">Exit ${esc(l.exit.id)} · ${esc(l.exit.to)}</span>` : "";
  const feeder = l.feeder ? `<span><br>Also: ${esc(l.feeder)}</span>` : "";
  return `<li class="leg"><div class="ico">${icon}</div>
    <div class="what"><b>${verb} to ${esc(l.to)}</b><span>${l.km} km from ${esc(l.from)}</span>${feeder}<br>${exit}</div>
    <div class="meta"><b>${l.min} min</b>${l.cost ? "₹" + l.cost : "Free"}</div></li>`;
}

function renderCompare(p) {
  const maxMin = Math.max(...p.compare.map((c) => c.min));
  const maxCost = Math.max(...p.compare.map((c) => c.cost), 1);
  const maxCo2 = Math.max(...p.compare.map((c) => c.co2), 0.01);
  const label = (m) => (m === "metro" ? "Metro" : m === "cab" ? "Cab" : m === "bike" ? "Bike" : m === "walk" ? "Walk" : "Auto");
  $("#compare").innerHTML = p.compare.map((c) => `
    <div class="cmp ${c.mode === "metro" ? "metro" : ""}">
      <div class="name">${label(c.mode)}</div>
      <div class="bars">
        <div class="bar-row"><div class="bar" style="width:${(c.min / maxMin) * 70}%"></div><em>${c.min} min</em></div>
        <div class="bar-row"><div class="bar" style="width:${(c.cost / maxCost) * 70}%"></div><em>₹${c.cost}</em></div>
        <div class="bar-row"><div class="bar" style="width:${(c.co2 / maxCo2) * 70}%"></div><em>${c.co2} kg CO₂</em></div>
      </div>
    </div>`).join("");
  const s = p.savings;
  if (p.metro_useful) {
    const t = s.minutes_vs_cab > 0 ? `only ${s.minutes_vs_cab} min slower` : `${-s.minutes_vs_cab} min faster`;
    $("#saveLine").textContent = `Metro saves ₹${s.money_vs_cab} and ${s.co2_vs_cab} kg CO₂ vs a cab, ${t}.`;
  } else {
    $("#saveLine").textContent = "Short trip: the metro isn't worth it here.";
  }
}

/* ---------------- trip + points ---------------- */
function updateTripUi() {
  const btn = $("#tripBtn");
  if (!lastPlan) return;
  const pts = lastPlan.points;
  const active = state.active && state.active.key === tripKey(lastPlan);
  $("#earnLine").textContent = pts ? `Earn ${pts} Metro Points on this trip` : "No points for trips without the metro";
  btn.disabled = !pts;
  btn.textContent = active ? `I've arrived (+${pts})` : "Start trip";
}
const tripKey = (p) => `${p.origin.name}>${p.destination.name}`;

function tripButton() {
  if (!lastPlan || !lastPlan.points) return;
  const key = tripKey(lastPlan);
  if (state.active && state.active.key === key) {
    addPoints(lastPlan.points, `Ride: ${lastPlan.legs[1].from} → ${lastPlan.legs[1].to}`);
    state.active = null; save();
    openModal(`<h3>Trip complete 🎉</h3><p>You earned <b>${lastPlan.points}</b> Metro Points and saved about
      <b>${lastPlan.savings.co2_vs_cab} kg</b> of CO₂.</p><p class="muted small">Balance: ${state.points} points</p>
      <button class="btn primary" onclick="showTab('points');closeModal()">Spend points</button>`);
  } else {
    state.active = { key, started: Date.now() }; save();
  }
  updateTripUi();
}

function renderPoints() {
  $("#pointsTop").textContent = state.points;
  $("#pointsBig").textContent = state.points;
  if (!CFG) return;
  const stName = (id) => CFG.stations.find((s) => s.id === id)?.name || id;
  $("#shopGrid").innerHTML = CFG.shops.map((s) => `
    <div class="shop"><b>${esc(s.name)}</b><span class="where">Inside ${esc(stName(s.station))}</span>
      <span class="muted small">${esc(s.type)}</span><span class="offer">${esc(s.offer)}</span>
      <button class="btn ${state.points >= s.points ? "primary" : "ghost"}" data-shop="${s.id}" ${state.points >= s.points ? "" : "disabled"}>
        Redeem · ${s.points} pts</button></div>`).join("");
  $$("#shopGrid [data-shop]").forEach((b) => (b.onclick = () => redeem(b.dataset.shop)));
  $("#history").innerHTML = state.history.slice(0, 20).map((h) => `
    <li><span>${esc(h.label)}<br><span class="muted small">${new Date(h.t).toLocaleString()}</span></span>
    <span class="${h.delta > 0 ? "plus" : "minus"}">${h.delta > 0 ? "+" : ""}${h.delta}</span></li>`).join("");
}

function redeem(id) {
  const s = CFG.shops.find((x) => x.id === id);
  if (!s || state.points < s.points) return;
  const code = "PM-" + Math.random().toString(36).slice(2, 8).toUpperCase();
  addPoints(-s.points, `Redeemed: ${s.offer} at ${s.name}`);
  openModal(`<h3>${esc(s.name)}</h3><p>${esc(s.offer)}</p><div class="coupon">${code}</div>
    <p class="muted small">Show this code at the counter. Valid today.</p>`);
}

/* ---------------- share ---------------- */
async function share() {
  if (!lastPlan) return;
  const p = lastPlan, m = p.metro_useful ? p.legs[1] : null;
  const url = `${location.origin}/?q=${encodeURIComponent(lastQuery)}`;
  const text = `I'm on my way to ${p.destination.name}. Leaving ${p.leave_by}, arriving around ${p.arrive_at}` +
    (m ? ` via Pune Metro Pink Line (${m.from} → ${m.to}).` : ".");
  if (navigator.share) {
    try { await navigator.share({ title: "My MetroLink trip", text, url }); return; } catch { /* cancelled */ }
  }
  const wa = `https://wa.me/?text=${encodeURIComponent(text + " " + url)}`;
  try { await navigator.clipboard.writeText(`${text} ${url}`); } catch { /* ignore */ }
  openModal(`<h3>Share my trip</h3><p class="small">${esc(text)}</p>
    <p class="muted small">Copied to clipboard.</p>
    <a class="btn primary" href="${wa}" target="_blank" rel="noopener">Send on WhatsApp</a>`);
}

/* ---------------- voice ---------------- */
function listen() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { setStatus("Voice input isn't supported in this browser. Try Chrome.", "error"); return; }
  const rec = new SR();
  rec.lang = voiceLang; rec.interimResults = true; rec.maxAlternatives = 1;
  const btn = $("#micBtn");
  btn.classList.add("listening");
  setStatus("Listening… speak now");
  rec.onresult = (e) => { $("#askInput").value = [...e.results].map((r) => r[0].transcript).join(" "); };
  rec.onerror = (e) => setStatus(`Voice error: ${e.error}`, "error");
  rec.onend = () => { btn.classList.remove("listening"); if ($("#askInput").value.trim()) ask(); else setStatus(""); };
  rec.start();
}

/* ---------------- scan a sign (Gemini vision) ---------------- */
async function scan(e) {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  if (!CFG.gemini) { setStatus("Scanning signs needs a Gemini API key (GEMINI_API_KEY).", "error"); return; }
  setStatus("Gemini is reading the image…");
  const fd = new FormData();
  fd.append("image", file);
  fd.append("lang", { "en-IN": "en", "hi-IN": "hi", "mr-IN": "mr" }[voiceLang]);
  try {
    const r = await fetch("/api/scan", { method: "POST", body: fd });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail || "Couldn't read the image.");
    setStatus("");
    openModal(`<h3>What the sign says</h3><img src="${URL.createObjectURL(file)}" style="max-width:100%;border-radius:10px">
      <p style="white-space:pre-line;text-align:left">${esc(j.reply)}</p>`);
  } catch (err) { setStatus(err.message, "error"); }
}

/* ---------------- stations ---------------- */
function renderStations() {
  $("#stationList").innerHTML = CFG.stations.map((s) => `
    <li data-id="${s.id}"><div><b>${esc(s.name)}</b><div class="sub">${esc(s.name_mr)}</div>
      ${s.interchange ? `<div class="tagline">Interchange: ${esc(s.interchange)}</div>` : ""}</div>
      <div class="sub">${s.facilities.includes("lift") ? "♿" : ""} ${s.facilities.includes("parking") ? "🅿️" : ""}</div></li>`).join("");
  $$("#stationList li").forEach((li) => (li.onclick = () => openStation(li.dataset.id)));
}

async function openStation(id) {
  showTab("stations");
  $$("#stationList li").forEach((li) => li.classList.toggle("sel", li.dataset.id === id));
  const s = await fetch(`/api/stations/${id}`).then((r) => r.json());
  const det = $("#stationDetail");
  det.hidden = false;
  det.innerHTML = `
    <h3>${esc(s.name)} <span class="muted small">${esc(s.name_mr)} · ${esc(s.name_hi)}</span></h3>
    <div class="facts">${Object.entries(FACILITY).map(([k, v]) => `<span class="fact ${s.facilities.includes(k) ? "" : "no"}">${v}</span>`).join("")}</div>
    <div class="exits">${s.exits.map((e) => `<div class="exit-card"><b>Exit ${esc(e.id)}</b> → ${esc(e.to)}<br>
      <span class="muted small">${e.lift ? "Lift ✓" : "No lift"} · ${e.escalator ? "Escalator ✓" : "Stairs only"}</span></div>`).join("")}</div>
    ${s.feeder ? `<p class="small"><b>Last mile:</b> ${esc(s.feeder)}</p>` : ""}
    ${s.interchange ? `<p class="small"><b>Interchange:</b> ${esc(s.interchange)}</p>` : ""}
    <h3 style="margin-top:12px">Shops inside</h3>
    ${s.shops.length ? s.shops.map((sh) => `<p class="small"><b>${esc(sh.name)}</b> · ${esc(sh.type)}<br><span style="color:var(--pink-dark)">${esc(sh.offer)} for ${sh.points} pts</span></p>`).join("") : `<p class="muted small">No partner shops yet.</p>`}`;
  MAP.focus(s);
  det.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

/* ---------------- modal ---------------- */
function openModal(html) { $("#modalBody").innerHTML = html; $("#modal").hidden = false; }
function closeModal() { $("#modal").hidden = true; }
window.showTab = showTab; window.closeModal = closeModal;

/* ---------------- map: Google Maps if a key is set, else Leaflet ---------------- */
async function createMap(cfg) {
  if (cfg.maps_key) {
    try { return await googleMap(cfg.maps_key); } catch (e) { console.warn("Google Maps failed, using Leaflet", e); }
  }
  return leafletMap();
}

function leafletMap() {
  const map = L.map("map", { zoomControl: true }).setView([18.565, 73.775], 12);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "© OpenStreetMap contributors", maxZoom: 19,
  }).addTo(map);
  let tripLayer = L.layerGroup().addTo(map);
  return {
    drawLine(stations) {
      L.polyline(stations.map((s) => [s.lat, s.lng]), { color: PINK, weight: 6, opacity: 0.85 }).addTo(map);
      stations.forEach((s) => {
        L.circleMarker([s.lat, s.lng], { radius: 5, color: PINK, weight: 3, fillColor: "#fff", fillOpacity: 1 })
          .bindTooltip(s.name, { className: "st-label", direction: "top", offset: [0, -6] })
          .on("click", () => openStation(s.id)).addTo(map);
      });
      map.fitBounds(L.latLngBounds(stations.map((s) => [s.lat, s.lng])).pad(0.05));
    },
    drawTrip(p) {
      tripLayer.clearLayers();
      const all = [];
      p.legs.forEach((l) => {
        all.push(...l.path);
        if (l.type === "metro") {
          L.polyline(l.path, { color: PURPLE, weight: 10, opacity: 0.35 }).addTo(tripLayer);
          L.polyline(l.path, { color: PINK, weight: 6 }).addTo(tripLayer);
        } else {
          L.polyline(l.path, { color: PURPLE, weight: 4, dashArray: "6 7" }).addTo(tripLayer);
        }
      });
      L.circleMarker([p.origin.lat, p.origin.lng], { radius: 9, color: "#fff", weight: 3, fillColor: PURPLE, fillOpacity: 1 })
        .bindTooltip("Start: " + p.origin.name, { permanent: true, direction: "left", className: "st-label" }).addTo(tripLayer);
      L.circleMarker([p.destination.lat, p.destination.lng], { radius: 9, color: "#fff", weight: 3, fillColor: PINK, fillOpacity: 1 })
        .bindTooltip("End: " + p.destination.name, { permanent: true, direction: "right", className: "st-label" }).addTo(tripLayer);
      map.fitBounds(L.latLngBounds(all).pad(0.2));
    },
    focus(s) { map.setView([s.lat, s.lng], 15); },
  };
}

function googleMap(key) {
  return new Promise((resolve, reject) => {
    window.gm_authFailure = () => reject(new Error("Google Maps auth failed"));
    window.__gmReady = () => {
      const g = google.maps;
      const map = new g.Map($("#map"), {
        center: { lat: 18.565, lng: 73.775 }, zoom: 12, mapTypeControl: false, streetViewControl: false,
        styles: [
          { featureType: "poi.business", stylers: [{ visibility: "off" }] },
          { featureType: "transit", elementType: "labels.icon", stylers: [{ visibility: "off" }] },
        ],
      });
      const info = new g.InfoWindow();
      let trip = [];
      const ll = ([lat, lng]) => ({ lat, lng });
      const dot = (fill, scale = 6, stroke = PINK) => ({ path: g.SymbolPath.CIRCLE, scale, fillColor: fill, fillOpacity: 1, strokeColor: stroke, strokeWeight: 3 });
      resolve({
        drawLine(stations) {
          new g.Polyline({ map, path: stations.map((s) => ({ lat: s.lat, lng: s.lng })), strokeColor: PINK, strokeWeight: 6, strokeOpacity: 0.85 });
          const b = new g.LatLngBounds();
          stations.forEach((s) => {
            const m = new g.Marker({ map, position: { lat: s.lat, lng: s.lng }, icon: dot("#fff", 5), title: s.name });
            m.addListener("click", () => { info.setContent(`<b>${esc(s.name)}</b>`); info.open(map, m); openStation(s.id); });
            b.extend(m.getPosition());
          });
          map.fitBounds(b, 40);
        },
        drawTrip(p) {
          trip.forEach((o) => o.setMap(null)); trip = [];
          const b = new g.LatLngBounds();
          p.legs.forEach((l) => {
            l.path.forEach((pt) => b.extend(ll(pt)));
            if (l.type === "metro") {
              trip.push(new g.Polyline({ map, path: l.path.map(ll), strokeColor: PURPLE, strokeOpacity: 0.35, strokeWeight: 11 }));
              trip.push(new g.Polyline({ map, path: l.path.map(ll), strokeColor: PINK, strokeWeight: 6 }));
            } else {
              trip.push(new g.Polyline({ map, path: l.path.map(ll), strokeOpacity: 0, icons: [{ icon: { path: "M 0,-1 0,1", strokeOpacity: 1, strokeColor: PURPLE, scale: 3 }, offset: "0", repeat: "12px" }] }));
            }
          });
          trip.push(new g.Marker({ map, position: ll([p.origin.lat, p.origin.lng]), icon: dot(PURPLE, 9, "#fff"), title: "Start: " + p.origin.name, label: { text: "A", color: "#fff", fontSize: "11px" } }));
          trip.push(new g.Marker({ map, position: ll([p.destination.lat, p.destination.lng]), icon: dot(PINK, 9, "#fff"), title: "End: " + p.destination.name, label: { text: "B", color: "#fff", fontSize: "11px" } }));
          map.fitBounds(b, 50);
        },
        focus(s) { map.setCenter({ lat: s.lat, lng: s.lng }); map.setZoom(15); },
      });
    };
    const sc = document.createElement("script");
    sc.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&callback=__gmReady`;
    sc.async = true; sc.onerror = () => reject(new Error("Google Maps script failed"));
    document.head.append(sc);
  });
}
