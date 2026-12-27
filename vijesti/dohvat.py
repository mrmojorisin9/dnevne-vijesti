"""Dohvat RSS izvora, spremanje naslova između sažetaka i tekst članaka."""
import calendar
import html
import json
import logging
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import trafilatura

log = logging.getLogger(__name__)

ZAGLAVLJA = {"User-Agent": "Mozilla/5.0 (compatible; dnevne-vijesti/1.0)"}
NAJVISE_BAJTOVA = 5_000_000
# Toliko unatrag seže sažetak, pa se stariji naslovi ne čuvaju.
NAJVISE_DANA = 7


@dataclass
class Vijest:
    naslov: str
    url: str
    izvor: str
    opis: str = ""
    samo_naslov: bool = False
    vrijeme: str = ""  # kad je sustav prvi put vidio vijest, a dok nije spremljena, kad je objavljena


def preuzmi(url: str, timeout: int = 20) -> bytes:
    zahtjev = urllib.request.Request(url, headers=ZAGLAVLJA)
    with urllib.request.urlopen(zahtjev, timeout=timeout) as odgovor:
        return odgovor.read(NAJVISE_BAJTOVA)


def cisti_tekst(tekst: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", tekst or "")).split())


def kljuc_urla(url: str) -> str:
    """Isti članak s različitim oznakama za praćenje daje isti ključ."""
    d = urlsplit(url)
    upit = [(k, v) for k, v in parse_qsl(d.query) if not k.lower().startswith("utm_")]
    domena = d.netloc.lower().removeprefix("www.")
    return urlunsplit(("", domena, d.path.rstrip("/"), urlencode(upit), ""))


def procitaj_feed(sadrzaj: bytes, izvor: dict, od: datetime) -> list[Vijest]:
    feed = feedparser.parse(sadrzaj)
    if feed.bozo and not feed.entries:
        raise ValueError(f"neispravan RSS: {feed.bozo_exception}")
    vijesti = []
    for unos in feed.entries:
        naslov, url = cisti_tekst(unos.get("title", "")), unos.get("link", "")
        if not naslov or not url.startswith(("http://", "https://")):
            continue
        vrijeme = unos.get("published_parsed") or unos.get("updated_parsed")
        objavljeno = datetime.fromtimestamp(calendar.timegm(vrijeme), timezone.utc) if vrijeme else None
        if objavljeno and objavljeno < od:
            continue
        # arXiv uz nove radove šalje i izmjene starih.
        if unos.get("arxiv_announce_type", "new") not in ("new", "cross"):
            continue
        vijesti.append(Vijest(naslov, url, izvor["naziv"], cisti_tekst(unos.get("summary", "")),
                              izvor.get("samo_naslovi", False),
                              objavljeno.isoformat() if objavljeno else ""))
    log.info("%s: %d novih od %d u feedu", izvor["naziv"], len(vijesti), len(feed.entries))
    return vijesti


def dohvati_sve(izvori: list[dict], od: datetime) -> tuple[list[Vijest], list[str]]:
    """Vraća vijesti bez duplikata i nazive izvora koji nisu bili dostupni."""
    def jedan(izvor):
        try:
            return procitaj_feed(preuzmi(izvor["url"]), izvor, od)
        except Exception as greska:  # jedan pokvaren izvor ne smije srušiti sažetak
            log.warning("Izvor %s nije dostupan: %s", izvor["naziv"], greska)
            return None

    with ThreadPoolExecutor(8) as bazen:
        rezultati = list(bazen.map(jedan, izvori))

    jedinstvene, nedostupni = {}, []
    for izvor, vijesti in zip(izvori, rezultati):
        if vijesti is None:
            nedostupni.append(izvor["naziv"])
            continue
        for v in vijesti:
            jedinstvene.setdefault(kljuc_urla(v.url), v)
    return list(jedinstvene.values()), nedostupni


def prikupi(mapa: Path, izvori: list[dict], sada: datetime) -> tuple[list[Vijest], list[Vijest], list[str]]:
    """Vraća ranije spremljene vijesti, nove kojih među njima nema i nedostupne izvore.

    Novima se bilježi trenutak kad su prvi put viđene, a ne objavljene: priča koja tek nakon
    dva dana skupi bodove na Hacker Newsu inače ne bi ušla ni u jedan sažetak.
    """
    od = sada - timedelta(days=NAJVISE_DANA)
    spremljene = [Vijest(**v) for p in sorted(mapa.glob("*.json"))
                  for v in json.loads(p.read_text(encoding="utf-8"))]
    vidjene = {kljuc_urla(v.url) for v in spremljene}
    dohvacene, nedostupni = dohvati_sve(izvori, od)
    nove = [v for v in dohvacene if kljuc_urla(v.url) not in vidjene]
    for v in nove:
        # Na samom početku sve je novo, pa tada vrijedi vrijeme objave.
        if spremljene or not v.vrijeme:
            v.vrijeme = sada.isoformat()
    return spremljene, nove, nedostupni


def spremi(mapa: Path, nove: list[Vijest], sada: datetime) -> None:
    """Dodaje nove vijesti u datoteku za taj dan (UTC) i briše zastarjele datoteke."""
    mapa.mkdir(exist_ok=True)
    datoteka = mapa / f"{sada.astimezone(timezone.utc).date()}.json"
    zapisi = json.loads(datoteka.read_text(encoding="utf-8")) if datoteka.exists() else []
    zapisi += [asdict(v) | {"opis": "" if v.samo_naslov else v.opis[:300]} for v in nove]
    if zapisi:
        redci = ",\n".join(json.dumps(z, ensure_ascii=False) for z in zapisi)
        datoteka.write_text(f"[\n{redci}\n]\n", encoding="utf-8")
    # Dan više od razdoblja, da ista vijest iz RSS-a ne bi ponovno izgledala kao nova.
    granica = (sada - timedelta(days=NAJVISE_DANA + 1)).date().isoformat()
    for p in mapa.glob("*.json"):
        if p.stem < granica:
            p.unlink()


def tekst_clanka(vijest: Vijest, najvise_znakova: int = 2500) -> str:
    """Tekst članka, ili opis iz RSS-a ako stranica nije dostupna (npr. pretplata)."""
    try:
        tekst = trafilatura.extract(preuzmi(vijest.url)) or ""
    except Exception as greska:
        log.info("Članak nije dostupan, koristim opis iz RSS-a (%s): %s", vijest.url, greska)
        tekst = ""
    return max(tekst, vijest.opis, key=len)[:najvise_znakova]
