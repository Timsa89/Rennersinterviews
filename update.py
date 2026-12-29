"""Verzamelt dagelijks koppen en links van interviews met wielrenners."""
import datetime as dt, difflib, html, json, os, re, time, unicodedata, urllib.error, urllib.parse, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

# taal|hl|gl|ceid|zoekopdrachten gescheiden door ;
EDITIES = """Nederlands|nl|NL|nl|interview wielrenner;interview wielrenster
Vlaams|nl|BE|nl|interview renner koers
Frans|fr|FR|fr|interview cycliste;entretien coureur cyclisme;cycliste professionnel confie
Italiaans|it|IT|it|intervista ciclismo
Spaans|es|ES|es|entrevista ciclista
Spaans (Colombia)|es-419|CO|es-419|entrevista ciclista
Portugees|pt-PT|PT|pt-150|entrevista ciclismo
Braziliaans|pt-BR|BR|pt-419|entrevista ciclista estrada
Engels|en-GB|GB|en|interview cyclist;interview WorldTour
Engels (VS)|en-US|US|en|interview "pro cyclist"
Duits|de|DE|de|Interview Radprofi;Interview Radsport
Deens|da|DK|da|interview cykelrytter
Noors|no|NO|no|intervju syklist
Zweeds|sv|SE|sv|intervju cyklist
Pools|pl|PL|pl|wywiad kolarz
Tsjechisch|cs|CZ|cs|rozhovor cyklista
Sloveens|sl|SI|sl|intervju kolesar
Japans|ja|JP|ja|インタビュー ロードレース 選手
Chinees|zh-CN|CN|zh-Hans|公路自行车 车手 专访"""

