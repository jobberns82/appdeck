"""Appdeck: Nederlandstalige ontdekgids voor selfhosted apps."""
import gzip, hashlib, hmac, json, mimetypes, os, re, secrets, threading, time, unicodedata
from datetime import date, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import ai
import sources as S

WORTEL = Path(__file__).resolve().parent.parent
PUBLIC = WORTEL / "public"
DATA = Path(os.environ.get("DATA_DIR", "/data"))
VERSIE = (WORTEL / "VERSIE").read_text().strip()
GEBRUIKER = os.environ.get("APPDECK_USER", "")
WACHTWOORD = os.environ.get("APPDECK_PASSWORD", "")
SESSIE = 30 * 24 * 3600
VERVERS = 24 * 3600
TEST_AANTAL = 10
NIEUW_DAGEN = 7
MERKEN = ("interessant", "heb")
GROEI_DAGEN, GROEI_MINIMAAL = 30, 6
BACKUP_BEWAAR = 14
BACKUP_NAAM = re.compile(r"appdeck-\d{8}-\d{6}(-\d+)?\.json")
TEKSTVELDEN = ("kort", "wat", "voor", "alternatief", "letop", "datum", "model", "bronhash")


def backupmap():
    return Path(os.environ.get("BACKUP_DIR") or DATA / "backups")


def backups():
    """Nieuwste eerst."""
    m = backupmap()
    f = [p for p in m.glob("appdeck-*.json") if BACKUP_NAAM.fullmatch(p.name)] if m.is_dir() else []
    return sorted(f, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)


def plat(t):
    """Zoektekst: kleine letters, zonder accenten, apostrofs en koppeltekens."""
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c) and c not in "'\u2019-")


def bronhash(a):
    return hashlib.sha1(f"{a.get('en', '')}\0{a.get('lang', '')}".encode()).hexdigest()[:16]


def alternatieven(a, t):
    """Diensten die de app vervangt, uit de brontekst en uit de uitleg."""
    ruw = re.findall(r"\(alternative (?:to|for) ([^()]+)\)", a.get("en", ""), re.I)
    ruw.append((t or {}).get("alternatief", ""))
    uit = {}
    for deel in ruw:
        for n in re.split(r",|;|/|&|\s+(?:en|of|and|or)\s+", deel):
            n = n.strip(" .")
            n = re.sub(r"^(?:etc|e\.g|zoals|bijvoorbeeld)\b\.?\s*", "", n, flags=re.I)
            if 1 < len(n) <= 30 and len(n.split()) <= 4:
                uit.setdefault(n.lower(), n)
    return list(uit.values())


def lees(naam, standaard):
    try:
        return json.loads((DATA / naam).read_text("utf-8"))
    except FileNotFoundError:
        return standaard
    except Exception as e:
        print("Onleesbaar:", naam, e)
        return standaard


_schrijf = threading.Lock()


