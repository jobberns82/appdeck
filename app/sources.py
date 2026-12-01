"""Bronnen ophalen en samenvoegen. Er worden alleen vaste adressen van GitHub en de LinuxServer-API benaderd."""
import io, json, os, re, tarfile, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import yaml

UA = "Appdeck (+https://github.com/jobberns82/appdeck)"
Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
AWESOME = "awesome-selfhosted/awesome-selfhosted-data"
STORES = [
    {"id": "zimaos", "naam": "ZimaOS", "repo": "IceWhaleTech/CasaOS-AppStore"},
    {"id": "linuxserver", "naam": "LinuxServer", "api": "https://api.linuxserver.io/api/v1/images?include_config=true&include_deprecated=false"},
]
COMPOSE_NAMEN = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")


def http(url, timeout=30, limiet=80_000_000, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limiet + 1)
    if len(data) > limiet:
        raise ValueError("Bestand is te groot")
    return data


def tekst(url, **kw):
    return http(url, **kw).decode("utf-8", "replace")


def sleutel(naam):
    return re.sub(r"[^a-z0-9]", "", str(naam).lower())


def github_repo(url):
    m = re.match(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?].*)?$", str(url or ""))
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def veilig_url(u):
    u = str(u or "").strip()
    return u if re.match(r"https?://[^\s\"'<>]+$", u) else ""


def taal(waarde, *volgorde):
    if isinstance(waarde, str):
        return waarde.strip()
    if isinstance(waarde, dict):
        laag = {str(k).lower(): v for k, v in waarde.items()}
        for t in volgorde or ("en_US",):
            if laag.get(t.lower()):
                return str(laag[t.lower()]).strip()
    return ""


# ---------- awesome-selfhosted ----------
def lees_awesome(bestanden):
    """bestanden: iterable van (naam, bytes) uit de map software/."""
    uit = []
    for naam, data in bestanden:
        try:
            d = yaml.load(data, Loader=Loader)
            if not d.get("name"):
                continue
            rel = d.get("current_release") or {}
            maanden = {str(k): v for k, v in (d.get("commit_history") or {}).items()}
            uit.append({
                "naam": str(d["name"]),
                "en": str(d.get("description") or ""),
                "website": veilig_url(d.get("website_url")),
                "bron": veilig_url(d.get("source_code_url")),
                "licenties": [str(x) for x in d.get("licenses") or []],
                "tags": [str(x) for x in d.get("tags") or []],
                "logo": veilig_url(d.get("icon_url")),
                "sterren": int(d.get("stargazers_count") or 0),
                "bijgewerkt": str(d.get("updated_at") or ""),
                "gearchiveerd": bool(d.get("archived")),
                "versie": str(rel.get("tag") or ""),
                "versie_datum": str(rel.get("published_at") or ""),
                "docker": "Docker" in (d.get("platforms") or []),
                "commits": sum(int(maanden[m] or 0) for m in sorted(maanden)[-3:]),
            })
        except Exception as e:
            print("awesome overgeslagen:", naam, e)
    return uit


def haal_awesome(lokaal=None):
    if lokaal:
        return lees_awesome((p.name, p.read_bytes()) for p in sorted(Path(lokaal, "software").glob("*.yml")))
    ruw = http(f"https://codeload.github.com/{AWESOME}/tar.gz/refs/heads/master", timeout=180)
    items = []
    with tarfile.open(fileobj=io.BytesIO(ruw), mode="r:gz") as tar:
        for m in tar:
            delen = m.name.split("/")
            if m.isfile() and len(delen) == 3 and delen[1] == "software" and m.name.endswith(".yml") and m.size < 200_000:
                items.append((delen[2], tar.extractfile(m).read()))
    return lees_awesome(items)


