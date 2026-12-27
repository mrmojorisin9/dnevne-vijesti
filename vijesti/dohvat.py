"""Dohvat RSS izvora i teksta članaka."""
import calendar
import html
import logging
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import trafilatura

log = logging.getLogger(__name__)

ZAGLAVLJA = {"User-Agent": "Mozilla/5.0 (compatible; dnevne-vijesti/1.0)"}
NAJVISE_BAJTOVA = 5_000_000


@dataclass
class Vijest:
    naslov: str
    url: str
    izvor: str
    opis: str = ""
    samo_naslov: bool = False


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
        if vrijeme and datetime.fromtimestamp(calendar.timegm(vrijeme), timezone.utc) < od:
            continue
        # arXiv uz nove radove šalje i izmjene starih.
        if unos.get("arxiv_announce_type", "new") not in ("new", "cross"):
            continue
        vijesti.append(Vijest(naslov, url, izvor["naziv"], cisti_tekst(unos.get("summary", "")),
                              izvor.get("samo_naslovi", False)))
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


def tekst_clanka(vijest: Vijest, najvise_znakova: int = 2500) -> str:
    """Tekst članka, ili opis iz RSS-a ako stranica nije dostupna (npr. pretplata)."""
    try:
        tekst = trafilatura.extract(preuzmi(vijest.url)) or ""
    except Exception as greska:
        log.info("Članak nije dostupan, koristim opis iz RSS-a (%s): %s", vijest.url, greska)
        tekst = ""
    return max(tekst, vijest.opis, key=len)[:najvise_znakova]
