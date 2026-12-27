"""Pokretanje: python -m vijesti [--samo-dohvat | --spremi-naslove | --samo-stranica]"""
import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import claude
from .dohvat import NAJVISE_DANA, kljuc_urla, prikupi, spremi
from .prikaz import izradi_stranicu

log = logging.getLogger("vijesti")


def pocetak_razdoblja(ranije: list[dict], sada: datetime) -> datetime:
    """Od prethodnog sažetka (uz 2 h preklapanja), najviše tjedan dana unatrag."""
    if not ranije:
        return sada - timedelta(hours=26)
    zadnji = max(datetime.fromisoformat(s["vrijeme"]) for s in ranije)
    return max(zadnji - timedelta(hours=2), sada - timedelta(days=NAJVISE_DANA))


def spremi_naslove(mapa: Path, sada: datetime | None = None) -> None:
    """Sprema nove naslove između dva sažetka, bez poziva Claudeu."""
    postavke = yaml.safe_load((mapa / "config.yaml").read_text(encoding="utf-8"))
    sada = sada or datetime.now(timezone.utc)
    _, nove, nedostupni = prikupi(mapa / "naslovi", postavke["izvori"], sada)
    if len(nedostupni) == len(postavke["izvori"]):
        raise RuntimeError("Nijedan izvor nije dostupan.")
    spremi(mapa / "naslovi", nove, sada)
    log.info("Spremljeno novih naslova: %d", len(nove))


def objavljene_price(s: dict) -> list[dict]:
    return s["vijesti"] + s.get("rani_signali", [])  # sažeci do 27. 12. 2026. nemaju rane signale


def pokreni(mapa: Path, samo_dohvat: bool = False, klijent=None, sada: datetime | None = None) -> None:
    postavke = yaml.safe_load((mapa / "config.yaml").read_text(encoding="utf-8"))
    sada = sada or datetime.now(timezone.utc)
    danas = sada.astimezone(ZoneInfo(postavke["vremenska_zona"])).date().isoformat()
    sazeci = mapa / "sazeci"
    datoteke = [p for p in sorted(sazeci.glob("*.json")) if p.stem < danas][-7:]
    ranije = [json.loads(p.read_text(encoding="utf-8")) for p in datoteke]

    spremljene, nove, nedostupni = prikupi(mapa / "naslovi", postavke["izvori"], sada)
    od = pocetak_razdoblja(ranije, sada)
    vijesti = [v for v in spremljene + nove if datetime.fromisoformat(v.vrijeme) >= od]
    if len(nedostupni) == len(postavke["izvori"]):
        raise RuntimeError("Nijedan izvor nije dostupan.")
    objavljeni = {kljuc_urla(i["url"]) for s in ranije for v in objavljene_price(s) for i in v["izvori"]}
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
    price, signali = claude.odaberi(klijent, trosak, postavke, vijesti,
                                    [v["naslov"] for s in ranije for v in objavljene_price(s)])
    if not price:
        raise RuntimeError("Nijedna vijest nije odabrana.")
    sazetak, izvori, izvori_signala = claude.napisi(klijent, trosak, postavke, price, signali)

    def poveznice(vijesti):
        return [{"naziv": v.izvor, "url": v.url} for v in vijesti]

    zapis = {
        "vrijeme": sada.isoformat(),
        "uvod": sazetak.uvod,
        "vijesti": [{"naslov": s.naslov, "sazetak": s.sazetak,
                     "izvori": poveznice(iz)}
                    for s, iz in zip(sazetak.vijesti, izvori)],
        "rani_signali": [s.model_dump(exclude={"id_price"}) | {"izvori": poveznice(iz)}
                         for s, iz in zip(sazetak.rani_signali, izvori_signala)],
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
    p.add_argument("--spremi-naslove", action="store_true", help="spremi nove naslove za idući sažetak, bez poziva Claudeu")
    p.add_argument("--samo-stranica", action="store_true", help="ponovno izradi stranicu iz spremljenih sažetaka")
    argumenti = p.parse_args()
    if argumenti.samo_stranica:
        izradi_stranicu(Path("sazeci"), Path("stranica"))
    elif argumenti.spremi_naslove:
        spremi_naslove(Path.cwd())
    else:
        pokreni(Path.cwd(), argumenti.samo_dohvat)