# ---------- ZimaOS-/CasaOS-stores ----------
def lees_store_app(store, map_, inhoud):
    d = yaml.load(inhoud, Loader=Loader)
    if not isinstance(d, dict) or not isinstance(d.get("services"), dict):
        return None
    x = d.get("x-casaos") or {}
    basis = f"https://raw.githubusercontent.com/{store['repo']}/HEAD/Apps/{urllib.parse.quote(map_)}/"
    shots = x.get("screenshot_link") or []
    if isinstance(shots, str):
        shots = [shots]
    return {
        "store": store["id"],
        "naam": taal(x.get("title"), "en_US", "custom") or map_,
        "en": taal(x.get("tagline"), "en_US") or taal(x.get("description"), "en_US")[:400],
        "lang": taal(x.get("description"), "en_US")[:4000],
        "nl": taal(x.get("description"), "nl_NL")[:2000],
        "categorie": str(x.get("category") or ""),
        "logo": veilig_url(x.get("icon")) or basis + "icon.png",
        "screenshots": [u for u in (veilig_url(s) for s in shots) if u][:8],
        "website": veilig_url(x.get("website")),
        "bron": veilig_url(x.get("repo")),
        "compose": inhoud[:100_000],
        "pagina": f"https://github.com/{store['repo']}/tree/HEAD/Apps/{urllib.parse.quote(map_)}",
    }


# ---------- LinuxServer ----------
def lsio_compose(naam, config):
    """Zet de gegevens van LinuxServer om naar compose. Alle waarden komen uit hun API."""
    dienst = {"image": f"lscr.io/linuxserver/{naam}:latest", "container_name": naam}

    def vul(sleutel, waarde):
        if waarde:
            dienst[sleutel] = waarde

    def lijst(k):
        return [x for x in (config.get(k) or []) if isinstance(x, dict)]

    def nodig(k):
        return [x for x in lijst(k) if not x.get("optional")]

    if config.get("privileged"):
        dienst["privileged"] = True
    vul("network_mode", str(config.get("networking") or ""))
    for k in ("hostname", "mac_address"):
        v = config.get(k)
        if isinstance(v, dict) and not v.get("optional"):
            vul(k, str(v.get(k) or ""))
    vul("cap_add", [str(x.get("cap_add")) for x in nodig("caps") if x.get("cap_add")])
    vul("security_opt", [str(x.get("compose_var")) for x in nodig("security_opt") if x.get("compose_var")])
    vul("environment", [f"{x['name']}={x.get('value', '')}" for x in nodig("env_vars") if x.get("name")])
    vul("volumes", [f"{x['host_path']}:{x['path']}" for x in nodig("volumes") if x.get("path") and x.get("host_path")])
    vul("ports", [f"{x['external']}:{x['internal']}" for x in nodig("ports") if x.get("external") and x.get("internal")])
    vul("devices", [f"{x['host_path']}:{x['path']}" for x in nodig("devices") if x.get("path") and x.get("host_path")])
    for x in nodig("custom"):
        k = str(x.get("name_compose") or "")
        if re.fullmatch(r"[a-z_]{2,30}", k) and k not in dienst:
            vul(k, x.get("value"))
    dienst["restart"] = "unless-stopped"
    return yaml.safe_dump({"services": {naam: dienst}}, sort_keys=False, allow_unicode=True, width=1000)


def lees_lsio(data):
    uit = []
    for i in data["data"]["repositories"]["linuxserver"]:
        try:
            naam = str(i.get("name") or "")
            config = i.get("config")
            if i.get("deprecated") or not isinstance(config, dict) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", naam):
                continue
            project, docker = veilig_url(i.get("project_url")), veilig_url(i.get("github_url"))
            uit.append({"store": "linuxserver", "naam": naam[:1].upper() + naam[1:], "en": str(i.get("description") or "").strip()[:400],
                        "lang": "", "nl": "", "categorie": str(i.get("category") or "").split(",")[0],
                        "logo": veilig_url(i.get("project_logo")), "screenshots": [], "website": project,
                        "bron": project if github_repo(project) else docker, "compose": lsio_compose(naam, config),
                        "pagina": docker})
        except Exception as e:
            print("LinuxServer-image ongeldig:", i.get("name"), e)
    if not uit:
        raise ValueError("Geen apps gevonden")
    return uit


