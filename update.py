"""Verzamelt dagelijks koppen en links van interviews met wielrenners."""
import datetime as dt, html, json, re, time, unicodedata, urllib.parse, urllib.request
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

def rennerslijst():
    """Namen van wielrenners uit Wikidata, plus eigen namen uit renners.txt."""
    namen = {}
    q = ('SELECT ?n WHERE { ?p wdt:P106 wd:Q2309784; wdt:P569 ?d; rdfs:label ?n. '
         'FILTER(YEAR(?d)>=1983) FILTER(LANG(?n)="en") }')
    try:
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q, "format": "json"})
        for r in json.loads(haal(url))["results"]["bindings"]:
            namen[norm(r["n"]["value"])] = r["n"]["value"]
    except Exception as e:
        print("Wikidata mislukt:", e)
    if Path("renners.txt").exists():
        for n in Path("renners.txt").read_text(encoding="utf-8").splitlines():
            if n.strip():
                namen[norm(n)] = n.strip()
    return namen

def vind(titel, namen):
    w = norm(titel).split()
    gevonden = [namen[k] for n in (4, 3, 2) for i in range(len(w) - n + 1)
                if (k := " ".join(w[i:i + n])) in namen]
    return ", ".join(dict.fromkeys(gevonden))

def main():
    pad = Path("data.json")
    data = json.loads(pad.read_text(encoding="utf-8")) if pad.exists() else {}
    namen = rennerslijst()
    gelukt = 0
    for regel in EDITIES.splitlines():
        taal, hl, gl, ceid, zoek = regel.split("|")
        for q in zoek.split(";"):
            url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
                {"q": q + " when:3d", "hl": hl, "gl": gl, "ceid": f"{gl}:{ceid}"})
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
    grens = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    data = {t: v for t, v in data.items() if v["datum"] >= grens}
    pad.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    rijen = "".join(
        f'<a href="{html.escape(v["url"])}"><b>{html.escape(vind(t, namen) or "Renner onbekend")}</b>'
        f'{html.escape(t)}<br><small>{v["datum"]} · {v["taal"]}</small></a>'
        for t, v in sorted(data.items(), key=lambda x: x[1]["datum"], reverse=True))
    Path("site").mkdir(exist_ok=True)
    Path("site/index.html").write_text(
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Wielerinterviews</title><style>:root{color-scheme:light dark}body{font-family:system-ui;'
        'max-width:600px;margin:auto;padding:16px}a{display:block;padding:12px 0;border-bottom:1px solid #8884;'
        'color:inherit;text-decoration:none}b{display:block}</style>'
        f'<h1>Wielerinterviews</h1><p>Bijgewerkt {dt.date.today()} · {len(data)} artikelen</p>{rijen}',
        encoding="utf-8")

if __name__ == "__main__":
    main()
