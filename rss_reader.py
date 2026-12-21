#!/usr/bin/env python3
"""Radar Regional Chile: lector RSS de portales regionales.

Uso:
  python rss_reader.py update              # descubre feeds y descarga noticias nuevas
  python rss_reader.py export              # genera docs/data.json para la web
  python rss_reader.py guion --dias 7      # borrador de guion: top noticias por region (markdown)
"""
import argparse, csv, hashlib, json, re, sqlite3, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import urljoin

import feedparser, requests

DB, CSV, OUT = "news.db", "portales.csv", "docs/data.json"
UA = {"User-Agent": "RadarRegionalChile/1.0 (lector RSS personal; respeta robots y limites)"}
COMUNES = ["/feed", "/feed/", "/rss", "/rss.xml", "/feed.xml", "/index.xml"]
STOP = set("de la el en y a los las del que por con un una para se al su es lo como mas más sus o este esta tras sobre entre ante".split())


def db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS feeds(url TEXT PRIMARY KEY, feed TEXT, checked REAL, ok INTEGER);
    CREATE TABLE IF NOT EXISTS news(id TEXT PRIMARY KEY, region TEXT, ciudad TEXT, portal TEXT,
        title TEXT, link TEXT, summary TEXT, published TEXT, fetched TEXT);
    CREATE INDEX IF NOT EXISTS ix_pub ON news(published);""")
    return c


def portales():
    with open(CSV, encoding="utf8") as f:
        return list(csv.DictReader(f))


def descubrir(url):
    """Busca el feed en <link rel=alternate> y, si no, en rutas comunes."""
    cand = []
    try:
        r = requests.get(url, headers=UA, timeout=12)
        for m in re.finditer(r"<link[^>]+>", r.text[:200000], re.I):
            t = m.group(0)
            if re.search(r"alternate", t, re.I) and re.search(r"(rss|atom)\+xml", t, re.I):
                h = re.search(r'href=["\']([^"\']+)', t)
                if h:
                    cand.append(urljoin(r.url, unescape(h.group(1))))
        base = r.url.rstrip("/")
    except Exception:
        base = url.rstrip("/")
    cand += [base + p for p in COMUNES]
    for c in dict.fromkeys(cand):
        try:
            d = feedparser.parse(requests.get(c, headers=UA, timeout=12).content)
            if d.entries:
                return c
        except Exception:
            continue
    return None


def limpiar(t):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def fecha(e):
    st = e.get("published_parsed") or e.get("updated_parsed")
    return datetime(*st[:6], tzinfo=timezone.utc) if st else datetime.now(timezone.utc)


def procesar(p, feed_url):
    try:
        d = feedparser.parse(requests.get(feed_url, headers=UA, timeout=15).content)
    except Exception:
        return []
    out = []
    for e in d.entries[:40]:
        link = e.get("link")
        if not link:
            continue
        out.append((hashlib.sha1(link.encode()).hexdigest(), p["region"], p["ciudad"], p["nombre"],
                    limpiar(e.get("title")), link, limpiar(e.get("summary"))[:400],
                    fecha(e).isoformat(), datetime.now(timezone.utc).isoformat()))
    return out


def update(args):
    c = db()
    ps = portales()
    cache = {u: (f, ok, ch) for u, f, ok, ch in c.execute("SELECT url,feed,ok,checked FROM feeds")}
    refrescar = time.time() - 14 * 86400  # reintenta portales sin feed cada 14 dias

    def tarea(p):
        f, ok, ch = cache.get(p["url"], (None, None, 0))
        if ok == 1:
            feed = f
        elif ok == 0 and ch > refrescar:
            return p, None, []
        else:
            feed = descubrir(p["url"])
        return p, feed, (procesar(p, feed) if feed else [])

    nuevas = sin_feed = 0
    with ThreadPoolExecutor(args.hilos) as ex:
        for p, feed, items in ex.map(tarea, ps):
            c.execute("INSERT OR REPLACE INTO feeds VALUES(?,?,?,?)", (p["url"], feed, time.time(), 1 if feed else 0))
            if not feed:
                sin_feed += 1
            for it in items:
                nuevas += c.execute("INSERT OR IGNORE INTO news VALUES(?,?,?,?,?,?,?,?,?)", it).rowcount
    c.commit()
    print(f"{nuevas} noticias nuevas | {len(ps) - sin_feed} portales con feed | {sin_feed} sin feed")


def tokens(t):
    return {w for w in re.findall(r"[a-záéíóúñü0-9]{3,}", t.lower()) if w not in STOP}


def top(c, dias, por_region):
    """Agrupa titulares parecidos y puntua: mas portales distintos cubriendo el tema = mas importante."""
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat()
    filas = c.execute("SELECT region,ciudad,portal,title,link,summary,published FROM news WHERE published>=? ORDER BY published DESC", (desde,)).fetchall()
    res = {}
    for region in dict.fromkeys(f[0] for f in filas):
        grupos = []
        for f in (x for x in filas if x[0] == region):
            tk = tokens(f[3])
            for g in grupos:
                if tk and len(tk & g["tk"]) / len(tk | g["tk"]) >= 0.4:
                    g["items"].append(f); g["tk"] |= tk; break
            else:
                grupos.append({"tk": tk, "items": [f]})
        for g in grupos:
            its = g["items"]
            g["portales"] = len({i[2] for i in its})
            g["ciudades"] = len({i[1] for i in its})
            g["score"] = g["portales"] * 2 + g["ciudades"] + len(its) * 0.2
        grupos.sort(key=lambda g: -g["score"])
        res[region] = [{"titulo": g["items"][0][3], "resumen": g["items"][0][5], "fecha": g["items"][0][6][:10],
                        "score": round(g["score"], 1), "portales": g["portales"],
                        "fuentes": [{"portal": i[2], "ciudad": i[1], "link": i[4]} for i in g["items"][:4]]}
                       for g in grupos[:por_region]]
    return res


def export(args):
    c = db()
    reciente = c.execute("SELECT region,ciudad,portal,title,link,published FROM news WHERE published>=? ORDER BY published DESC LIMIT 1500",
                         ((datetime.now(timezone.utc) - timedelta(days=14)).isoformat(),)).fetchall()
    data = {"generado": datetime.now(timezone.utc).isoformat(), "destacadas": top(c, args.dias, 3),
            "noticias": [dict(zip(("region", "ciudad", "portal", "titulo", "link", "fecha"), r)) for r in reciente]}
    json.dump(data, open(OUT, "w", encoding="utf8"), ensure_ascii=False)
    print(f"{OUT}: {len(reciente)} noticias")


def guion(args):
    orden = [r["region"] for r in portales()]
    t = top(db(), args.dias, args.por_region)
    print(f"# Borrador de guion: noticias regionales ({args.dias} dias)\n")
    for region in dict.fromkeys(orden):
        for n in t.get(region, []):
            print(f"## {region}: {n['titulo']}")
            print(f"- Cubierta por {n['portales']} portal(es) | {n['fecha']}")
            print(f"- Resumen del portal: {n['resumen'] or '(sin resumen)'}")
            print("- Fuentes: " + " · ".join(f"[{f['portal']}]({f['link']})" for f in n["fuentes"]))
            print("- Teleprompter: (escribe aqui 2 frases con tus palabras)\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    u = sp.add_parser("update"); u.add_argument("--hilos", type=int, default=12); u.set_defaults(f=update)
    e = sp.add_parser("export"); e.add_argument("--dias", type=int, default=7); e.set_defaults(f=export)
    g = sp.add_parser("guion"); g.add_argument("--dias", type=int, default=7); g.add_argument("--por-region", type=int, default=2); g.set_defaults(f=guion)
    a = ap.parse_args(); a.f(a)