def haal_store(store, cachemap, lokaal=None):
    """Haalt alleen de compose-bestanden op; ongewijzigde komen uit de cache (op git-sha)."""
    if store.get("api"):
        ruw = Path(lokaal, "images.json").read_bytes() if lokaal else http(store["api"], timeout=60, limiet=20_000_000)
        return lees_lsio(json.loads(ruw))
    if lokaal:
        paden = [(p.parent.name, p.read_text("utf-8", "replace")) for p in sorted(Path(lokaal, "Apps").glob("*/docker-compose.y*ml"))]
    else:
        boom = json.loads(http(f"https://api.github.com/repos/{store['repo']}/git/trees/HEAD?recursive=1",
                               headers={"Accept": "application/vnd.github+json"}, timeout=60))
        doelen = [(e["path"], e["sha"]) for e in boom.get("tree", [])
                  if re.match(r"Apps/[^/]+/(docker-compose|compose)\.ya?ml$", e.get("path", ""))]
        if not doelen:
            raise ValueError("Geen apps gevonden")
        cache = Path(cachemap, "store", store["id"])
        cache.mkdir(parents=True, exist_ok=True)

        def een(doel):
            pad, sha = doel
            f = cache / (re.sub(r"[^a-f0-9]", "", sha) + ".yml")
            try:
                if not f.exists():
                    f.write_bytes(http(f"https://raw.githubusercontent.com/{store['repo']}/HEAD/{urllib.parse.quote(pad)}", limiet=500_000))
                return pad.split("/")[1], f.read_text("utf-8", "replace")
            except Exception as e:
                print("store overgeslagen:", pad, e)
                return None

        with ThreadPoolExecutor(8) as pool:
            paden = [r for r in pool.map(een, doelen) if r]
    uit = []
    for map_, inhoud in paden:
        try:
            app = lees_store_app(store, map_, inhoud)
            if app:
                uit.append(app)
        except Exception as e:
            print("store-app ongeldig:", map_, e)
    return uit


# ---------- categorieen ----------
GROEPEN = [
    ("Foto's", r"photo"),
    ("Video en muziek", r"media|streaming|video(?! surveillance)|audio"),
    ("Documenten en boeken", r"document|e-book|archiving|office"),
    ("Notities en kennis", r"note|wiki|knowledge|bookmark|pastebin|feed reader"),
    ("Bestanden en back-up", r"file transfer|backup|synchroni"),
    ("Planning en taken", r"task|calendar|booking|project management|time tracking|polls|conference|groupware|resource planning|travel"),
    ("Communicatie", r"communication|social|ticketing"),
    ("Netwerk en beveiliging", r"network|dns|proxy|vpn|remote access|password|identity|authentication|url shortener"),
    ("Beheer en monitoring", r"monitoring|dashboard|self-hosting|database|analytics|web server"),
    ("Slim huis en automatisering", r"internet of things|automation|surveillance|\bhome\b"),
    ("AI", r"genai|artificial|\bai\b"),
    ("Geld en winkel", r"money|budget|commerce|finance|inventory|crm|customer|human resources|manufacturing|agriculture"),
    ("Websites en blogs", r"blog|content management|static site|search engine"),
    ("Ontwikkelen", r"software development|developer"),
    ("Vrije tijd", r"games|recipe|health|genealogy|maps|learning"),
]
STORE_CAT = {"Media": "Video en muziek", "Productivity": "Planning en taken", "AI": "AI", "Networking": "Netwerk en beveiliging",
             "Developer": "Ontwikkelen", "Home": "Slim huis en automatisering", "Finance": "Geld en winkel", "Social": "Communicatie"}


def categorieen(tags, store_cats):
    uit = []
    for t in tags:
        for naam, patroon in GROEPEN:
            if re.search(patroon, t, re.I):
                if naam not in uit:
                    uit.append(naam)
                break
    if not uit:
        for c in store_cats:
            naam = STORE_CAT.get(c) or next((n for n, p in GROEPEN if re.search(p, c, re.I)), "")
            if naam and naam not in uit:
                uit.append(naam)
    return uit or ["Overig"]


