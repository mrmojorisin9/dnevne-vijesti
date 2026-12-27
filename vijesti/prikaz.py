"""Izrada web-stranice iz spremljenih sažetaka (sazeci/*.json)."""
import json
import os
import shutil
from datetime import date
from html import escape
from pathlib import Path

MJESECI = ("siječnja veljače ožujka travnja svibnja lipnja srpnja kolovoza "
           "rujna listopada studenoga prosinca").split()

STIL = """
:root { color-scheme: light dark; --tekst: #1d1d1f; --blijedo: #63636b; --pozadina: #fdfdfc;
        --crta: #dedee3; --veza: #0b57a4; }
@media (prefers-color-scheme: dark) {
  :root { --tekst: #e9e9ec; --blijedo: #a2a2ab; --pozadina: #161618; --crta: #36363b; --veza: #8ebcf2; }
}
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 44rem; padding: 2rem 1.25rem 4rem; color: var(--tekst);
       background: var(--pozadina); font: 1.0625rem/1.6 Georgia, "Times New Roman", serif; }
a { color: var(--veza); }
h1, h2 { line-height: 1.25; text-wrap: balance; overflow-wrap: break-word; }
h1 { font-size: 1.9rem; margin: 1.5rem 0 .75rem; }
h2 { font-size: 1.25rem; margin: 0 0 .4rem; }
nav, .izvor, footer { font: .9rem/1.5 system-ui, sans-serif; color: var(--blijedo); }
nav { display: flex; flex-wrap: wrap; gap: .25rem 1.25rem; }
.uvod { font-size: 1.2rem; margin: 0 0 2rem; }
article, .dalje { border-top: 1px solid var(--crta); padding: 1.4rem 0; }
article p, .dalje ul { margin: 0 0 .5rem; }
.arhiva { padding-left: 1.2rem; }
footer { border-top: 1px solid var(--crta); padding-top: 1rem; }
"""


def veza_za_pokretanje() -> str:
    """Poveznica na gumb Run workflow. Pokrenuti ga može samo vlasnik repozitorija."""
    repo = os.environ.get("GITHUB_REPOSITORY")  # postavlja GitHub Actions
    if not repo:
        return ""
    url = f"https://github.com/{repo}/actions/workflows/dnevni-sazetak.yml"
    return f'<a href="{escape(url)}">Izradi novi sažetak</a>'


def hrvatski_datum(dan: str) -> str:
    d = date.fromisoformat(dan)
    return f"{d.day}. {MJESECI[d.month - 1]} {d.year}."


def stranica(naslov: str, tijelo: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="hr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(naslov)}</title>
<style>{STIL}</style>
</head>
<body>
{tijelo}
</body>
</html>
"""


def sazetak_html(dan: str, s: dict, prethodni: str | None, sljedeci: str | None) -> str:
    naslov = f"Dnevni sažetak – {hrvatski_datum(dan)}"
    veze = ['<a href="index.html">Najnoviji</a>', '<a href="arhiva.html">Arhiva</a>']
    if prethodni:
        veze.append(f'<a href="{prethodni}.html">← {hrvatski_datum(prethodni)}</a>')
    if sljedeci:
        veze.append(f'<a href="{sljedeci}.html">{hrvatski_datum(sljedeci)} →</a>')
    veze.append(veza_za_pokretanje())
    dijelovi = [f"<nav>{''.join(veze)}</nav>", f"<h1>{naslov}</h1>", f'<p class="uvod">{escape(s["uvod"])}</p>']
    for v in s["vijesti"]:
        izvori = ", ".join(f'<a href="{escape(i["url"])}" rel="noopener noreferrer">{escape(i["naziv"])}</a>'
                           for i in v["izvori"])
        dijelovi.append(f'<article>\n<h2>{escape(v["naslov"])}</h2>\n<p>{escape(v["sazetak"])}</p>\n'
                        f'<p class="izvor">Izvor: {izvori}</p>\n</article>')
    if s["sto_pratiti_dalje"]:
        stavke = "".join(f"<li>{escape(x)}</li>" for x in s["sto_pratiti_dalje"])
        dijelovi.append(f'<section class="dalje"><h2>Što pratiti dalje</h2><ul>{stavke}</ul></section>')
    podnozje = "Sažetke piše Claude na temelju navedenih izvora. Važne podatke provjeri u izvorniku."
    if s["nedostupni"]:
        podnozje += f" Izvori koji taj dan nisu bili dostupni: {escape(', '.join(s['nedostupni']))}."
    dijelovi.append(f"<footer>{podnozje}</footer>")
    return stranica(naslov, "\n".join(dijelovi))


def izradi_stranicu(sazeci: Path, odrediste: Path) -> None:
    dani = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(sazeci.glob("*.json"))}
    shutil.rmtree(odrediste, ignore_errors=True)
    odrediste.mkdir(parents=True)
    kljucevi = list(dani)
    for i, (dan, s) in enumerate(dani.items()):
        sadrzaj = sazetak_html(dan, s, kljucevi[i - 1] if i else None,
                               kljucevi[i + 1] if i + 1 < len(kljucevi) else None)
        (odrediste / f"{dan}.html").write_text(sadrzaj, encoding="utf-8")
        if dan == kljucevi[-1]:
            (odrediste / "index.html").write_text(sadrzaj, encoding="utf-8")
    popis = "".join(f'<li><a href="{d}.html">{hrvatski_datum(d)}</a></li>' for d in reversed(kljucevi))
    (odrediste / "arhiva.html").write_text(stranica(
        "Arhiva dnevnih sažetaka",
        f'<nav><a href="index.html">Najnoviji</a></nav>\n<h1>Arhiva</h1>\n<ul class="arhiva">{popis}</ul>',
    ), encoding="utf-8")
