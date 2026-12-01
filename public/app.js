"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STORE = { zimaos: "ZimaOS", linuxserver: "LinuxServer" };
const STATUS = { actief: "Actief onderhouden", rustig: "Rustig", stil: "Lang niet bijgewerkt", gearchiveerd: "Gearchiveerd", onbekend: "Activiteit onbekend" };
const PER_KEER = 60;
const MERK = { interessant: "Interessant", heb: "Heb ik al" };
const plat = t => t.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f'\u2019-]/g, "");
let laatstGehaald = 0, weergave = "etalage";
const dagenOud = d => d ? (Date.now() - new Date(d)) / 864e5 : Infinity;
const getal = n => n.toLocaleString("nl-NL");
const terugNaar = () => weergave === "etalage" ? "#/" : "#/" + weergave;
const releaseLabel = a => `${a.versie.slice(0, 20)} · ${datum(a.vdatum)}`;
const opDatum = (a, b) => b.vdatum.localeCompare(a.vdatum) || b.sterren - a.sterren;
// rij: volgorde op de etalage, orde: volgorde op het eigen tabblad
// de 120 populairste apps, verdeeld in 10 groepjes van 12: elke dag staat een ander groepje vooraan
const POPULAIR_PER_DAG = 12, POPULAIR_DAGEN = 10, PER_RIJ = 24;
function populairVandaag(l) {
  const nu = new Date(), dag = Date.UTC(nu.getFullYear(), nu.getMonth(), nu.getDate()) / 864e5;
  const beurt = i => (i % POPULAIR_DAGEN - dag % POPULAIR_DAGEN + POPULAIR_DAGEN) % POPULAIR_DAGEN;
  return l.slice(0, POPULAIR_PER_DAG * POPULAIR_DAGEN).map((a, i) => [beurt(i), i, a]).sort((x, y) => x[0] - y[0] || x[1] - y[1]).map(x => x[2]);
}
const LIJSTEN = {
  populair: { naam: "Populair op GitHub", uitleg: "De 120 apps met de meeste sterren op GitHub. Elke dag staan er andere vooraan. Sterren meten populariteit, niet kwaliteit.",
    past: a => a.status === "actief" && a.sterren > 0, orde: (a, b) => b.sterren - a.sterren || a.id.localeCompare(b.id), dagelijks: true, label: a => `★ ${getal(a.sterren)}` },
  groot: { naam: "Grote updates", uitleg: "Nieuwe hoofdversies (zoals 3.0) van de afgelopen 90 dagen.",
    past: a => /^v?[1-9]\d{0,2}\.0(\.0)?$/.test(a.versie) && dagenOud(a.vdatum) <= 90, rij: (a, b) => b.sterren - a.sterren, orde: opDatum, label: releaseLabel },
  releases: { naam: "Verse releases", uitleg: "Apps met een nieuwe versie in de afgelopen 30 dagen.",
    past: a => a.versie && dagenOud(a.vdatum) <= 30, rij: (a, b) => b.sterren - a.sterren, orde: opDatum, label: releaseLabel },
  stijgers: { naam: "Stijgers", uitleg: "Apps die de meeste sterren op GitHub winnen.",
    past: a => a.groei > 0, orde: (a, b) => b.groei - a.groei, label: a => `+${getal(a.groei)} sterren` },
  actief: { naam: "Meest actief", uitleg: "Apps met de meeste wijzigingen in de code in de afgelopen drie maanden.",
    past: a => a.commits > 0, orde: (a, b) => b.commits - a.commits, label: a => `${getal(a.commits)} wijzigingen` },
};
function kies(k, orde) {
  const l = apps.filter(a => a.status !== "gearchiveerd" && LIJSTEN[k].past(a)).sort(orde || LIJSTEN[k].orde);
  return LIJSTEN[k].dagelijks ? populairVandaag(l) : l;
}
const vitrine = (a, label) => `<a class="vit" href="#/app/${encodeURIComponent(a.id)}">
    <span class="plaat">${logo(a, "groot")}${a.beeld ? `<img class="dek" src="${esc(a.beeld)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}</span>
    <span class="vittekst"><span class="naam">${esc(a.naam)}</span><span class="kort"${a.nl ? "" : ' lang="en"'}>${esc(a.kort)}</span><span class="merkje">${esc(label)}</span></span></a>`;
const stijgersWachten = () => info.groei_sinds ? "Nog geen stijgers sinds de eerste meting." : "Appdeck meet nu elke dag de sterren. De eerste stijgers verschijnen na ongeveer een week.";

function uitgelicht() {
  // elke dag een andere populaire, actieve app met een screenshot
  const keuze = apps.filter(a => a.beeld && a.status === "actief" && !a.merk.includes("heb")).sort((a, b) => b.sterren - a.sterren).slice(0, 40);
  if (!keuze.length) return "";
  const a = keuze[Math.floor(Date.now() / 864e5) % keuze.length];
  return `<a class="held" href="#/app/${encodeURIComponent(a.id)}">
    <span class="heldtekst"><span class="boven">Uitgelicht vandaag</span><span class="heldkop">${logo(a, "groot")}<span class="heldnaam">${esc(a.naam)}</span></span>
    <span class="kort"${a.nl ? "" : ' lang="en"'}>${esc(a.kort)}</span><span class="knop primair">Bekijken</span></span>
    <span class="plaat">${logo(a, "groot")}<img class="dek" src="${esc(a.beeld)}" alt="Screenshot van ${esc(a.naam)}" referrerpolicy="no-referrer"></span></a>`;
}
const rijStand = {};  // hoe ver er in elke rij is gebladerd
function rijKnoppen(vak) {
  const baan = vak.querySelector(".baan");
  if (!baan || !baan.clientWidth) return;
  const [terug, verder] = vak.querySelectorAll(".pijl");
  terug.disabled = baan.scrollLeft < 2;
  verder.disabled = baan.scrollLeft + baan.clientWidth >= baan.scrollWidth - 2;
  vak.querySelector(".pijlen").classList.toggle("hidden", terug.disabled && verder.disabled);
}
function herstelRijen() {
  document.querySelectorAll("#etalage .rijvak").forEach(vak => {
    const baan = vak.querySelector(".baan");
    if (baan) baan.scrollLeft = rijStand[vak.dataset.rij] || 0;
    rijKnoppen(vak);
  });
}
function tekenEtalage() {
  const rij = (k, titel, link, l, label, leeg) => l.length || leeg ? `<section class="rijvak" data-rij="${k}"><div class="rijkop"><h2>${titel}</h2>${l.length ? `<span class="rijknoppen"><a href="${link}">Alles bekijken (${getal(l.length)})</a>
      <span class="pijlen"><button type="button" class="pijl" data-richting="-1" aria-label="${titel}: vorige">&lsaquo;</button><button type="button" class="pijl" data-richting="1" aria-label="${titel}: volgende">&rsaquo;</button></span></span>` : ""}</div>
    ${l.length ? `<div class="baan">${l.slice(0, PER_RIJ).map(a => vitrine(a, label(a))).join("")}</div>` : `<p class="muted">${leeg}</p>`}</section>` : "";
  const nieuw = apps.filter(a => a.nieuw).sort((a, b) => b.sterren - a.sterren);
  $("etalage").innerHTML = apps.length ? uitgelicht()
    + Object.entries(LIJSTEN).map(([k, v]) => rij(k, v.naam, "#/" + k, kies(k, v.rij), v.label, k === "stijgers" ? stijgersWachten() : "")).join("")
    + rij("nieuw", "Nieuw deze week", "#/alle", nieuw, a => a.cats.join(", "))
    : '<div class="leeg">De bronnen worden opgehaald. Dit duurt de eerste keer een paar minuten.</div>';
  const allesNieuw = document.querySelector('[data-rij="nieuw"] a[href="#/alle"]');
  if (allesNieuw) allesNieuw.onclick = () => { $("bron").value = "nieuw"; nieuwStand(); };
  document.querySelectorAll("#etalage .rijvak").forEach(vak => {
    const baan = vak.querySelector(".baan");
    if (!baan) return;
    baan.onscroll = () => { if (baan.clientWidth) rijStand[vak.dataset.rij] = baan.scrollLeft; rijKnoppen(vak); };
    vak.querySelectorAll(".pijl").forEach(p => p.onclick = () => baan.scrollBy({ left: p.dataset.richting * (baan.clientWidth + 12), behavior: "smooth" }));
  });
  herstelRijen();
}
addEventListener("resize", () => document.querySelectorAll("#etalage .rijvak").forEach(rijKnoppen));
let apps = [], info = {}, getoond = PER_KEER, huidig = null, composeNr = 0, beeldNr = 0, scrollPos = 0, peil = null;

async function api(pad, body) {
  const r = await fetch(pad, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Appdeck": "1" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && pad !== "/api/login") { toonLogin(); throw new Error("Niet ingelogd"); }
  if (!r.ok) throw new Error(d.fout || "Er ging iets mis");
  return d;
}
function toast(t, fout) {
  const el = $("toast"); el.textContent = t; el.className = "toast" + (fout ? " bad" : "");
  clearTimeout(el.t); el.t = setTimeout(() => el.classList.add("hidden"), 4000);
}
const datum = d => d ? new Date(d).toLocaleDateString("nl-NL", { day: "numeric", month: "long", year: "numeric" }) : "onbekend";
const geld = n => "$" + Number(n).toLocaleString("nl-NL", { minimumFractionDigits: 2, maximumFractionDigits: n < 0.1 ? 4 : 2 });
const logo = (a, extra = "") => `<span class="logo ${extra}">${esc(a.naam.slice(0, 1).toUpperCase())}${a.logo ? `<img src="${esc(a.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}</span>`;
const MERKICOON = { interessant: "star", heb: "check-circle" };
const ico = soort => `<span class="ico ${soort.split(" ").map(s => "i-" + s).join(" ")}" aria-hidden="true"></span>`;
const naam = n => `title="${n}" aria-label="${n}"`;
const link = (url, n, i) => `<a class="knop ikoon" href="${esc(url)}" target="_blank" rel="noopener noreferrer" ${naam(n)}>${ico(i)}</a>`;
const pillen = a => (a.nieuw ? '<span class="pil nieuw">Nieuw</span>' : "") + (a.merk || []).map(m => `<span class="pil merk">${MERK[m]}</span>`).join("") + `<span class="pil ${esc(a.status)}">${STATUS[a.status]}</span>` + a.stores.filter((v, i, l) => l.indexOf(v) === i).map(s => `<span class="pil">${STORE[s] || esc(s)}</span>`).join("");

// kapotte afbeeldingen: logo valt terug op de letter, screenshot verdwijnt
document.addEventListener("error", e => {
  if (e.target.tagName !== "IMG" || e.target.id === "groot") return;
  const knop = e.target.closest(".shots button");
  if (knop) { const vak = knop.parentElement; knop.remove(); if (!vak.children.length) vak.closest(".card").remove(); }
  else if (e.target.closest(".logo") || e.target.classList.contains("dek")) e.target.remove();
}, true);

// ---------- overzicht ----------
function gefilterd() {
  const woorden = plat($("zoek").value).split(/\s+/).filter(Boolean);
  const cat = $("cat").value, f = $("bron").value, orde = $("orde").value, alt = $("alt").value;
  const past = { nl: a => a.nl, actief: a => a.status === "actief", nieuw: a => a.nieuw, interessant: a => a.merk.includes("interessant"), heb: a => a.merk.includes("heb") };
  const uit = apps.filter(a => (!cat || a.cats.includes(cat))
    && (!alt || a.alts.some(x => x.toLowerCase() === alt))
    && (!f || (past[f] ? past[f](a) : a.stores.includes(f)))
    && woorden.every(w => a.zoek.includes(w)));
  const opNaam = (a, b) => a.naam.localeCompare(b.naam, "nl");
  uit.sort(orde === "naam" ? opNaam : orde === "nieuw" ? (a, b) => b.bijgewerkt.localeCompare(a.bijgewerkt) || opNaam(a, b) : (a, b) => b.sterren - a.sterren || opNaam(a, b));
  // treffers in de naam eerst, daarna in de korte omschrijving, dan de rest
  const rang = a => woorden.every(w => a.pnaam.includes(w)) ? 0 : woorden.every(w => a.pkort.includes(w)) ? 1 : 2;
  if (woorden.length) uit.sort((a, b) => rang(a) - rang(b));
  return uit;
}
const appKaart = a => `<a class="app" href="#/app/${encodeURIComponent(a.id)}">
    <span class="appkop">${logo(a)}<span class="krimp"><div class="naam">${esc(a.naam)}</div><div class="sub">${esc(a.alts.length ? "Alternatief voor " + a.alts.join(", ") : a.cats.join(", "))}</div></span></span>
    <p class="kort"${a.nl ? "" : ' lang="en"'}>${esc(a.kort)}</p><span class="pillen">${pillen(a)}</span></a>`;
function tekenLijst() {
  const eigen = LIJSTEN[weergave];
  $("etalage").classList.toggle("hidden", weergave !== "etalage");
  $("filters").classList.toggle("hidden", weergave !== "alle");
  $("lijstkop").classList.toggle("hidden", !eigen);
  $("raster").classList.toggle("hidden", weergave === "etalage");
  $("raster").classList.toggle("vitrines", !!eigen);
  $("raster").classList.toggle("raster", !eigen);
  document.querySelectorAll("#tabbladen a").forEach(t => t.classList.toggle("aan", t.getAttribute("href") === terugNaar()));
  if (weergave === "etalage") { $("meer").classList.add("hidden"); return tekenEtalage(); }
  if (eigen) {
    const l = kies(weergave);
    $("lijstkop").textContent = eigen.uitleg + (weergave === "stijgers" && info.groei_sinds ? ` Gemeten sinds ${datum(info.groei_sinds)}.` : "");
    $("raster").innerHTML = l.slice(0, getoond).map(a => vitrine(a, eigen.label(a))).join("")
      || `<div class="leeg">${weergave === "stijgers" ? stijgersWachten() : "Nog niets te tonen."}</div>`;
    $("meer").classList.toggle("hidden", l.length <= getoond);
    return;
  }
  const l = gefilterd();
  $("telling").textContent = `${l.length.toLocaleString("nl-NL")} apps`;
  $("raster").innerHTML = l.slice(0, getoond).map(appKaart).join("")
    || `<div class="leeg">${apps.length ? "Geen apps gevonden." : "De bronnen worden opgehaald. Dit duurt de eerste keer een paar minuten."}</div>`;
  $("meer").classList.toggle("hidden", l.length <= getoond);
}
function vulKeuzes(id, html) {
  const el = $(id), gekozen = el.value;
  if (el.vorige === html) return; // niet onnodig verversen terwijl de lijst open staat
  el.innerHTML = el.vorige = html; el.value = gekozen;
  if (el.selectedIndex < 0) el.value = "";
}
async function haalApps() {
  const d = await api("/api/apps");
  info = d.overzicht; laatstGehaald = Date.now();
  apps = d.apps.map(a => ({ ...a, pnaam: plat(a.naam), pkort: plat([a.kort, a.en, a.alts.join(" "), a.cats.join(" ")].join(" ")) }));
  const cats = [...new Set(apps.flatMap(a => a.cats))].sort((a, b) => (a === "Overig") - (b === "Overig") || a.localeCompare(b, "nl"));
  vulKeuzes("cat", '<option value="">Alle categorieën</option>' + cats.map(c => `<option>${esc(c)}</option>`).join(""));
  const alts = new Map();
  for (const a of apps) for (const x of a.alts) { const k = x.toLowerCase(), v = alts.get(k) || { naam: x, n: 0 }; v.n++; alts.set(k, v); }
  vulKeuzes("alt", '<option value="">Alternatief voor…</option>' + [...alts].sort((a, b) => a[1].naam.localeCompare(b[1].naam, "nl")).map(([k, v]) => `<option value="${esc(k)}">${esc(v.naam)} (${v.n})</option>`).join(""));
  $("versie").textContent = "Appdeck " + info.versie;
  $("melding").innerHTML = (info.fouten || []).length ? `<p class="warn">Niet alle bronnen konden worden opgehaald: ${esc(info.fouten.join("; "))}</p>` : "";
  const nieuw = apps.filter(a => a.nieuw).length;
  $("nieuwKnop").textContent = `Nieuw deze week: ${nieuw}`;
  $("nieuwKnop").classList.toggle("hidden", !nieuw && $("bron").value !== "nieuw");
  $("nieuwKnop").classList.toggle("aan", $("bron").value === "nieuw");
  tekenLijst(); tekenInstellingen();
}
async function laad() {
  await haalApps();
  if (!apps.length || info.bezig_bronnen || info.taak.bezig) volg();
}

// ---------- detail ----------
async function tekenDetail(id) {
  const v = $("view-detail");
  v.innerHTML = `<a href="${terugNaar()}" class="terug">&larr; Terug naar het overzicht</a><div class="card muted">Laden…</div>`;
  let a;
  try { a = await api("/api/app/" + encodeURIComponent(id)); }
  catch (e) { v.querySelector(".card").textContent = e.message; return; }
  if (location.hash !== "#/app/" + encodeURIComponent(id)) return;
  huidig = a;
  const t = a.tekst;
  let uitleg;
  if (t) uitleg = `<h2>Wat doet het?</h2><p>${esc(t.wat)}</p>`
    + (t.functies.length ? `<h2>Functies</h2><ul>${t.functies.map(f => `<li>${esc(f)}</li>`).join("")}</ul>` : "")
    + (t.voor ? `<h2>Waarvoor gebruik je het?</h2><p>${esc(t.voor)}</p>` : "")
    + (t.alternatief ? `<h2>Alternatief voor</h2><p>${esc(t.alternatief)}</p>` : "")
    + (t.letop ? `<p class="warn">Let op: ${esc(t.letop)}</p>` : "")
    + `<p class="muted">Samengevat door AI op ${datum(t.datum)} uit de informatie van het project. Controleer belangrijke punten bij de bron.</p>`;
  else if (a.storetekst) uitleg = `<h2>Wat doet het?</h2><p class="regels">${esc(a.storetekst)}</p><p class="muted">Tekst uit de app store.</p>`;
  else uitleg = `<h2>Wat doet het?</h2><p lang="en">${esc(a.en || "Onbekend")}</p><p class="muted">Er is nog geen Nederlandse uitleg.</p>`;
  const feiten = [["Categorie", a.cats.join(", ")], ["Laatste activiteit", datum(a.bijgewerkt)],
    ["Laatste versie", a.versie ? `${a.versie}${a.versie_datum ? ` (${datum(a.versie_datum)})` : ""}` : "onbekend"],
    ["Licentie", a.licenties.join(", ") || "onbekend"], ["Sterren op GitHub", a.sterren ? a.sterren.toLocaleString("nl-NL") : "onbekend"], ["Docker", a.docker || a.composes.length ? "Ja" : "Niet vermeld"]];
  v.innerHTML = `<a href="${terugNaar()}" class="terug">&larr; Terug naar het overzicht</a>
  <div class="card"><div class="dkop">${logo(a, "groot")}<div><h3>${esc(a.naam)}</h3><div class="pillen">${pillen(a)}</div></div></div>
    <div class="knoppen">
      <button type="button" class="knop primair ikoon" id="composeKnop" ${naam(a.composes.length ? "Compose" : "Geen compose gevonden")} ${a.composes.length ? "" : "disabled"}>${ico("container")}</button>
      ${a.github ? link(a.github, "GitHub", "mark-github") : a.bron ? link(a.bron, "Broncode", "code") : ""}
      ${a.website && a.website !== a.bron ? link(a.website, "Website", "globe") : ""}
      <button type="button" class="knop ikoon" id="uitlegKnop" ${naam(t ? "Uitleg opnieuw maken" : "Nederlandse uitleg maken")}>${ico(t ? "sync" : "sparkle")}</button>
      ${Object.entries(MERK).map(([k, n]) => `<button type="button" class="knop ikoon merkknop" data-merk="${k}" ${naam(n)} aria-pressed="${a.merk.includes(k)}">${ico(MERKICOON[k] + " uit")}${ico(MERKICOON[k] + "-fill aan")}</button>`).join("")}
    </div></div>
  ${a.github_fout ? '<p class="warn">GitHub was niet bereikbaar. Screenshots of compose uit het project kunnen ontbreken.</p>' : ""}
  ${a.screenshots.length ? `<div class="card"><h2>Screenshots</h2><div class="shots">${a.screenshots.map(s => `<button type="button" data-src="${esc(s)}"><img src="${esc(s)}" alt="Screenshot van ${esc(a.naam)}" loading="lazy" referrerpolicy="no-referrer"></button>`).join("")}</div></div>` : '<div class="card"><h2>Screenshots</h2><p class="muted">Geen screenshots gevonden.</p></div>'}
  <div class="card">${uitleg}</div>
  <div class="card"><h2>Gegevens</h2><dl class="cijfers">${feiten.map(([k, w]) => `<dt>${k}</dt><dd>${esc(w)}</dd>`).join("")}</dl></div>
  ${a.gerelateerd.length ? `<div class="card"><h2>Gerelateerde apps</h2><div class="raster">${a.gerelateerd.map(appKaart).join("")}</div></div>` : ""}`;
  $("composeKnop").onclick = () => { composeNr = 0; tekenCompose(); $("composeModal").classList.remove("hidden"); $("composeDicht").focus(); };
  $("uitlegKnop").onclick = async e => {
    const knop = e.currentTarget;
    knop.disabled = true;
    try { info = await api("/api/uitleg", { soort: "een", id: a.id }); knop.innerHTML = ico("sync"); knop.classList.add("bezig"); toast("Bezig met de uitleg…"); volg(a.id); }
    catch (err) { toast(err.message, true); knop.disabled = false; }
  };
  v.querySelectorAll(".merkknop").forEach(b => b.onclick = async () => {
    try {
      const d = await api("/api/merk", { id: a.id, merk: b.dataset.merk, aan: b.getAttribute("aria-pressed") !== "true" });
      b.setAttribute("aria-pressed", d.merk.includes(b.dataset.merk));
      const k = apps.find(x => x.id === a.id);
      if (k) k.merk = a.merk = d.merk;
      v.querySelector(".dkop .pillen").innerHTML = pillen(a);
      tekenLijst();
    } catch (e) { toast(e.message, true); }
  });
  v.querySelectorAll(".shots button").forEach(b => b.onclick = () => { beeldNr = shots().indexOf(b.dataset.src); tekenBeeld(); $("beeld").classList.remove("hidden"); });
}

// ---------- compose ----------
function tekenCompose() {
  const c = huidig.composes[composeNr];
  $("composeTitel").textContent = "Compose voor " + huidig.naam;
  $("tabs").innerHTML = huidig.composes.map((x, i) => `<button class="chip ${i === composeNr ? "aan" : ""}" data-i="${i}">${esc(x.label)}</button>`).join("");
  $("tabs").querySelectorAll("button").forEach(b => b.onclick = () => { composeNr = +b.dataset.i; tekenCompose(); });
  $("herkomst").textContent = c.herkomst;
  $("waarschuw").innerHTML = c.waarschuwingen.map(w => `<p class="warn">${esc(w)}</p>`).join("");
  $("code").textContent = c.inhoud; $("code").scrollTop = 0;
}
async function kopieer(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch (e) { /* via http is dit niet beschikbaar */ }
  const v = document.createElement("textarea"); v.value = t; v.setAttribute("readonly", ""); v.style.position = "fixed"; v.style.opacity = "0";
  document.body.appendChild(v); v.select(); v.setSelectionRange(0, t.length);
  let ok = false; try { ok = document.execCommand("copy"); } catch (e) { /* niets */ }
  v.remove(); return ok;
}
$("kopieer").onclick = async () => (await kopieer(huidig.composes[composeNr].inhoud)) ? toast("Compose gekopieerd") : toast("Kopiëren lukt niet. Selecteer de tekst handmatig.", true);
$("download").onclick = () => {
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([huidig.composes[composeNr].inhoud], { type: "text/yaml" }));
  a.download = huidig.id + "-docker-compose.yml"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
const shots = () => [...document.querySelectorAll(".shots button")].map(b => b.dataset.src);
function tekenBeeld() { const l = shots(); beeldNr = (beeldNr + l.length) % l.length; $("groot").src = l[beeldNr]; for (const k of ["vorige", "volgende"]) $(k).style.visibility = l.length > 1 ? "visible" : "hidden"; }
$("groot").referrerPolicy = "no-referrer";
$("vorige").onclick = () => { beeldNr--; tekenBeeld(); };
$("volgende").onclick = () => { beeldNr++; tekenBeeld(); };
$("beeld").onclick = e => { if (e.target === $("beeld") || e.target === $("groot")) $("beeld").classList.add("hidden"); };
$("composeDicht").onclick = () => $("composeModal").classList.add("hidden");
$("composeModal").onclick = e => { if (e.target === $("composeModal")) $("composeModal").classList.add("hidden"); };
document.addEventListener("keydown", e => {
  if (e.key === "Escape") { $("composeModal").classList.add("hidden"); $("beeld").classList.add("hidden"); }
  if (!$("beeld").classList.contains("hidden") && e.key.startsWith("Arrow")) { beeldNr += e.key === "ArrowLeft" ? -1 : 1; tekenBeeld(); }
});

// ---------- instellingen ----------
function tekenInstellingen() {
  const o = info, t = o.taak;
  $("sleutelInfo").textContent = o.sleutel ? `Ingesteld (eindigt op ${o.sleutel.slice(1)}). De sleutel blijft op je server.` : "Nog niet ingesteld. De sleutel wordt alleen op je server bewaard.";
  if (document.activeElement !== $("budget")) $("budget").value = String(o.budget.toFixed(2)).replace(".", ",");
  $("cijfers").innerHTML = [["Apps in de gids", o.apps], ["Met uitleg van AI", o.met_uitleg], ["Totaal uitgegeven (berekend)", geld(o.kosten.totaal)],
    ["Gemiddeld per app", o.per_app ? geld(o.per_app) : "nog onbekend"], ["Model", o.model]].map(([k, w]) => `<dt>${k}</dt><dd>${esc(w)}</dd>`).join("");
  $("taak").innerHTML = t.soort ? `<div class="taakvak"><strong>${t.bezig ? "Bezig" : "Laatste taak"}: ${t.klaar} van ${t.totaal}</strong>
    <progress max="${t.totaal}" value="${t.klaar}"></progress><div class="muted">Kosten van deze taak: ${geld(t.kosten)}${t.fouten ? `, mislukt: ${t.fouten}` : ""}</div>
    ${t.melding ? `<div>${esc(t.melding)}</div>` : ""}${t.bezig ? '<div class="rij"><button class="knop klein" id="stop">Stoppen</button></div>' : ""}</div>` : "";
  if ($("stop")) $("stop").onclick = () => actie("/api/stop", {});
  $("testKnop").disabled = $("allesKnop").disabled = t.bezig;
  const u = o.updates, werk = u.zonder + u.gewijzigd;
  $("updCijfers").innerHTML = [["Apps zonder uitleg", u.zonder], ["Omschrijving gewijzigd", u.gewijzigd],
    ["Geschatte API-credits", !werk ? geld(0) : u.schatting != null ? geld(u.schatting) : "nog onbekend, doe eerst de test"]].map(([k, w]) => `<dt>${k}</dt><dd>${esc(w)}</dd>`).join("");
  $("updKnop").disabled = t.bezig || !o.goedgekeurd || !werk;
  $("updUitleg").textContent = !o.goedgekeurd ? "Keur eerst de test met 10 apps goed." : !werk ? "Alles is bij." : u.schatting != null && u.schatting > o.budget ? `De schatting is hoger dan je budget per keer (${geld(o.budget)}). De taak stopt bij die grens.` : "";
  $("goed").checked = o.goedgekeurd;
  $("goed").disabled = !o.goedgekeurd && !o.met_uitleg;
  $("allesKnop").disabled = t.bezig || !o.goedgekeurd;
  $("testLijst").innerHTML = apps.filter(a => a.nl).sort((a, b) => b.sterren - a.sterren).slice(0, 12).map(a => `<a class="chip" href="#/app/${encodeURIComponent(a.id)}">${esc(a.naam)}</a>`).join("");
  const rest = o.apps - o.met_uitleg;
  $("schatting").textContent = o.schatting_rest != null ? `Nog ${rest} apps, naar schatting ${geld(o.schatting_rest)}.` : "De schatting verschijnt na de test.";
  $("bronInfo").textContent = o.bezig_bronnen ? "Bezig met verversen…" : o.bijgewerkt ? `Laatst ververst op ${new Date(o.bijgewerkt * 1000).toLocaleString("nl-NL", { dateStyle: "long", timeStyle: "short" })}. Dit gebeurt elke dag automatisch.${(o.fouten || []).length ? " Mislukt: " + o.fouten.join("; ") : ""}` : "Nog niet opgehaald.";
  if (!o.opslag) $("bronInfo").textContent += " Let op: er is geen schrijfbare map gekoppeld aan /data.";
}
function volg(appId) {
  clearTimeout(peil);
  const was = { aantal: apps.length };
  peil = setTimeout(async () => {
    try {
      const vorige = apps.filter(a => a.nl).length;
      info = await api("/api/status");
      tekenInstellingen();
      if (info.taak.bezig || info.bezig_bronnen || !info.apps) {
        // nieuwe teksten tussendoor tonen, hooguit elke 20 seconden
        if (info.apps && (!was.aantal || (info.met_uitleg !== vorige && Date.now() - laatstGehaald > 20000))) await haalApps();
        volg(appId);
      } else {
        await laad();
        if (appId) { if (info.taak.melding && info.taak.melding !== "Klaar.") toast(info.taak.melding, true); if (location.hash === "#/app/" + encodeURIComponent(appId)) tekenDetail(appId); }
      }
    } catch (e) { if (e.message !== "Niet ingelogd") volg(appId); }
  }, 2000);
}
async function actie(pad, body, melding) {
  try { info = await api(pad, body); if (melding) toast(melding); if (pad === "/api/ververs") info = await api("/api/status"); tekenInstellingen(); if (info.taak.bezig || info.bezig_bronnen) volg(); return true; }
  catch (e) { toast(e.message, true); tekenInstellingen(); return false; }
}
// geen wachtwoordveld, anders houdt Safari de zoekbalk voor een gebruikersnaam
if (!CSS.supports("-webkit-text-security", "disc")) $("sleutel").type = "password";
$("sleutelOp").onclick = async () => { if (!$("sleutel").value.trim()) return toast("Plak eerst je sleutel in het veld.", true); if (await actie("/api/instellingen", { sleutel: $("sleutel").value }, "Sleutel opgeslagen")) $("sleutel").value = ""; };
$("sleutelWis").onclick = () => confirm("API-sleutel verwijderen uit Appdeck?") && actie("/api/instellingen", { sleutel: "" }, "Sleutel verwijderd");
$("budgetOp").onclick = () => actie("/api/instellingen", { budget: $("budget").value }, "Budget opgeslagen");
$("testKnop").onclick = () => actie("/api/uitleg", { soort: "test" });
$("goed").onchange = e => actie("/api/instellingen", { goedgekeurd: e.target.checked });
$("allesKnop").onclick = () => confirm(`${$("schatting").textContent} Maximaal ${geld(info.budget)} per keer. Doorgaan?`) && actie("/api/uitleg", { soort: "alles" });
$("updKnop").onclick = () => confirm(`Updates verwerken? Geschatte API-credits: ${info.updates.schatting != null ? geld(info.updates.schatting) : "onbekend"}. Maximaal ${geld(info.budget)} per keer.`) && actie("/api/uitleg", { soort: "updates" });
$("ververs").onclick = () => actie("/api/ververs", {}, "Verversen gestart");
$("uitloggen").onclick = async () => { await api("/api/logout", {}); toonLogin(); };

// ---------- back-up ----------
async function tekenBackups() {
  let l;
  try { l = (await api("/api/backups")).backups; } catch (e) { return; }
  $("backups").innerHTML = l.map(b => `<li><span>${esc(new Date(b.tijd * 1000).toLocaleString("nl-NL", { dateStyle: "medium", timeStyle: "short" }))} <span class="muted">${Math.max(1, Math.round(b.grootte / 1024))} kB</span></span>
    <span class="rij"><a class="knop klein" href="/api/backup/${esc(b.naam)}" download>Downloaden</a><button class="knop klein" data-naam="${esc(b.naam)}">Terugzetten</button></span></li>`).join("")
    || '<li class="muted">Nog geen back-up. De eerste komt zodra er uitleg of een markering is.</li>';
  $("backups").querySelectorAll("button").forEach(b => b.onclick = () => confirm("Deze back-up terugzetten? Er wordt niets gewist; teksten en markeringen uit de back-up worden toegevoegd.") && herstel({ naam: b.dataset.naam }));
}
async function herstel(body) {
  try { const d = await api("/api/herstel", body); toast(`Teruggezet: ${d.teksten} teksten`); await laad(); tekenBackups(); }
  catch (e) { toast(e.message, true); }
}
$("backupNu").onclick = async () => { try { await api("/api/backup", {}); toast("Back-up gemaakt"); tekenBackups(); } catch (e) { toast(e.message, true); } };
$("backupKies").onclick = () => $("backupBestand").click();
$("backupBestand").onchange = async e => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  let data;
  try { if (f.size > 19e6) throw new Error(); data = JSON.parse(await f.text()); }
  catch (err) { return toast("Dit bestand kan niet gelezen worden.", true); }
  if (confirm(`${f.name} terugzetten? Er wordt niets gewist.`)) herstel({ data });
};

