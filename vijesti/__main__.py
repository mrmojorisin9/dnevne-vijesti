"""Pokretanje: python -m vijesti [--samo-dohvat | --samo-stranica]"""
import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import claude
from .dohvat import dohvati_sve, kljuc_urla
from .prikaz import izradi_stranicu

log = logging.getLogger("vijesti")


def pocetak_razdoblja(ranije: list[dict], sada: datetime) -> datetime:
    """Od prethodnog sažetka (uz 2 h preklapanja), najviše tri dana unatrag."""
    if not ranije:
        return sada - timedelta(hours=26)
    zadnji = max(datetime.fromisoformat(s["vrijeme"]) for s in ranije)
    return max(zadnji - timedelta(hours=2), sada - timedelta(days=3))


def pokreni(mapa: Path, samo_dohvat: bool = False, klijent=None, sada: datetime | None = None) -> None:
    postavke = yaml.safe_load((mapa / "config.yaml").read_text(encoding="utf-8"))
    sada = sada or datetime.now(timezone.utc)
    danas = sada.astimezone(ZoneInfo(postavke["vremenska_zona"])).date().isoformat()
    sazeci = mapa / "sazeci"
    datoteke = [p for p in sorted(sazeci.glob("*.json")) if p.stem < danas][-7:]
    ranije = [json.loads(p.read_text(encoding="utf-8")) for p in datoteke]

    vijesti, nedostupni = dohvati_sve(postavke["izvori"], pocetak_razdoblja(ranije, sada))
    if len(nedostupni) == len(postavke["izvori"]):
        raise RuntimeError("Nijedan izvor nije dostupan.")
    objavljeni = {kljuc_urla(i["url"]) for s in ranije for v in s["vijesti"] for i in v["izvori"]}
    vijesti = [v for v in vijesti if kljuc_urla(v.url) not in objavljeni]
    log.info("Ukupno za odabir: %d", len(vijesti))
    if samo_dohvat:
        for v in vijesti:
            print(f"[{v.izvor}] {v.naslov}")
        return
    if not vijesti:
        raise RuntimeError("Nema novih vijesti.")

    # Današnji raniji pokušaji također su potrošili novac.
    potroseno = {p.stem: json.loads(p.read_text(encoding="utf-8")).get("trosak_usd", 0)
                 for p in sazeci.glob(f"{danas[:7]}-*.json")}
    trosak = claude.Trosak(postavke, sum(potroseno.values()))
    klijent = klijent or claude.novi_klijent()
    price = claude.odaberi(klijent, trosak, postavke, vijesti,
                           [v["naslov"] for s in ranije for v in s["vijesti"]])
    if not price:
        raise RuntimeError("Nijedna vijest nije odabrana.")
    sazetak, izvori = claude.napisi(klijent, trosak, postavke, price)

    zapis = {
        "vrijeme": sada.isoformat(),
        "uvod": sazetak.uvod,
        "vijesti": [{"naslov": s.naslov, "sazetak": s.sazetak,
                     "izvori": [{"naziv": v.izvor, "url": v.url} for v in iz]}
                    for s, iz in zip(sazetak.vijesti, izvori)],
        "sto_pratiti_dalje": sazetak.sto_pratiti_dalje[:3],
        "nedostupni": nedostupni,
        "trosak_usd": round(potroseno.get(danas, 0) + trosak.pokretanje, 5),
    }
    sazeci.mkdir(exist_ok=True)
    (sazeci / f"{danas}.json").write_text(json.dumps(zapis, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    izradi_stranicu(sazeci, mapa / "stranica")
    log.info("Sažetak je spremljen: sazeci/%s.json", danas)
    log.info("Trošak: %.4f USD danas, %.2f USD ovaj mjesec (limit %.2f)",
             trosak.pokretanje, trosak.ranije + trosak.pokretanje, trosak.limit)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    logging.getLogger("trafilatura").setLevel(logging.CRITICAL)
    p = argparse.ArgumentParser(prog="python -m vijesti")
    p.add_argument("--samo-dohvat", action="store_true", help="ispiši dohvaćene vijesti, bez poziva Claudeu")
    p.add_argument("--samo-stranica", action="store_true", help="ponovno izradi stranicu iz spremljenih sažetaka")
    argumenti = p.parse_args()
    if argumenti.samo_stranica:
        izradi_stranicu(Path("sazeci"), Path("stranica"))
    else:
        pokreni(Path.cwd(), argumenti.samo_dohvat)