# ---------- samenvoegen ----------
def samenvoegen(awesome, stores):
    apps, op_repo, op_naam = [], {}, {}

    def registreer(a):
        apps.append(a)
        r = github_repo(a["bron"]).lower()
        if r:
            op_repo.setdefault(r, a)
        op_naam.setdefault(sleutel(a["naam"]), a)

    for w in awesome:
        registreer({**w, "stores": [], "screenshots": [], "nl": "", "lang": "", "awesome": True})
    for s in stores:
        r = github_repo(s["bron"]).lower()
        a = op_naam.get(sleutel(s["naam"]))
        if not a and r and r in op_repo:
            # alleen koppelen op repo als de naam erop lijkt (een repo kan meerdere apps bevatten)
            k, n = sleutel(op_repo[r]["naam"]), sleutel(s["naam"])
            if k in n or n in k:
                a = op_repo[r]
        if not a:
            a = {"naam": s["naam"], "en": s["en"], "website": s["website"], "bron": s["bron"], "licenties": [], "tags": [],
                 "logo": s["logo"], "sterren": 0, "bijgewerkt": "", "gearchiveerd": False, "versie": "", "versie_datum": "",
                 "docker": True, "stores": [], "screenshots": [], "nl": "", "lang": "", "awesome": False}
            registreer(a)
        a["stores"].append({"id": s["store"], "compose": s["compose"], "pagina": s["pagina"], "categorie": s["categorie"]})
        if s["store"] == "linuxserver":
            # alleen aanvullen: naam, bron en omschrijving blijven, zodat bestaande uitleg geldig blijft
            a["logo"] = a["logo"] or s["logo"]
            continue
        a["screenshots"] = a["screenshots"] or s["screenshots"]
        a["nl"] = a["nl"] or s["nl"]
        a["lang"] = a["lang"] or s["lang"]
        a["bron"] = a["bron"] or s["bron"]
        a["website"] = a["website"] or s["website"]
        a["logo"] = a["logo"] or s["logo"]
    gezien = set()
    for a in apps:
        basis = re.sub(r"[^a-z0-9]+", "-", a["naam"].lower()).strip("-") or "app"
        i, n = basis, 2
        while i in gezien:
            i, n = f"{basis}-{n}", n + 1
        gezien.add(i)
        a["id"] = i
        a["categorieen"] = categorieen(a["tags"], [s["categorie"] for s in a["stores"]])
    return apps


# ---------- README: screenshots en compose ----------
def haal_readme(repo):
    for naam in ("README.md", "readme.md", "Readme.md", "README.rst"):
        try:
            return tekst(f"https://raw.githubusercontent.com/{repo}/HEAD/{naam}", limiet=1_500_000, timeout=15)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    return ""


BADGE = re.compile(r"shields\.io|badge|\.svg($|\?)|logo|icon|banner|sponsor|avatar|donat|buymeacoffee|ko-fi|opencollective|star-history|contrib\.rocks|/workflows/|actions/|codecov|weblate|crowdin|paypal|patreon|app-?store|google-?play|f-droid|trendshift|repobeats|header", re.I)