// ---------- navigatie, thema, login ----------
function route() {
  const h = location.hash, detail = h.startsWith("#/app/"), set = h === "#/instellingen";
  const lijstZichtbaar = !$("view-lijst").classList.contains("hidden");
  if (lijstZichtbaar && (detail || set)) scrollPos = scrollY;
  $("view-lijst").classList.toggle("hidden", detail || set);
  $("view-detail").classList.toggle("hidden", !detail);
  $("view-instellingen").classList.toggle("hidden", !set);
  $("composeModal").classList.add("hidden"); $("beeld").classList.add("hidden");
  if (detail) { tekenDetail(decodeURIComponent(h.slice(6))); scrollTo(0, 0); }
  else if (set) { tekenInstellingen(); tekenBackups(); scrollTo(0, 0); }
  else {
    $("view-detail").innerHTML = "";
    const v = LIJSTEN[h.slice(2)] || h === "#/alle" ? h.slice(2) : "etalage";
    if (v !== weergave) { weergave = v; getoond = PER_KEER; scrollPos = 0; tekenLijst(); }
    if (v === "etalage") herstelRijen();
    scrollTo(0, scrollPos);
  }
  if (set) document.querySelector("#view-instellingen .terug").href = terugNaar();
}
addEventListener("hashchange", () => info.versie && route());
function opnieuw() { getoond = PER_KEER; scrollPos = 0; if (location.hash !== "#/alle") location.hash = "#/alle"; else tekenLijst(); }
const nieuwStand = () => $("nieuwKnop").classList.toggle("aan", $("bron").value === "nieuw");
$("zoek").oninput = $("cat").onchange = $("alt").onchange = $("orde").onchange = opnieuw;
$("bron").onchange = () => { nieuwStand(); opnieuw(); };
$("nieuwKnop").onclick = () => { $("bron").value = $("bron").value === "nieuw" ? "" : "nieuw"; nieuwStand(); opnieuw(); };
$("meer").onclick = () => { getoond += PER_KEER; tekenLijst(); };
function zetThema(t) {
  try { localStorage.setItem("appdeck_thema", t); } catch (e) { /* niet beschikbaar */ }
  if (t === "auto") document.documentElement.removeAttribute("data-theme"); else document.documentElement.setAttribute("data-theme", t);
  $("thema").querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.t === t));
}
$("thema").querySelectorAll("button").forEach(b => b.onclick = () => zetThema(b.dataset.t));
zetThema(document.documentElement.getAttribute("data-theme") || "auto");
function toonLogin() {
  clearTimeout(peil); info = {};
  for (const i of ["app", "composeModal", "beeld"]) $(i).classList.add("hidden");
  $("login").classList.remove("hidden");
  fetch("/api/versie").then(r => r.json()).then(d => $("loginVersie").textContent = "Appdeck " + d.versie).catch(() => {});
}
async function start() {
  try { await api("/api/status"); } catch (e) { if (e.message !== "Niet ingelogd") { toonLogin(); $("loginErr").textContent = e.message; } return; }
  $("login").classList.add("hidden"); $("app").classList.remove("hidden");
  await laad(); route();
}
$("loginForm").onsubmit = async e => {
  e.preventDefault(); $("loginErr").textContent = "";
  try { await api("/api/login", { gebruiker: $("user").value, wachtwoord: $("pw").value }); $("pw").value = ""; await start(); }
  catch (err) { $("loginErr").textContent = err.message; }
};
start();
