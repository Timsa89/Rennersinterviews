"""Verzamelt dagelijks koppen en links van interviews met wielrenners."""
import datetime as dt, difflib, html, json, os, re, time, unicodedata, urllib.parse, urllib.request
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

REGELS = """Je beoordeelt krantenkoppen. Keur alleen goed (ok=true) als het vrijwel zeker
een interview is met een NU ACTIEVE professionele wegwielrenner of -renster.
Keur af: oud-renners, veldrijden, mountainbike, baan, amateurs, ploegleiders,
uitslagen, nieuws, transfers, voorbeschouwingen en alles waarover je twijfelt.
Antwoord met een JSON-array, voor elke kop een object:
{"i": nummer, "ok": true/false, "renner": "volledige naam", "onderwerp": "max 12 woorden, eigen woorden, Nederlands"}
Koppen:
"""

def beoordeel(data):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY ontbreekt")
    nieuw = sorted((t for t, v in data.items() if "ok" not in v),
                   key=lambda t: data[t]["datum"], reverse=True)
    for start in range(0, min(len(nieuw), 1200), 80):
        deel = nieuw[start:start + 80]
        tekst = REGELS + "\n".join(f"{i}. {t}" for i, t in enumerate(deel))
        body = {"contents": [{"parts": [{"text": tekst}]}],
                "generationConfig": {"responseMimeType": "application/json"}}
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                uit = json.load(r)["candidates"][0]["content"]["parts"]
            for o in json.loads("".join(p.get("text", "") for p in uit)):
                i = o.get("i")
                if isinstance(i, int) and 0 <= i < len(deel):
                    data[deel[i]].update(ok=o.get("ok") is True, renner=str(o.get("renner") or ""),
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

def lijst(bestand):
    if not Path(bestand).exists():
        return {}
    regels = Path(bestand).read_text(encoding="utf-8-sig").splitlines()
    return {sleutel(n): n.strip() for n in regels if n.strip()}

def match(naam, namen):
    k = sleutel(naam)
    if k in namen:
        return namen[k]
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
<title>Wielerinterviews</title><style>
:root{--bg:#f4f3ef;--kaart:#fff;--tekst:#17201b;--zacht:#667069;--accent:#c2410c;color-scheme:light}
@media(prefers-color-scheme:dark){:root{--bg:#111412;--kaart:#1c211e;--tekst:#eef1ee;--zacht:#9aa49d;--accent:#fb923c;color-scheme:dark}}
body{margin:0;background:var(--bg);color:var(--tekst);font:17px/1.5 system-ui,sans-serif}
main{max-width:680px;margin:auto;padding:20px 16px}h1{margin:0;font-size:28px}
input{width:100%;box-sizing:border-box;margin:16px 0;padding:14px;font-size:16px;border:0;border-radius:12px;background:var(--kaart);color:var(--tekst)}
article{background:var(--kaart);border-radius:14px;padding:18px;margin-bottom:14px}
h2{margin:0 0 6px;font-size:21px}p{margin:0 0 10px}small{color:var(--zacht)}a{color:var(--accent);font-weight:600}
nav{display:flex;gap:8px;margin-top:16px}button{flex:1;padding:12px 6px;border:0;border-radius:12px;background:var(--kaart);color:var(--tekst);font:600 14px system-ui}button.aan{background:var(--accent);color:var(--bg)}
</style><main><h1>Wielerinterviews</h1><small>INFO</small>
<nav><button data-t="mannen">Mannen WT &amp; PT</button><button data-t="vrouwen">Vrouwen WT &amp; PT</button><button data-t="overige">Overige</button></nav>
<input id="z" type="search" placeholder="Zoek renner, onderwerp of taal">KAARTEN</main>
<script>let tab="mannen";const knoppen=document.querySelectorAll("button");
function toon(){knoppen.forEach(b=>b.className=b.dataset.t===tab?"aan":"");
document.querySelectorAll("article").forEach(a=>a.hidden=a.dataset.tab!==tab||!a.textContent.toLowerCase().includes(z.value.toLowerCase()))}
knoppen.forEach(b=>b.onclick=()=>{tab=b.dataset.t;toon()});z.oninput=toon;toon()</script></html>"""

def kaart(g):
    v, e = g["v"], html.escape
    meer = "".join(f' · <a href="{e(m["url"])}">{e(s)}</a>' for s, m in g["meer"][:4])
    return (f'<article data-tab="{g["tab"]}"><h2>{e(g["renner"])}</h2><p>{e(v["onderwerp"])}</p>'
            f'<small>{g["dag"]:%d-%m-%Y} · {e(v["taal"])}</small><br>'
            f'<a href="{e(v["url"])}">{e(g["site"])}</a>{" · Ook:" + meer if meer else ""}</article>')

def main():
    pad = Path("data.json")
    data = json.loads(pad.read_text(encoding="utf-8")) if pad.exists() else {}
    gelukt = 0
    vandaag = dt.date.today()
    oud = (vandaag - dt.timedelta(days=60)).isoformat()
    if any(v["datum"] < oud for v in data.values()):
        periodes = ["when:3d"]
    else:
        periodes = [f"after:{vandaag - dt.timedelta(days=30*(m+1))} before:{vandaag - dt.timedelta(days=30*m - 1)}"
                    for m in range(12)]
    for periode in periodes:
        for regel in EDITIES.splitlines():
            taal, hl, gl, ceid, zoek = regel.split("|")
            for q in zoek.split(";"):
                url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
                    {"q": f"{q} {periode}", "hl": hl, "gl": gl, "ceid": f"{gl}:{ceid}"})
                try:
                    for it in ET.fromstring(haal(url)).findall(".//item"):
                        titel, link = it.findtext("title", ""), it.findtext("link", "")
                        if link.startswith("https://"):
                            datum = parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()
                            data.setdefault(titel, {"url": link, "datum": datum, "taal": taal})
                    gelukt += 1
                except Exception as e:
                    print(taal, "mislukt:", e)
                time.sleep(2)
    if not gelukt:
        raise SystemExit("Geen enkele zoekopdracht lukte")
    grens = (dt.date.today() - dt.timedelta(days=365)).isoformat()
    data = {t: v for t, v in data.items() if v["datum"] >= grens}
    beoordeel(data)
    pad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    namen = {"mannen": lijst("mannen.txt"), "vrouwen": lijst("vrouwen.txt")}
    print("Namen:", {t: len(n) for t, n in namen.items()})
    groepen = groepeer(data, namen)
    Path("site").mkdir(exist_ok=True)
    info = f"Bijgewerkt {dt.date.today():%d-%m-%Y} · {len(groepen)} interviews"
    open_ = sum("ok" not in v for v in data.values())
    if open_:
        info += f" · nog {open_} koppen te controleren"
    if not all(namen.values()):
        info += " · LET OP: mannen.txt of vrouwen.txt ontbreekt"
    Path("site/index.html").write_text(
        PAGINA.replace("INFO", info).replace("KAARTEN", "".join(map(kaart, groepen))), encoding="utf-8")

if __name__ == "__main__":
    main()