def screenshots_uit_readme(md, repo):
    kandidaten = [(m.start(), m.group(2), m.group(1)) for m in re.finditer(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)", md)]
    for m in re.finditer(r"<img\b[^>]*>", md, re.I):
        tag = m.group(0)
        src = re.search(r"\bsrc\s*=\s*[\"']([^\"']+)", tag, re.I)
        breed = re.search(r"\bwidth\s*=\s*[\"']?(\d+)(?![\d%])", tag, re.I)
        if src and not (breed and int(breed.group(1)) < 200):
            alt = re.search(r"\balt\s*=\s*[\"']([^\"']*)", tag, re.I)
            kandidaten.append((m.start(), src.group(1), alt.group(1) if alt else ""))
    uit = []
    for _, u, alt in sorted(kandidaten):
        if BADGE.search(u) or BADGE.search(alt):
            continue
        if u.startswith("//"):
            u = "https:" + u
        elif not re.match(r"[a-z]+:", u, re.I):
            u = f"https://raw.githubusercontent.com/{repo}/HEAD/" + u.lstrip("./")
        u = re.sub(r"^https://github\.com/([^/]+/[^/]+)/(?:blob|raw)/", r"https://raw.githubusercontent.com/\1/", u)
        zeker = re.search(r"\.(png|jpe?g|webp|gif)($|\?)", u, re.I) or "user-attachments/assets" in u
        if zeker and veilig_url(u) and u.startswith("https://") and u not in uit:
            uit.append(u)
    return uit[:6]


def is_compose(blok):
    try:
        d = yaml.load(blok, Loader=Loader)
    except Exception:
        return False
    s = d.get("services") if isinstance(d, dict) else None
    return isinstance(s, dict) and any(isinstance(v, dict) and ("image" in v or "build" in v) for v in s.values())


def compose_uit_readme(md):
    for m in re.finditer(r"^([ \t]*)(```|~~~)[ \t]*(?:ya?ml|docker-compose|compose)?[^\n]*\n(.*?)^[ \t]*\2", md, re.M | re.S | re.I):
        inspring, blok = len(m.group(1)), m.group(3)
        if inspring:
            blok = "\n".join(r[inspring:] if r[:inspring].isspace() else r for r in blok.split("\n"))
        if "services:" in blok and is_compose(blok):
            return blok.strip() + "\n"
    return ""


def compose_uit_repo(repo):
    for naam in COMPOSE_NAMEN:
        try:
            t = tekst(f"https://raw.githubusercontent.com/{repo}/HEAD/{naam}", limiet=100_000, timeout=10)
        except Exception:
            continue
        if is_compose(t):
            return t, naam
    return "", ""


def standaard_compose(inhoud, app_id):
    """Store-compose zonder ZimaOS-velden en met gewone waarden voor de ZimaOS-variabelen."""
    d = yaml.load(inhoud, Loader=Loader)
    d.pop("x-casaos", None)
    for s in (d.get("services") or {}).values():
        if isinstance(s, dict):
            s.pop("x-casaos", None)
    t = yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=1000)
    for var, waarde in (("AppID", app_id), ("PUID", "1000"), ("PGID", "1000"), ("TZ", "Europe/Amsterdam")):
        t = re.sub(r"(?<!\$)\$(\{%s\}|%s(?![A-Za-z0-9_]))" % (var, var), waarde, t)
    return t


def waarschuwingen(inhoud):
    try:
        d = yaml.load(inhoud, Loader=Loader)
        diensten = d.get("services") or {}
    except Exception:
        return ["Deze compose kon niet automatisch worden nagekeken."]
    uit = []

    def meld(t):
        if t not in uit:
            uit.append(t)

    for s in diensten.values():
        if not isinstance(s, dict):
            continue
        if s.get("privileged"):
            meld("Draait met privileged: de container heeft vrijwel volledige toegang tot je server.")
        if s.get("network_mode") == "host":
            meld("Gebruikt het netwerk van de server zelf (network_mode: host).")
        if s.get("pid") == "host":
            meld("Kan de processen van de server zien (pid: host).")
        if s.get("cap_add"):
            meld("Vraagt extra systeemrechten (cap_add).")
        if s.get("devices"):
            meld("Gebruikt apparaten van de server (devices).")
        for v in s.get("volumes") or []:
            bron = v.get("source") if isinstance(v, dict) else str(v).split(":")[0]
            bron = str(bron or "")
            if "docker.sock" in bron:
                meld("Heeft toegang tot Docker (docker.sock): daarmee kan de app je hele server beheren.")
            elif bron in ("/", "/etc", "/root", "/home", "/DATA", "/var"):
                meld(f"Koppelt een hele systeemmap: {bron}")
    return uit


def status(a, vandaag=None):
    if a.get("gearchiveerd"):
        return "gearchiveerd"
    try:
        dagen = ((vandaag or date.today()) - date.fromisoformat(a["bijgewerkt"][:10])).days
    except Exception:
        return "onbekend"
    return "actief" if dagen <= 183 else "rustig" if dagen <= 365 else "stil"