def haal(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wielerinterviews/1.0 (persoonlijk gebruik)"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.read()

def norm(s):
    s = unicodedata.normalize("NFKD", s.casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", s))

MODEL = "gemini-3.5-flash-lite"

REGELS = """Je beoordeelt krantenkoppen. Keur alleen goed (ok=true) als de kop wijst op een
ECHT INTERVIEW of diepgaand portret: een apart, uitgebreid gesprek met een NU ACTIEVE
professionele wegwielrenner of -renster over bijvoorbeeld zijn of haar loopbaan, leven,
ambities of seizoen. Signalen: 'interview' of 'exclusief' in welke taal ook, een
persoonlijk citaat dat niet over één koers gaat, een vraaggesprek of portretrubriek.
Keur ALTIJD af: reacties en quotes vlak na of voor een koers of etappe, persconferenties,
nieuwsberichten (transfer, contract, blessure, programma, uitslag), korte uitspraken die
uit een ander medium of podcast zijn overgenomen, oud-renners, ploegleiders, veldrijden,
mountainbike, baan en amateurs. Bij twijfel: afkeuren.
Een citaat tussen aanhalingstekens van de renner zelf is een STERK signaal voor een interview:
keur dan goed, ook zonder het woord interview, tenzij het duidelijk een reactie op een koers,
etappe of actueel nieuws is. Dit gaat voor op 'bij twijfel afkeuren'.
UITZONDERING voor koppen met [V]: deze site publiceert vooral eigen interviews. Keur ze goed
als een actieve wegrenner centraal staat, ook zonder citaat of het woord interview. Keur ook dan
uitslagen, koersverslagen, materiaal, ploegleiders, oud-renners en veldrijden af.
Staat er een inleiding bij, beoordeel dan vooral daarop: vertelt de renner zelf in een
vraaggesprek, dan is het een interview, ook als de kop op nieuws lijkt.
Staan er 'mogelijke renners' bij en gaat het om een van hen, neem dan die naam letterlijk over.
Verzin nooit een voornaam: weet je niet zeker wie het is, geef dan alleen de achternaam.
Bij PAGINAGEGEVENS: meerdere vraagregels of veel citaten van de renner zelf wijzen op een
interview, ook als de kop over iets anders gaat (privéleven, vrienden, transfer).
Zet ook "weg": true als het om een nu actieve professionele WEGrenner gaat, anders false.
Antwoord met een JSON-array, voor elke kop een object:
{"i": nummer, "ok": true/false, "renner": "volledige naam", "onderwerp": "max 12 woorden, eigen woorden, Nederlands"}
Koppen:
"""

def vertrouwd(titel):
    """Sites met vooral eigen interviews; aanvullen kan in vertrouwd.txt."""
    sites = ["bici.pro"] + list(lijst("vertrouwd.txt").values())
    bron = titel.rsplit(" - ", 1)[-1].casefold()
    return any(x.casefold() in bron for x in sites)

def citaat(titel):
    return bool(re.search(r'["“”„«»「」]|(^|\s)[\'‘].{8,}[\'’](\s|[,.:;]|$)', titel.rsplit(" - ", 1)[0]))

def schoon(tekst):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", tekst or "")).split())

def lees_feeds(data):
    """Leest de eigen RSS/Atom-feed van elke site uit de lijsten."""
    regels = SITES.splitlines()
    if Path("bronnen.txt").exists():
        regels += Path("bronnen.txt").read_text(encoding="utf-8-sig").splitlines()
    bekend = {norm(t.rsplit(" - ", 1)[0]): t for t in data}
    grens = (dt.date.today() - dt.timedelta(days=92)).isoformat()
    gehad = set()
    for r in regels:
        if not r.strip():
            continue
        adres, _, taal = r.strip().partition(" ")
        domein = re.sub(r"^(https?://)?(www\.)?", "", adres).rstrip("/")
        if domein in gehad:
            continue
        gehad.add(domein)
        basis = adres if adres.startswith("http") else "https://" + adres
        try:
            pagina = haal(basis).decode("utf-8", "replace")
            links = [t for t in re.findall(r"<link\b[^>]*>", pagina) if re.search(r"(rss|atom)\+xml", t)]
            href = next((m[1] for t in links if "comment" not in t.lower()
                         and (m := re.search(r'href=["\']([^"\']+)', t))), None)
            feed = "https://www.indeleiderstrui.nl/feed/syndication.xml" if domein.startswith("indeleiderstrui") else urllib.parse.urljoin(basis, html.unescape(href) if href else basis.rstrip("/") + "/feed/")
            items = [e for e in ET.fromstring(haal(feed).strip()).iter() if e.tag.split("}")[-1] in ("item", "entry")]
        except Exception as e:
            print("Geen feed:", domein, e)
            continue
        for it in items:
            v = {}
            for k in it:
                naam = k.tag.split("}")[-1]
                v[naam] = v.get(naam) or (k.text or "").strip() or k.get("href", "")
            kop, link = schoon(v.get("title")), v.get("link", "")
            ruw = v.get("pubDate") or v.get("published") or v.get("updated") or v.get("date") or ""
            try:
                datum = (dt.date.fromisoformat(ruw[:10]) if ruw[:4].isdigit()
                         else parsedate_to_datetime(ruw).date()).isoformat()
            except Exception:
                continue
            if not kop or not link.startswith("http") or datum < grens:
                continue
            titel = bekend.setdefault(norm(kop), f"{kop} - {domein}")
            d = data.setdefault(titel, {"url": link, "datum": datum, "taal": taal.strip() or taal_van(domein)})
            if not d.get("ok") and "news.google." in d["url"]:
                d["url"] = link
                d.pop("p", None)
                d["ok"] = False
            if not d.get("feed"):
                d["feed"] = True
                d["intro"] = schoon(v.get("description") or v.get("summary"))[:250]
                if not d.get("ok"):
                    d.pop("regels", None)  # opnieuw beoordelen, nu met inleiding
        print("Feed:", domein, len(items))

def alle_namen():
    return {**lijst("mannen.txt"), **lijst("vrouwen.txt")}

def gedekt(naam, woorden, namen):
    """Staat deze naam echt in de tekst? Een voornaam alleen is niet genoeg."""
    delen = sleutel(naam).split()
    raak = [d for d in delen if d in woorden]
    if len(raak) >= 2:
        return True
    return any(len(d) >= 3 and sum(d in r.split() for r in namen) <= 3 for d in raak)

def tekstwoorden(titel, v):
    return set(sleutel(titel.rsplit(" - ", 1)[0] + " " + v.get("intro", "")).split())

def opties(titel, v):
    namen, woorden = alle_namen(), tekstwoorden(titel, v)
    passend = [n for r, n in namen.items() if gedekt(r, woorden, namen)]
    return sorted(passend, key=lambda n: -len(woorden & set(sleutel(n).split())))[:8]

def in_lijst(naam):
    return any(match(naam, lijst(b)) for b in ("mannen.txt", "vrouwen.txt")) if naam else False

def paginasignalen(url):
    """Kijkt of een pagina de opbouw van een interview heeft. Bewaart geen tekst."""
    if "news.google." in url:
        return None
    try:
        delen = urllib.parse.urlsplit(url)
        regels = urllib.robotparser.RobotFileParser()
        try:
            regels.parse(haal(f"{delen.scheme}://{delen.netloc}/robots.txt").decode("utf-8", "replace").splitlines())
            if not regels.can_fetch("wielerinterviews", url):
                return None
        except urllib.error.HTTPError as e:
            if e.code != 404:
                return None
        bron = haal(url).decode("utf-8", "replace")
    except Exception as e:
        print("Pagina niet gelezen:", url, e)
        return None
    bron = re.sub(r"(?is)<(script|style|nav|footer|aside)\b.*?</\1>", " ", bron)
    m = re.search(r"(?is)<article\b.*</article>", bron)
    blokken = [schoon(b) for _, b in re.findall(r"(?is)<(p|h2|h3|h4)\b[^>]*>(.*?)</\1>", m[0] if m else bron)]
    blokken = [b for b in blokken if b]
    vragen = sum(b.endswith(("?", "？")) for b in blokken)
    citaten = sum(b.count("«") + b.count("“") + b.count("„") + b.count('"') // 2 for b in blokken)
    kopje = any(len(b) < 90 and re.match(r"(?i)(interview|intervista|entrevista|entretien)\b", b) for b in blokken)
    return {"vragen": vragen, "citaten": citaten, "kopje": kopje, "begin": " ".join(blokken)[:600]}

OVERZICHTEN = ["https://www.indeleiderstrui.nl/idl-producties"]

def regels_uit(bestand):
    p = Path(bestand)
    return [r.strip() for r in p.read_text(encoding="utf-8-sig").splitlines() if r.strip()] if p.exists() else []

def lees_overzichten(data):
    """Overzichtspagina's met eigen interviews, plus losse links uit toevoegen.txt."""
    bekend = {v["url"] for v in data.values()}
    links = []
    for pagina in OVERZICHTEN + regels_uit("overzichten.txt"):
        try:
            bron = haal(pagina).decode("utf-8", "replace")
            gevonden = [urllib.parse.urljoin(pagina, html.unescape(m)) for m in
                        re.findall(r'(?is)<h[23]\b[^>]*>\s*<a\b[^>]*href=["\']([^"\']+)', bron)]
            print("Overzicht:", pagina, len(gevonden), "links")
            links += [u for u in gevonden if "/veldrijden/" not in u]
        except Exception as e:
            print("Overzicht mislukt:", pagina, e)
    for url in dict.fromkeys(links + regels_uit("toevoegen.txt")):
        if url in bekend or not url.startswith("http"):
            continue
        try:
            bron = haal(url).decode("utf-8", "replace")
        except Exception as e:
            print("Artikel niet gelezen:", url, e)
            continue
        meta = {}
        for tag in re.findall(r"(?i)<meta\b[^>]*>", bron):
            a = dict(re.findall(r'([\w:-]+)\s*=\s*"([^"]*)"', tag))
            meta.setdefault(a.get("property") or a.get("name") or "", a.get("content", ""))
        h = re.search(r"(?is)<h1\b[^>]*>(.*?)</h1>", bron)
        kop = schoon(h[1] if h else meta.get("og:title", ""))
        if not kop:
            continue
        domein = re.sub(r"^www\.", "", urllib.parse.urlsplit(url).netloc)
        datum = meta.get("article:published_time", "")[:10] or dt.date.today().isoformat()
        titel = f"{kop} - {domein}"
        v = data.setdefault(titel, {"url": url, "datum": datum, "taal": taal_van(domein)})
        v.update(url=url, intro=schoon(meta.get("og:description", ""))[:250])
        if not v.get("ok"):
            v.pop("regels", None)
            v.pop("p", None)

def beoordeel(data):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY ontbreekt")
    nieuw = sorted((t for t in kandidaten(data) if data[t].get("regels") != 3 or (data[t].get("ok") is False and not data[t].get("p") and "news.google." not in data[t]["url"]) or (data[t].get("ok") and not data[t].get("n") and not gedekt(data[t].get("renner", ""), tekstwoorden(t, data[t]), alle_namen())) or (data[t].get("ok") and not data[t].get("k") and not in_lijst(data[t].get("renner", ""))) or (vertrouwd(t) and not data[t].get("soepel")) or (data[t].get("ok") is False and citaat(t) and not data[t].get("q"))),
                   key=lambda t: (vertrouwd(t), data[t]["datum"]), reverse=True)
    gelezen = []
    for start in range(0, min(len(nieuw), 3000), 50):
        deel = nieuw[start:start + 50]
        paginas = {}
        for t in deel:
            if len(gelezen) < 300:
                p = paginasignalen(data[t]["url"])
                if p:
                    paginas[t] = p
                    gelezen.append(t)
                    time.sleep(1)
        extra = "".join(f"\n{i}: vraagregels={p['vragen']}, citaten={p['citaten']}, begin: {p['begin']}"
                        for i, t in enumerate(deel) if (p := paginas.get(t)))
        tekst = REGELS + "\n".join(f"{i}. {'[V] ' if vertrouwd(t) else ''}{t}{' || inleiding: ' + data[t]['intro'] if data[t].get('intro') else ''}{' || mogelijke renners: ' + '; '.join(opties(t, data[t])) if opties(t, data[t]) else ''}" for i, t in enumerate(deel))
        if extra:
            tekst += "\nPAGINAGEGEVENS per nummer (beoordeel vooral hierop):" + extra
        body = {"contents": [{"parts": [{"text": tekst}]}],
                "generationConfig": {"responseMimeType": "application/json"}}
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            for poging in range(5):
                try:
                    with urllib.request.urlopen(req, timeout=180) as r:
                        uit = json.load(r)["candidates"][0]["content"]["parts"]
                    break
                except urllib.error.HTTPError as e:
                    if e.code not in (429, 500, 503) or poging == 4:
                        raise
                    print("AI even niet beschikbaar, nieuwe poging:", e.code)
                    time.sleep(30 * (poging + 1))
            for o in json.loads("".join(p.get("text", "") for p in uit)):
                i = o.get("i")
                if isinstance(i, int) and 0 <= i < len(deel):
                    naam = str(o.get("renner") or "")
                    if naam and not gedekt(naam, tekstwoorden(deel[i], data[deel[i]]) | set(sleutel(paginas.get(deel[i], {}).get("begin", "")).split()), alle_namen()):
                        naam = "Onbekend"
                    o["renner"] = naam
                    data[deel[i]]["n"] = True
                    data[deel[i]].pop("intro", None)
                    data[deel[i]].update(k=True, regels=3, q=True, soepel=vertrouwd(deel[i]), p=True, ok=o.get("ok") is True or (o.get("weg") is True and (q_ := paginas.get(deel[i])) is not None
                                         and (q_["kopje"] or q_["vragen"] >= 4)), renner=str(o.get("renner") or ""),
                                         onderwerp=str(o.get("onderwerp") or ""))
        except Exception as e:
            print("AI-controle mislukt:", e)
            break
        time.sleep(10)

def norm(s):
    s = unicodedata.normalize("NFKD", s.casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", s))

def sleutel(naam):
    return norm(naam.translate(str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "æ": "ae", "ß": "ss"})))

SITES = """indeleiderstrui.nl Nederlands
bici.pro Italiaans
tuttobiciweb.it Italiaans
lest-eclair.fr Frans
directvelo.com Frans
cyclismactu.net Frans
wielerflits.nl Nederlands
sporza.be Vlaams
cyclingnews.com Engels
ciclo21.com Spaans
radsport-news.com Duits"""

def taal_van(domein):
    host = domein.split("/")[0]
    bekend = {"cyclismactu.net": "Frans", "velo-club.net": "Frans", "velofute.com": "Frans",
              "ledauphine.com": "Frans", "radsport-news.com": "Duits", "cyclingpro.net": "Italiaans",
              "bici.pro": "Italiaans", "tuttobiciweb.it": "Italiaans", "ciclo21.com": "Spaans"}
    einden = {"nl": "Nederlands", "be": "Vlaams", "fr": "Frans", "it": "Italiaans", "es": "Spaans",
              "de": "Duits", "dk": "Deens", "no": "Noors", "se": "Zweeds", "pl": "Pools",
              "cz": "Tsjechisch", "si": "Sloveens", "pt": "Portugees", "br": "Braziliaans"}
    return bekend.get(host) or einden.get(host.rsplit(".", 1)[-1], "Engels")

def opdrachten(periodes, weken):
    edities = {r.split("|")[0]: r.split("|") for r in EDITIES.splitlines()}
    for taal, hl, gl, ceid, zoek in edities.values():
        for q in zoek.split(";"):
            for p in periodes:
                yield taal, hl, gl, ceid, f"{q} {p}"
    regels = SITES.splitlines()
    if Path("bronnen.txt").exists():
        regels += Path("bronnen.txt").read_text(encoding="utf-8-sig").splitlines()
    gehad = set()
    for r in regels:
        if not r.strip():
            continue
        adres, _, taal = r.strip().partition(" ")
        domein = re.sub(r"^(https?://)?(www\.)?", "", adres).rstrip("/")
        if domein in gehad:
            continue
        gehad.add(domein)
        taal = taal.strip() or taal_van(domein)
        if taal not in edities:
            taal = "Engels"
        _, hl, gl, ceid, _ = edities[taal]
        for p in weken:
            yield taal, hl, gl, ceid, f"site:{domein} {p}"

fouten_op_rij = 0

def haal_nieuws(url):
    global fouten_op_rij
    if fouten_op_rij >= 5:
        raise RuntimeError("overgeslagen: Google Nieuws blokkeert tijdelijk")
    for wacht in (60, 180, None):
        try:
            uit = haal(url)
            fouten_op_rij = 0
            return uit
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or wacht is None:
                fouten_op_rij += 1
                raise
            time.sleep(wacht)

# alleen koppen met een renner of een interviewwoord gaan naar de AI
WOORDEN = ("interview intervista entrevista entretien intervju wywiad rozhovor confie confida exclusie exclusi "
           "gesprek esclusiv raconta インタビュー 专访").split()

def kandidaten(data):
    namen = {d for b in ("mannen.txt", "vrouwen.txt") for n in lijst(b) for d in n.split() if len(d) >= 4}
    return [t for t in data
            if vertrouwd(t) or "news.google." not in data[t]["url"] or namen & set(sleutel(t.rsplit(" - ", 1)[0] + " " + data[t].get("intro", "")).split()) or any(w in t.casefold() for w in WOORDEN)]

def lijst(bestand):
    if not Path(bestand).exists():
        return {}
    regels = Path(bestand).read_text(encoding="utf-8-sig").splitlines()
    return {sleutel(n): n.strip() for n in regels if n.strip() and not n.strip().startswith("#")}

def teams(bestand):
    uit = []
    if Path(bestand).exists():
        for r in Path(bestand).read_text(encoding="utf-8-sig").splitlines():
            r = r.strip()
            if r.startswith("#"):
                uit.append([r.lstrip("# "), []])
            elif r:
                if not uit:
                    uit.append(["Zonder team", []])
                uit[-1][1].append(r)
    return uit

def match(naam, namen):
    k = sleutel(naam)
    if k in namen:
        return namen[k]
    if len(k.split()) == 1:
        passend = [n for r, n in namen.items() if k in r.split()]
        return passend[0] if len(passend) == 1 else None
    delen = set(k.split())
    for r, n in namen.items():
        d = set(r.split())
        if min(len(d), len(delen)) > 1 and (d <= delen or delen <= d):
            return n
    dicht = difflib.get_close_matches(k, namen, 1, 0.88)
    return namen[dicht[0]] if dicht else None

def site(titel):
    return titel.rsplit(" - ", 1)[-1]

def groepeer(data, namen):
    """Zelfde renner binnen 4 dagen = waarschijnlijk hetzelfde interview."""
    weg = set()
    if Path("uitsluiten.txt").exists():
        weg = {norm(n) for n in Path("uitsluiten.txt").read_text(encoding="utf-8").splitlines()}
    groepen = []
    for titel, v in sorted(data.items(), key=lambda x: x[1]["datum"], reverse=True):
        renner, tab = v.get("renner", ""), "overige"
        for regel in lijst("correcties.txt").values():
            stuk, _, juist = regel.partition("=")
            if juist and stuk.strip().casefold() in titel.casefold():
                renner = juist.strip()
        k = sleutel(renner)
        # eerst exact in beide lijsten, pas daarna bij benadering
        hit = next(((t, n[k]) for t, n in namen.items() if k in n), None) or next(
            ((t, m) for t, n in namen.items() if k and (m := match(renner, n))), None)
        if hit:
            tab, renner = hit
        naam = norm(renner or "")
        if not v.get("ok") or not naam or naam in weg:
            continue
        dag = dt.date.fromisoformat(v["datum"])
        for g in groepen:
            if g["naam"] == naam and (g["dag"] - dag).days <= 4:
                g["meer"].append((site(titel), v))
                break
        else:
            groepen.append({"naam": naam, "renner": renner, "dag": dag, "v": v, "site": site(titel), "meer": [], "tab": tab})
    return groepen

PAGINA = """<!doctype html><html lang="nl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wielerinterviews</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;700;800&display=swap" rel="stylesheet">
<style>
:root{--bg:#f5f6f8;--kaart:#fff;--tekst:#0b1220;--zacht:#667085;--lijn:#e4e7ec;--accent:#4f46e5;--tint:#4f46e514;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--bg:#090b10;--kaart:#12161f;--tekst:#eef2f7;--zacht:#8b95a7;--lijn:#222a37;--accent:#a5b4fc;--tint:#a5b4fc1c;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tekst);font:13px/1.45 Inter,system-ui,sans-serif}
header{position:sticky;top:0;z-index:5;background:color-mix(in srgb,var(--bg) 82%,transparent);backdrop-filter:blur(16px);border-bottom:1px solid var(--lijn)}
header>div{max-width:1280px;margin:auto;padding:10px 16px;display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
main{max-width:1280px;margin:auto;padding:12px 16px}
h1{margin:0;font-size:17px;font-weight:800;letter-spacing:-.02em}small{color:var(--zacht);font-size:11px}
nav,#weergave{display:flex;gap:2px;padding:3px;background:var(--lijn);border-radius:10px}
#weergave{width:max-content;margin-bottom:10px}
button{border:0;border-radius:8px;padding:6px 12px;background:none;color:var(--zacht);font:600 12px Inter,system-ui,sans-serif;cursor:pointer}
button.aan{background:var(--kaart);color:var(--tekst);box-shadow:0 1px 3px #0002}button span{margin-left:6px;opacity:.6}
input{flex:1;min-width:180px;padding:8px 12px;font:inherit;border:1px solid var(--lijn);border-radius:10px;background:var(--kaart);color:var(--tekst)}
section{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,280px),1fr));gap:8px;margin-bottom:14px}
h3{grid-column:1/-1;margin:0;font-size:11px;text-transform:uppercase;letter-spacing:.1em;color:var(--zacht)}
article{position:relative;display:flex;flex-direction:column;background:var(--kaart);border:1px solid var(--lijn);border-radius:12px;padding:10px 12px}
article:hover{border-color:var(--accent)}h2{margin:0;font-size:14px}p{margin:2px 0 8px}article p{flex:1}
.meta{display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.meta a{font-size:11px;font-weight:600;color:var(--accent);text-decoration:none;padding:2px 8px;border-radius:99px;background:var(--tint)}
.meta a:not(.hoofd){position:relative;z-index:1}.hoofd::after{content:"";position:absolute;inset:0}.meta small{margin-left:auto}
#teamlijst{display:grid;grid-template-columns:240px 1fr;gap:12px;align-items:start}
aside{position:sticky;top:110px;max-height:calc(100vh - 125px);overflow:auto;display:flex;flex-direction:column;gap:2px}
aside button{display:flex;justify-content:space-between;gap:8px;text-align:left;color:var(--tekst);font-weight:500}
aside button.aan{background:var(--tint);color:var(--accent);box-shadow:none;font-weight:700}
.paneel{background:var(--kaart);border:1px solid var(--lijn);border-radius:14px;overflow:hidden}
.kop{padding:10px 14px;font-weight:800;font-size:15px;border-bottom:1px solid var(--lijn)}
.rij{display:grid;grid-template-columns:170px 1fr;gap:12px;padding:8px 14px;border-bottom:1px solid var(--lijn)}
.rij b{font-weight:700}.rij a{display:grid;grid-template-columns:80px 1fr auto;gap:10px;padding:3px 8px;margin-bottom:3px;border-radius:7px;background:var(--tint);color:var(--tekst);text-decoration:none}
.rij a i{font-style:normal;font-weight:700;color:var(--accent)}.rij a small{text-align:right}
.leegte{color:var(--zacht)}.leegte b{font-weight:400}
@media(max-width:700px){#teamlijst{grid-template-columns:1fr}aside{position:static;flex-direction:row;overflow-x:auto}aside button{flex:none}
.rij{grid-template-columns:1fr;gap:4px}.rij a{grid-template-columns:1fr auto}.rij a span{grid-column:1/-1;grid-row:2}}
[hidden]{display:none!important}
</style>
<header><div><h1>Wielerinterviews</h1><small>INFO</small>
<nav><button data-t="mannen">Mannen WT &amp; PT<span></span></button><button data-t="vrouwen">Vrouwen WT &amp; PT<span></span></button><button data-t="overige">Overige<span></span></button></nav>
<input id="z" type="search" placeholder="Zoek renner, onderwerp of site"></div></header>
<main><div id="weergave"><button>Op datum</button><button>Per team</button></div>KAARTEN<div id="teamlijst" hidden></div><p id="leeg" hidden>Geen interviews gevonden.</p></main>
<script>let tab="mannen";const k=document.querySelectorAll("nav button"),kaarten=document.querySelectorAll("article");
k.forEach(b=>{b.lastChild.textContent=[...kaarten].filter(a=>a.dataset.tab===b.dataset.t).length;b.onclick=()=>{tab=b.dataset.t;toon()}});
function toon(){k.forEach(b=>b.className=b.dataset.t===tab?"aan":"");
kaarten.forEach(a=>a.hidden=a.dataset.tab!==tab||!a.textContent.toLowerCase().includes(z.value.toLowerCase()));
document.querySelectorAll("section").forEach(s=>s.hidden=!s.querySelector("article:not([hidden])"));
leeg.hidden=!!document.querySelector("article:not([hidden])")}
z.oninput=toon;toon()</script>
<script>
const TEAMS=__TEAMS__,gekozen={};let perTeam=false;
const vorm=n=>n.toLowerCase().replace(/ø/g,"o").replace(/ł/g,"l").replace(/æ/g,"ae").replace(/ß/g,"ss").normalize("NFKD").replace(/[\\u0300-\\u036f]/g,"").split(/[^a-z0-9]+/).filter(Boolean).sort().join(" ");
const el=(t,tekst,c)=>{const e=document.createElement(t);if(tekst)e.textContent=tekst;if(c)e.className=c;return e};
const basis=toon;
toon=function(){basis();const kan=tab!=="overige",aan=kan&&perTeam;weergave.hidden=!kan;teamlijst.hidden=!aan;
[...weergave.children].forEach((b,i)=>b.className=(i===1)===perTeam?"aan":"");
if(!aan)return;document.querySelectorAll("section").forEach(s=>s.hidden=true);leeg.hidden=true;
const q=z.value.toLowerCase(),abc=(a,b)=>a.localeCompare(b,"nl",{sensitivity:"base"});
const per={};kaarten.forEach(a=>{if(a.dataset.tab===tab)(per[vorm(a.querySelector("h2").textContent)]??=[]).push(a)});
const lijst=TEAMS[tab].filter(([t,r])=>(t+" "+r.join(" ")).toLowerCase().includes(q)).sort((a,b)=>abc(a[0],b[0]));
const oud=teamlijst.querySelector("aside"),positie=oud?oud.scrollTop:0;teamlijst.textContent="";
if(!lijst.length){teamlijst.append(el("p",TEAMS[tab].length?"Niets gevonden.":"Voeg teamkoppen toe aan je .txt-bestand."));return}
const [team,renners]=lijst.find(x=>x[0]===gekozen[tab])||lijst[0];
const zij=el("aside"),paneel=el("div",null,"paneel");
for(const [t,r] of lijst){const b=el("button",t,t===team?"aan":"");b.append(el("small",r.filter(x=>per[vorm(x)]).length+"/"+r.length));
b.onclick=()=>{gekozen[tab]=t;toon()};zij.append(b)}
paneel.append(el("div",team,"kop"));
const hele=team.toLowerCase().includes(q);
for(const r of renners.filter(r=>hele||r.toLowerCase().includes(q)).sort(abc)){const rij=el("div",null,per[vorm(r)]?"rij":"rij leegte");rij.append(el("b",r));const vak=el("div");
for(const a of per[vorm(r)]||[]){const bron=a.querySelector(".hoofd"),l=el("a");l.href=bron.href;
l.append(el("i",a.closest("section").querySelector("h3").textContent),el("span",a.querySelector("p").textContent),el("small",bron.textContent));vak.append(l)}
if(!vak.children.length)vak.textContent="Nog geen interview";rij.append(vak);paneel.append(rij)}
teamlijst.append(zij,paneel);zij.scrollTop=positie};
[...weergave.children].forEach((b,i)=>b.onclick=()=>{perTeam=i===1;toon()});z.oninput=toon;toon();
</script>
<style>
.meta .edit{position:relative;z-index:1;flex:none;padding:4px 10px;border:1px solid var(--lijn);border-radius:99px;font-size:12px}
dialog{width:min(92vw,360px);border:0;border-radius:16px;padding:18px;background:var(--kaart);color:var(--tekst)}
dialog select,dialog input{display:block;width:100%;margin:8px 0;padding:12px;font:inherit}dialog button{padding:12px;background:var(--lijn);color:var(--tekst)}
</style>
<dialog><form method="dialog"><b>Corrigeren</b><input name="naam" aria-label="Naam">
<select name="tab"><option value="mannen">Mannen WT &amp; PT</option><option value="vrouwen">Vrouwen WT &amp; PT</option><option value="overige">Overige</option><option value="weg">Verbergen</option></select>
<div style="display:flex;gap:8px"><button value="nee">Annuleren</button><button value="ja">Opslaan</button></div></form></dialog>
<script>
const API="https://api.github.com/repos/__REPO__/contents/correcties.json",dlg=document.querySelector("dialog"),frm=dlg.querySelector("form");
const sleutelVan=a=>a.querySelector(".hoofd").getAttribute("href");let huidig,fix={};
const token=()=>localStorage.getItem("ghtoken");
async function lees(){const h=token()?{Authorization:"Bearer "+token()}:{};
const r=await fetch(API,{headers:h,cache:"no-store"});if(r.status===404)return{data:{}};if(!r.ok)throw new Error(r.status);
const j=await r.json();return{sha:j.sha,data:JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(j.content.replace(/[^A-Za-z0-9+=/]/g,"")),c=>c.charCodeAt(0))))}}
function pas(){kaarten.forEach(a=>{const f=fix[sleutelVan(a)];if(f){a.querySelector("h2").textContent=f.naam;a.dataset.tab=f.tab}});
k.forEach(b=>b.lastChild.textContent=[...kaarten].filter(a=>a.dataset.tab===b.dataset.t).length);toon()}
async function bewaar(id,w){const nu=await lees();nu.data[id]=w;
const bytes=new TextEncoder().encode(JSON.stringify(nu.data,null,1));
const r=await fetch(API,{method:"PUT",headers:{Authorization:"Bearer "+token()},body:JSON.stringify({message:"Correctie",sha:nu.sha,content:btoa(Array.from(bytes,x=>String.fromCharCode(x)).join(""))})});
if(!r.ok)throw new Error(r.status);fix=nu.data;pas()}
if(location.hash==="#bewerk"&&!token()){const t=prompt("Plak je GitHub-token");if(t)localStorage.setItem("ghtoken",t.trim())}
if(token())kaarten.forEach(a=>{const b=document.createElement("button");b.className="edit";b.textContent="Corrigeer";
b.onclick=()=>{huidig=a;frm.naam.value=a.querySelector("h2").textContent;frm.tab.value=a.dataset.tab;dlg.returnValue="";dlg.showModal()};a.querySelector(".meta").append(b)});
dlg.onclose=()=>{if(dlg.returnValue==="ja")bewaar(sleutelVan(huidig),{naam:frm.naam.value.trim(),tab:frm.tab.value}).catch(e=>alert("Opslaan mislukt ("+e.message+"). Controleer je token."))};
lees().then(r=>{fix=r.data;pas()}).catch(e=>console.log(e));
</script></html>"""

def kaart(g):
    v, e = g["v"], html.escape
    meer = "".join(f'<a href="{e(m["url"])}">{e(n)}</a>' for n, m in g["meer"][:4])
    return (f'<article data-tab="{g["tab"]}"><h2>{e(g["renner"])}</h2><p>{e(v["onderwerp"])}</p>'
            f'<div class="meta"><a class="hoofd" href="{e(v["url"])}">{e(g["site"])} ↗</a>{meer}'
            f'<small>{e(v["taal"])}</small></div></article>')

def secties(groepen):
    maanden = "jan feb mrt apr mei jun jul aug sep okt nov dec".split()
    dagen = {}
    for g in groepen:
        dagen.setdefault(g["dag"], []).append(kaart(g))
    return "".join(f'<section><h3>{d.day} {maanden[d.month-1]} {d.year}</h3>{"".join(c)}</section>'
                   for d, c in dagen.items())

def main():
    pad = Path("data.json")
    data = json.loads(pad.read_text(encoding="utf-8")) if pad.exists() else {}
    vandaag = dt.date.today()
    # voortgang van de eerste 3 maanden, bewaard in data.json
    stand = data.pop("_stand", None) or {"start": vandaag.isoformat(), "klaar": []}
    start = dt.date.fromisoformat(stand["start"])
    oud = (vandaag - dt.timedelta(days=92)).isoformat()
    data = {t: v for t, v in data.items() if "ok" in v or v["datum"] >= oud}

    def blok(dagen, aantal):
        return [f"after:{start - dt.timedelta(days=dagen*(i+1))} before:{start - dt.timedelta(days=dagen*i - 1)}"
                for i in range(aantal)]

    klaar = set(stand["klaar"])
    rest = [o for o in opdrachten(blok(30, 3), blok(14, 7)) if f"{o[1]} {o[4]}" not in klaar]
    dagelijks = list(opdrachten(["when:2d"], ["when:2d"]))
    gelukt = 0
    for taal, hl, gl, ceid, q in dagelijks + rest[:120]:
        url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
            {"q": q, "hl": hl, "gl": gl, "ceid": f"{gl}:{ceid}"})
        try:
            for it in ET.fromstring(haal_nieuws(url)).findall(".//item"):
                titel, link = it.findtext("title", ""), it.findtext("link", "")
                if link.startswith("https://"):
                    datum = parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()
                    data.setdefault(titel, {"url": link, "datum": datum, "taal": taal})
            gelukt += 1
            if "when:2d" not in q:
                klaar.add(f"{hl} {q}")
        except Exception as e:
            print(taal, "mislukt:", e)
        time.sleep(6)
    stand["klaar"] = sorted(klaar)
    nog = sum(f"{o[1]} {o[4]}" not in klaar for o in rest)
    print("Gelukt:", gelukt, "| nog op te halen voor de eerste 3 maanden:", nog)
    if not gelukt:
        raise SystemExit("Geen enkele zoekopdracht lukte")
    lees_feeds(data)
    lees_overzichten(data)
    grens = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    data = {t: v for t, v in data.items() if v["datum"] >= grens}
    beoordeel(data)
    pad.write_text(json.dumps({**data, "_stand": stand}, ensure_ascii=False), encoding="utf-8")
    namen = {"mannen": lijst("mannen.txt"), "vrouwen": lijst("vrouwen.txt")}
    print("Namen:", {t: len(n) for t, n in namen.items()})
    groepen = groepeer(data, namen)
    Path("site").mkdir(exist_ok=True)
    info = f"Bijgewerkt {dt.date.today():%d-%m-%Y} · {len(groepen)} interviews"
    open_ = sum(data[t].get("regels") != 3 for t in kandidaten(data))
    if open_:
        info += f" · nog {open_} koppen te controleren"
    if nog:
        info += f" · eerste 3 maanden: nog {nog} zoekopdrachten"
    if not all(namen.values()):
        info += " · LET OP: mannen.txt of vrouwen.txt ontbreekt"
    Path("site/index.html").write_text(
        PAGINA.replace("__TEAMS__", json.dumps({t: teams(t + ".txt") for t in ("mannen", "vrouwen")}, ensure_ascii=False).replace("<", "\\u003c")).replace("__REPO__", os.environ.get("GITHUB_REPOSITORY", "")).replace("INFO", info).replace("KAARTEN", secties(groepen)), encoding="utf-8")

if __name__ == "__main__":
    main()