def schrijf(naam, waarde):
    with _schrijf:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = DATA / (naam + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(waarde, f, ensure_ascii=False)
        os.replace(tmp, DATA / naam)


class Gids:
    def __init__(self):
        self.slot = threading.RLock()
        cat = lees("catalogus.json", {})
        self.apps = {a["id"]: a for a in cat.get("apps", [])}
        self.bijgewerkt = cat.get("bijgewerkt", 0)
        self.fouten = [f for f in cat.get("fouten", []) if not f.startswith("BigBear:")]  # bron vervallen in 1.0.1
        self.bezig_bronnen = False
        self.teksten = lees("teksten.json", {})
        self.inst = {"sleutel": "", "budget": 2.0, "goedgekeurd": False, **lees("instellingen.json", {})}
        self.kosten = {"totaal": 0.0, "aanroepen": 0, **lees("kosten.json", {})}
        self.taak = {"bezig": False, "soort": "", "klaar": 0, "totaal": 0, "kosten": 0.0, "melding": "", "fouten": 0}
        self.stoppen = threading.Event()
        self.verouderd = cat.get("versie") != VERSIE  # na een update meteen opnieuw ophalen
        self.merken = lees("merken.json", {})
        self.sterren = lees("sterren.json", {})  # dagelijkse stand van de GitHub-sterren
        self.basis, self.groei_sinds = {}, ""
        self.gezien = lees("gezien.json", {})
        self.bijhouden()

    def bijhouden(self, nieuwe_bronnen=()):
        """Onthoudt wanneer een app voor het eerst verscheen en op welke brontekst de uitleg is gebaseerd."""
        with self.slot:
            if not self.apps:
                return
            self.meet_sterren()
            nu = time.time() if self.gezien else 0  # de eerste lijst is het uitgangspunt, niet "nieuw"
            nieuw = {}
            for a in self.apps.values():
                k = self.tkey(a)
                if k not in self.gezien:
                    # apps die er alleen zijn door een nieuw toegevoegde bron tellen niet als "nieuw"
                    door_bron = not a.get("awesome") and a.get("stores") and all(s["id"] in nieuwe_bronnen for s in a["stores"])
                    nieuw[k] = 0 if door_bron else nu
            if nieuw:
                self.gezien.update(nieuw)
                schrijf("gezien.json", self.gezien)
            aangevuld = False
            for a in self.apps.values():
                t = self.teksten.get(self.tkey(a))
                if t and "bronhash" not in t:
                    t["bronhash"] = bronhash(a)
                    aangevuld = True
            if aangevuld:
                schrijf("teksten.json", self.teksten)

    # tekstsleutel blijft gelijk als de volgorde van bronnen verandert
    @staticmethod
    def tkey(a):
        return S.sleutel(a["naam"]) + "|" + S.github_repo(a["bron"]).lower()

    def meet_sterren(self, vandaag=None):
        """Bewaart een keer per dag de sterren, om de stijgers te kunnen berekenen."""
        vandaag = vandaag or date.today()
        with self.slot:
            if vandaag.isoformat() not in self.sterren:
                self.sterren[vandaag.isoformat()] = {self.tkey(a): a["sterren"] for a in self.apps.values() if a["sterren"]}
                grens = (vandaag - timedelta(days=GROEI_DAGEN)).isoformat()
                self.sterren = {d: v for d, v in self.sterren.items() if d >= grens}
                schrijf("sterren.json", self.sterren)
            oudste = min(self.sterren)
            genoeg = (vandaag - date.fromisoformat(oudste)).days >= GROEI_MINIMAAL
            self.basis, self.groei_sinds = (self.sterren[oudste], oudste) if genoeg else ({}, "")

    def api_sleutel(self):
        return self.inst["sleutel"] or os.environ.get("ANTHROPIC_API_KEY", "")

    # ---------- bronnen ----------
    def ververs(self):
        with self.slot:
            if self.bezig_bronnen:
                return
            self.bezig_bronnen = True
        try:
            fouten = []
            oud = list(self.apps.values())
            try:
                awesome = S.haal_awesome(os.environ.get("AWESOME_DIR"))
            except Exception as e:
                fouten.append(f"awesome-selfhosted: {e}")
                awesome = [a for a in oud if a.get("awesome")]
            stores = []
            for st in S.STORES:
                try:
                    stores += S.haal_store(st, DATA, os.environ.get(st["id"].upper() + "_DIR"))
                except Exception as e:
                    fouten.append(f"{st['naam']}: {e}")
                    for a in oud:  # vorige gegevens van deze store behouden
                        for s in a["stores"]:
                            if s["id"] == st["id"]:
                                stores.append({**a, "store": st["id"], "compose": s["compose"], "pagina": s["pagina"], "categorie": s["categorie"]})
            apps = S.samenvoegen(awesome, stores)
            if apps:
                with self.slot:
                    self.apps = {a["id"]: a for a in apps}
                    self.bijgewerkt = time.time()
                    self.fouten = fouten
                    schrijf("catalogus.json", {"apps": apps, "bijgewerkt": self.bijgewerkt, "fouten": fouten, "versie": VERSIE})
                    ids = lambda lijst: {s["id"] for a in lijst for s in a["stores"]}
                    self.bijhouden(ids(apps) - ids(oud) if oud else set())
            else:
                self.fouten = fouten
            for f in fouten:
                print("Bron mislukt:", f)
            print(f"Catalogus: {len(self.apps)} apps")
        finally:
            self.bezig_bronnen = False

    def klok(self):
        while True:
            if time.time() - self.bijgewerkt > VERVERS or not self.apps or self.verouderd:
                self.verouderd = False
                try:
                    self.ververs()
                except Exception as e:
                    print("Verversen mislukt:", e)
            try:
                if self.apps:
                    self.meet_sterren()
                self.auto_backup()
            except Exception as e:
                print("Back-up mislukt:", e)
            time.sleep(3600 if self.apps else 120)

    # ---------- back-up ----------
    def maak_backup(self):
        """Bewaart uitleg en markeringen, zonder API-sleutel. Geeft de bestandsnaam, of niets als er niets te bewaren is."""
        with self.slot:
            if not self.teksten and not self.merken:
                return ""
            inhoud = {"appdeck": VERSIE, "tijd": time.time(), "teksten": self.teksten, "merken": self.merken, "gezien": self.gezien,
                      "kosten": self.kosten, "instellingen": {k: self.inst[k] for k in ("budget", "goedgekeurd")}}
            m = backupmap()
            m.mkdir(parents=True, exist_ok=True)
            basis = time.strftime("appdeck-%Y%m%d-%H%M%S")
            naam, n = basis + ".json", 2
            while (m / naam).exists():
                naam, n = f"{basis}-{n}.json", n + 1
            schrijf(str((m / naam).resolve()), inhoud)
            for oud in backups()[BACKUP_BEWAAR:]:
                oud.unlink(missing_ok=True)
            return naam

    def auto_backup(self):
        b = backups()
        if not b or time.time() - b[0].stat().st_mtime > 24 * 3600:
            self.maak_backup()

    def herstel(self, data):
        """Voegt een back-up toe aan wat er is; er wordt niets gewist. Geeft een foutmelding of het aantal teksten."""
        if not isinstance(data, dict) or not isinstance(data.get("teksten"), dict) or not isinstance(data.get("merken", {}), dict):
            return "Dit is geen back-up van Appdeck.", 0
        teksten = {}
        for k, t in data["teksten"].items():
            if isinstance(t, dict) and isinstance(t.get("wat"), str) and isinstance(t.get("functies"), list):
                teksten[k] = {**{v: t[v] for v in TEKSTVELDEN if isinstance(t.get(v), str)},
                              "functies": [f for f in t["functies"] if isinstance(f, str)][:5]}
        merken = {k: [m for m in MERKEN if m in v] for k, v in data.get("merken", {}).items() if isinstance(v, list)}
        merken = {k: v for k, v in merken.items() if v}
        if not teksten and not merken:
            return "De back-up bevat niets om terug te zetten.", 0
        with self.slot:
            if self.taak["bezig"]:
                return "Wacht tot de lopende taak klaar is, of stop hem eerst.", 0
            self.maak_backup()  # eerst de huidige stand bewaren
            self.teksten.update(teksten)
            self.merken.update(merken)
            gezien, kosten, inst = (data.get(k) if isinstance(data.get(k), dict) else {} for k in ("gezien", "kosten", "instellingen"))
            for k, v in gezien.items():
                if isinstance(v, (int, float)):
                    self.gezien[k] = min(v, self.gezien.get(k, v))
            if isinstance(kosten.get("totaal"), (int, float)) and isinstance(kosten.get("aanroepen"), int) and kosten["totaal"] > self.kosten["totaal"]:
                self.kosten.update(totaal=kosten["totaal"], aanroepen=kosten["aanroepen"])
            if inst.get("goedgekeurd") is True:
                self.inst["goedgekeurd"] = True
            for naam, waarde in (("teksten", self.teksten), ("merken", self.merken), ("gezien", self.gezien),
                                 ("kosten", self.kosten), ("instellingen", self.inst)):
                schrijf(naam + ".json", waarde)
            self.bijhouden()
        return "", len(teksten)

    # ---------- weergave ----------
    def kaart(self, a):
        k = self.tkey(a)
        t = self.teksten.get(k)
        return {"id": a["id"], "naam": a["naam"], "logo": a["logo"], "kort": (t or {}).get("kort") or a["en"],
                "nl": bool(t), "cats": a["categorieen"], "sterren": a["sterren"], "bijgewerkt": a["bijgewerkt"],
                "status": S.status(a), "stores": [s["id"] for s in a["stores"]], "docker": a["docker"],
                "alts": alternatieven(a, t), "en": a["en"], "merk": self.merken.get(k, []),
                "nieuw": time.time() - self.gezien.get(k, 0) < NIEUW_DAGEN * 86400,
                "versie": a.get("versie", ""), "vdatum": a.get("versie_datum", ""), "commits": a.get("commits", 0),
                "groei": a["sterren"] - self.basis[k] if a["sterren"] and k in self.basis else 0,
                "beeld": (a.get("screenshots") or [""])[0]}

    def lijst(self):
        with self.slot:
            return [{**self.kaart(a), "zoek": self.zoektekst(a)} for a in self.apps.values()]

    def zoektekst(self, a):
        t = self.teksten.get(self.tkey(a)) or {}
        delen = [a["naam"], a["en"], a.get("lang", ""), a.get("nl", ""), *a["categorieen"], *a.get("tags", []), *alternatieven(a, t),
                 *(t.get(v, "") for v in ("kort", "wat", "voor", "letop")), *t.get("functies", [])]
        return plat(" ".join(delen))

    def merk(self, app_id, merk, aan):
        with self.slot:
            a = self.apps.get(app_id)
            if not a or merk not in MERKEN:
                return None
            k = self.tkey(a)
            huidig = [m for m in MERKEN if (aan if m == merk else m in self.merken.get(k, []))]
            if huidig:
                self.merken[k] = huidig
            else:
                self.merken.pop(k, None)
            schrijf("merken.json", self.merken)
            return huidig

    def gerelateerd(self, a, aantal=6):
        """Apps met dezelfde vervangen dienst, onderwerpen of categorie."""
        def kenmerken(b):
            return ({x.lower() for x in alternatieven(b, self.teksten.get(self.tkey(b)))}, set(b.get("tags", [])),
                    set(b["categorieen"]) - {"Overig"})

        with self.slot:
            eigen = kenmerken(a)
            scores = []
            for b in self.apps.values():
                if b["id"] != a["id"]:
                    punten = sum(w * len(x & y) for w, x, y in zip((5, 3, 1), eigen, kenmerken(b)))
                    if punten:
                        scores.append((-punten, -b["sterren"], b["naam"].lower(), b["id"], b))
            return [self.kaart(x[-1]) for x in sorted(scores)[:aantal]]

    def extra(self, a):
        """Screenshots en compose uit het GitHub-project, een week bewaard."""
        repo = S.github_repo(a["bron"])
        leeg = {"screenshots": [], "compose": "", "herkomst": "", "readme": ""}
        if not repo:
            return leeg
        naam = "readme/" + hashlib.sha1(repo.lower().encode()).hexdigest() + ".json"
        (DATA / "readme").mkdir(parents=True, exist_ok=True)
        c = lees(naam, None)
        if c and time.time() - c["tijd"] < 7 * 86400:
            return c
        try:
            md = S.haal_readme(repo)
            compose, herkomst = S.compose_uit_readme(md), "README van het project"
            if not compose:
                compose, bestand = S.compose_uit_repo(repo)
                herkomst = f"{bestand} in de GitHub-repo" if compose else ""
            c = {"tijd": time.time(), "screenshots": S.screenshots_uit_readme(md, repo), "compose": compose,
                 "herkomst": herkomst, "readme": md[:40_000]}
            schrijf(naam, c)
            return c
        except Exception as e:
            print("GitHub niet bereikt:", repo, e)
            return c or {**leeg, "fout": True}

    def detail(self, a):
        x = self.extra(a)
        composes = []
        for s in a["stores"]:
            naam = next(st["naam"] for st in S.STORES if st["id"] == s["id"])
            try:
                std = S.standaard_compose(s["compose"], re.sub(r"[^a-z0-9_-]", "", a["id"])) if s["id"] == "zimaos" else ""
            except Exception:
                std = ""
            if std and not any(c["label"] == "Standaard" for c in composes):
                composes.append({"label": "Standaard", "herkomst": f"{naam}-store, zonder ZimaOS-velden", "inhoud": std,
                                 "waarschuwingen": S.waarschuwingen(std)})
            herkomst = ("Opgebouwd uit de gegevens van LinuxServer.io, alleen de verplichte instellingen. Vul de paden in."
                        if s["id"] == "linuxserver" else f"Origineel uit de {naam}-store")
            composes.append({"label": naam, "herkomst": herkomst, "inhoud": s["compose"],
                             "waarschuwingen": S.waarschuwingen(s["compose"]), "pagina": s["pagina"]})
        if x["compose"]:
            composes.append({"label": "Project", "herkomst": f"Uit de {x['herkomst']}. Controleer paden en wachtwoorden.",
                             "inhoud": x["compose"], "waarschuwingen": S.waarschuwingen(x["compose"])})
        repo = S.github_repo(a["bron"])
        return {**self.kaart(a), "tekst": self.teksten.get(self.tkey(a)), "storetekst": a["nl"], "en_lang": a["lang"],
                "website": a["website"], "bron": a["bron"], "github": f"https://github.com/{repo}" if repo else "",
                "licenties": a["licenties"], "versie": a["versie"], "versie_datum": a["versie_datum"],
                "screenshots": a["screenshots"] or x["screenshots"], "composes": composes,
                "github_fout": bool(x.get("fout")), "gerelateerd": self.gerelateerd(a)}

    # ---------- uitleg ----------
    def zonder_tekst(self):
        with self.slot:
            kandidaten = [a for a in self.apps.values() if self.tkey(a) not in self.teksten]
        return sorted(kandidaten, key=lambda a: (-a["sterren"], not a["stores"], a["naam"].lower()))

    def gewijzigd(self):
        """Apps waarvan de omschrijving is veranderd sinds de uitleg is gemaakt."""
        with self.slot:
            return [a for a in self.apps.values()
                    if (t := self.teksten.get(self.tkey(a))) and t.get("bronhash", bronhash(a)) != bronhash(a)]

    def hervat(self):
        """Gaat na een herstart verder met een onderbroken taak, binnen hetzelfde budget."""
        with self.slot:
            oud = lees("taak.json", None)
            if not oud or not self.api_sleutel() or not self.apps:
                return
            open_ = {self.tkey(a): a for a in self.zonder_tekst() + self.gewijzigd()}
            werk = [open_[k] for k in oud.get("open", []) if k in open_]
            if not werk:
                (DATA / "taak.json").unlink(missing_ok=True)
                return
            self.taak = {"bezig": True, "soort": oud["soort"], "klaar": oud["totaal"] - len(werk), "totaal": oud["totaal"],
                         "kosten": oud["kosten"], "melding": "Hervat na herstart.", "fouten": oud["fouten"], "ids": []}
        print(f"Taak hervat: nog {len(werk)} apps")
        threading.Thread(target=self.werk, args=(werk,), daemon=True).start()

    def bewaar_taak(self, rest):
        if self.taak.get("soort") in ("test", "alles", "updates"):
            schrijf("taak.json", {**{k: self.taak[k] for k in ("soort", "totaal", "kosten", "fouten")}, "open": [self.tkey(a) for a in rest]})

    def start(self, soort, app_id=None):
        with self.slot:
            if self.taak["bezig"]:
                return "Er loopt al een taak."
            if not self.api_sleutel():
                return "Vul eerst je API-sleutel in bij Instellingen."
            if soort == "een":
                a = self.apps.get(app_id)
                if not a:
                    return "App niet gevonden."
                werk = [a]
            elif soort == "test":
                met_github = [a for a in self.zonder_tekst() if S.github_repo(a["bron"])]
                werk = met_github[:TEST_AANTAL]
            elif soort in ("alles", "updates"):
                if not self.inst["goedgekeurd"]:
                    return "Keur eerst de test met 10 apps goed."
                werk = self.zonder_tekst() + (self.gewijzigd() if soort == "updates" else [])
            else:
                return "Onbekende taak."
            if not werk:
                return "Er is niets bij te werken." if soort == "updates" else "Alle apps hebben al uitleg."
            self.stoppen.clear()
            self.taak = {"bezig": True, "soort": soort, "klaar": 0, "totaal": len(werk), "kosten": 0.0, "melding": "", "fouten": 0,
                         "ids": [a["id"] for a in werk] if soort in ("een", "test") else []}
            self.bewaar_taak(werk)
        threading.Thread(target=self.werk, args=(werk,), daemon=True).start()
        return ""

    def werk(self, werk, verzoek=ai._verzoek):
        reeks = 0
        try:
            for nr, a in enumerate(werk):
                if self.stoppen.is_set():
                    self.taak["melding"] = "Gestopt."
                    break
                # marge voor een ruime aanroep, zodat het budget niet wordt overschreden
                if self.taak["kosten"] + 0.003 > self.inst["budget"]:
                    self.taak["melding"] = f"Budget van ${self.inst['budget']:.2f} per keer bereikt."
                    break
                try:
                    x = self.extra(a)
                    omschrijving = " ".join(filter(None, [a["en"], a["lang"]]))
                    resultaat, prijs, fout = ai.uitleg(self.api_sleutel(), a["naam"], omschrijving, x["readme"], verzoek)
                except ai.Stop as e:
                    self.taak["melding"] = str(e)
                    break
                except Exception as e:
                    resultaat, prijs, fout = None, 0.0, str(e)
                with self.slot:
                    self.taak["klaar"] += 1
                    self.taak["kosten"] += prijs
                    if prijs:
                        self.kosten["totaal"] += prijs
                        self.kosten["aanroepen"] += 1
                        schrijf("kosten.json", self.kosten)
                    if resultaat:
                        self.teksten[self.tkey(a)] = {**resultaat, "datum": time.strftime("%Y-%m-%d"), "model": ai.MODEL, "bronhash": bronhash(a)}
                        schrijf("teksten.json", self.teksten)
                        reeks = 0
                    else:
                        self.taak["fouten"] += 1
                        reeks += 1
                        print("Uitleg mislukt:", a["naam"], fout)
                        self.taak["melding"] = f"{a['naam']}: {fout}"
                    self.bewaar_taak(werk[nr + 1:])
                if reeks >= 5:
                    self.taak["melding"] = f"Gestopt na 5 fouten op rij. Laatste: {fout}"
                    break
            else:
                if not self.taak["fouten"]:
                    self.taak["melding"] = "Klaar."
        finally:
            (DATA / "taak.json").unlink(missing_ok=True)  # na een harde herstart blijft het bestand staan
            if self.taak.get("kosten") and self.taak.get("soort") in ("test", "alles", "updates"):
                try:
                    self.maak_backup()  # net betaalde teksten meteen veiligstellen
                except Exception as e:
                    print("Back-up mislukt:", e)
            self.taak["bezig"] = False

    def overzicht(self):
        with self.slot:
            n = len(self.apps)
            met = sum(1 for a in self.apps.values() if self.tkey(a) in self.teksten)
            gem = self.kosten["totaal"] / self.kosten["aanroepen"] if self.kosten["aanroepen"] else None
            k = self.api_sleutel()
            gew = len(self.gewijzigd())
            return {"versie": VERSIE, "apps": n, "met_uitleg": met, "bijgewerkt": self.bijgewerkt, "fouten": self.fouten,
                    "bezig_bronnen": self.bezig_bronnen, "sleutel": ("…" + k[-4:]) if k else "",
                    "budget": self.inst["budget"], "goedgekeurd": self.inst["goedgekeurd"], "kosten": self.kosten,
                    "per_app": gem, "schatting_rest": gem * (n - met) if gem else None, "taak": self.taak,
                    "updates": {"zonder": n - met, "gewijzigd": gew, "schatting": gem * (n - met + gew) if gem else None},
                    "groei_sinds": self.groei_sinds, "model": ai.MODEL, "opslag": os.access(DATA, os.W_OK) if DATA.exists() else False}


GIDS = None
GEHEIM = b""
mislukt = {}


def geheim():
    g = lees("sessiegeheim.json", None)
    if not g:
        g = secrets.token_hex(32)
        schrijf("sessiegeheim.json", g)
    # een ander wachtwoord maakt oude sessies ongeldig
    return hashlib.sha256(f"{g}\0{GEBRUIKER}\0{WACHTWOORD}".encode()).digest()


def maak_token():
    verloopt = str(int(time.time()) + SESSIE)
    return verloopt + "." + hmac.new(GEHEIM, verloopt.encode(), "sha256").hexdigest()


def geldig(token):
    verloopt, _, teken = (token or "").partition(".")
    if not verloopt.isdigit() or int(verloopt) < time.time():
        return False
    return hmac.compare_digest(teken.encode(), hmac.new(GEHEIM, verloopt.encode(), "sha256").hexdigest().encode())


class H(BaseHTTPRequestHandler):
    server_version = "Appdeck"
    sys_version = ""
    timeout = 30

    def log_message(self, *a):
        pass

    def stuur(self, code, body, soort="application/json; charset=utf-8", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        gz = len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", "") and not soort.startswith("image/p")
        if gz:
            body = gzip.compress(body, 5)
        self.send_response(code)
        koppen = {"Content-Type": soort, "Content-Length": str(len(body)), "X-Content-Type-Options": "nosniff",
                  "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache",
                  "Content-Security-Policy": "default-src 'self'; img-src 'self' https: http: data:; script-src 'self'; style-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
                  **({"Content-Encoding": "gzip"} if gz else {}), **(extra or {})}
        for k, v in koppen.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def ingelogd(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
            return geldig(c["appdeck_sessie"].value) if "appdeck_sessie" in c else False
        except Exception:
            return False

    def koek(self, waarde, duur):
        veilig = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        return {"Set-Cookie": f"appdeck_sessie={waarde}; Path=/; HttpOnly; SameSite=Strict; Max-Age={duur}{veilig}"}

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        p = urlparse(self.path).path
        if p.startswith("/api/"):
            if p == "/api/versie":
                return self.stuur(200, {"versie": VERSIE})
            if not self.ingelogd():
                return self.stuur(401, {"fout": "Niet ingelogd"})
            if p == "/api/apps":
                return self.stuur(200, {"apps": GIDS.lijst(), "overzicht": GIDS.overzicht()})
            if p == "/api/status":
                return self.stuur(200, GIDS.overzicht())
            if p == "/api/backups":
                return self.stuur(200, {"backups": [{"naam": f.name, "tijd": f.stat().st_mtime, "grootte": f.stat().st_size} for f in backups()]})
            if p.startswith("/api/backup/"):
                f = next((f for f in backups() if f.name == p[len("/api/backup/"):]), None)
                if not f:
                    return self.stuur(404, {"fout": "Back-up niet gevonden"})
                return self.stuur(200, f.read_bytes(), extra={"Content-Disposition": f'attachment; filename="{f.name}"'})
            if p.startswith("/api/app/"):
                a = GIDS.apps.get(p[len("/api/app/"):])
                return self.stuur(200, GIDS.detail(a)) if a else self.stuur(404, {"fout": "App niet gevonden"})
            return self.stuur(404, {"fout": "Onbekend"})
        f = (PUBLIC / ("index.html" if p == "/" else p.lstrip("/"))).resolve()
        if f.parent != PUBLIC or not f.is_file():
            return self.stuur(404, {"fout": "Niet gevonden"})
        soort = {".js": "text/javascript; charset=utf-8", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml",
                 ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8"}.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self.stuur(200, f.read_bytes(), soort)

    def do_POST(self):
        p = urlparse(self.path).path
        # eigen kop verplicht: andere websites kunnen die niet meesturen
        if self.headers.get("X-Appdeck") != "1":
            return self.stuur(403, {"fout": "Verzoek geweigerd"})
        # alleen een ingelogde gebruiker mag een groot bestand (back-up) sturen
        limiet = 20_000_000 if p == "/api/herstel" and self.ingelogd() else 10_000
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= limiet:
                raise ValueError
            body = json.loads(self.rfile.read(n) or b"{}")
            assert isinstance(body, dict)
        except Exception:
            return self.stuur(400, {"fout": "Ongeldig verzoek"})
        if p == "/api/login":
            ip = self.client_address[0]
            aantal, laatst = mislukt.get(ip, (0, 0))
            if time.time() - laatst > 600:
                aantal = 0
            if aantal >= 8:
                return self.stuur(429, {"fout": "Te veel mislukte pogingen. Probeer het over 10 minuten opnieuw."})
            goed_u = hmac.compare_digest(str(body.get("gebruiker", "")).encode(), GEBRUIKER.encode())
            goed_w = hmac.compare_digest(str(body.get("wachtwoord", "")).encode(), WACHTWOORD.encode())
            if not (goed_u and goed_w):
                mislukt[ip] = (aantal + 1, time.time())
                return self.stuur(401, {"fout": "Onjuiste gebruikersnaam of wachtwoord"})
            mislukt.pop(ip, None)
            return self.stuur(200, {"ok": True}, extra=self.koek(maak_token(), SESSIE))
        if p == "/api/logout":
            return self.stuur(200, {"ok": True}, extra=self.koek("", 0))
        if not self.ingelogd():
            return self.stuur(401, {"fout": "Niet ingelogd"})
        if p == "/api/instellingen":
            with GIDS.slot:
                if "sleutel" in body:
                    k = str(body["sleutel"]).strip()
                    if k and not re.match(r"sk-ant-[\w-]{10,300}$", k):
                        return self.stuur(400, {"fout": "Dit lijkt geen Claude API-sleutel (begint met sk-ant-)."})
                    GIDS.inst["sleutel"] = k
                if "budget" in body:
                    try:
                        b = float(str(body["budget"]).replace(",", "."))
                        assert 0.01 <= b <= 100
                    except Exception:
                        return self.stuur(400, {"fout": "Kies een budget tussen 0,01 en 100 dollar."})
                    GIDS.inst["budget"] = round(b, 2)
                if "goedgekeurd" in body:
                    GIDS.inst["goedgekeurd"] = body["goedgekeurd"] is True
                schrijf("instellingen.json", GIDS.inst)
            return self.stuur(200, GIDS.overzicht())
        if p == "/api/backup":
            naam = GIDS.maak_backup()
            return self.stuur(200, {"naam": naam}) if naam else self.stuur(409, {"fout": "Er is nog niets om te bewaren."})
        if p == "/api/herstel":
            data = body.get("data")
            if "naam" in body:
                f = next((f for f in backups() if f.name == body["naam"]), None)
                if not f:
                    return self.stuur(404, {"fout": "Back-up niet gevonden"})
                data = lees(str(f.resolve()), None)
            fout, aantal = GIDS.herstel(data)
            return self.stuur(409, {"fout": fout}) if fout else self.stuur(200, {"teksten": aantal})
        if p == "/api/merk":
            m = GIDS.merk(str(body.get("id", "")), str(body.get("merk", "")), body.get("aan") is True)
            return self.stuur(400, {"fout": "Onbekende app of markering"}) if m is None else self.stuur(200, {"merk": m})
        if p == "/api/uitleg":
            fout = GIDS.start(str(body.get("soort", "")), str(body.get("id", "")))
            return self.stuur(409, {"fout": fout}) if fout else self.stuur(200, GIDS.overzicht())
        if p == "/api/stop":
            GIDS.stoppen.set()
            return self.stuur(200, GIDS.overzicht())
        if p == "/api/ververs":
            threading.Thread(target=GIDS.ververs, daemon=True).start()
            return self.stuur(200, {"ok": True})
        return self.stuur(404, {"fout": "Onbekend"})


def main():
    global GIDS, GEHEIM
    if not GEBRUIKER or not WACHTWOORD:
        raise SystemExit("Stel APPDECK_USER en APPDECK_PASSWORD in.")
    GIDS = Gids()
    GEHEIM = geheim()
    GIDS.hervat()
    threading.Thread(target=GIDS.klok, daemon=True).start()
    poort = int(os.environ.get("PORT", "5750"))
    print(f"Appdeck {VERSIE} op poort {poort}")
    ThreadingHTTPServer(("0.0.0.0", poort), H).serve_forever()


if __name__ == "__main__":
    main()
