# Dnevne vijesti

Na zahtjev, GitHub Actions dohvaća RSS izvore, Claude odabire 5–10 najvažnijih vijesti i piše sažetak
na hrvatskom, a rezultat se objavljuje kao web-stranica s arhivom. Ništa se ne pokreće automatski, a sustav
ne ovisi ni o jednom računalu.

## Novi sažetak

Na web-stranici klikni **Izradi novi sažetak**, a zatim na GitHubu **Run workflow** (treba prijava na GitHub).
Kad pokretanje završi, osvježi stranicu. Sažetak obuhvaća vijesti od prethodnog sažetka, najviše tri dana unatrag.
Ako ga isti dan pokreneš ponovno, novi zamjenjuje raniji.

## Postavljanje (jednom)

1. **Settings → General → Danger Zone → Change visibility → Public.** Besplatni GitHub Pages traži javni repozitorij.
2. **Settings → Pages → Source: GitHub Actions.**
3. Na https://platform.claude.com otvori račun, uplati kredit i izradi API ključ. Spremi ga u
   **Settings → Secrets and variables → Actions → New repository secret** pod imenom `ANTHROPIC_API_KEY`.
   Ključ nikad ne upisuj u datoteke repozitorija.
4. **Actions → Dnevni sažetak → Run workflow** pokreće prvi sažetak odmah.

Stranica je zatim na `https://mrmojorisin9.github.io/dnevne-vijesti/`.

## Kako radi

| Korak | Datoteka |
|---|---|
| Dohvat RSS-a, uklanjanje duplikata, tekst članaka | `vijesti/dohvat.py` |
| Odabir vijesti i pisanje sažetka (Claude API) | `vijesti/claude.py` |
| Izrada web-stranice | `vijesti/prikaz.py` |
| Izvori, teme, broj vijesti, modeli | `config.yaml` |
| Pokretanje na zahtjev i objava | `.github/workflows/dnevni-sazetak.yml` |

Sažeci se čuvaju u `sazeci/*.json`. Poveznice na izvore uvijek dolaze iz RSS-a, a ne od modela.
Ako neki izvor ne radi, sažetak svejedno izlazi, a izvor se navodi u podnožju.
Ako cijelo pokretanje ne uspije, GitHub šalje e-mail, a stranica zadržava prethodni sažetak.

## Trošak

Vijesti odabire Claude Haiku 5.5, a sažetak piše Claude Sonnet 5.6. Svaki sažetak bilježi svoj trošak, a
`mjesecni_limit_usd` u `config.yaml` ograničava mjesečni zbroj: blizu limita sažetak piše jeftiniji Haiku, a kad
ni on ne stane, sustav do kraja mjeseca ne zove Claude. Pokretanja koja se prekinu greškom ne ulaze u zbroj, pa u
Claude Consoleu isključi automatsku nadoplatu (auto-reload): tada se ne može potrošiti više od uplaćenog.

## Lokalno pokretanje

```bash
pip install -r requirements.txt
python -m vijesti --samo-dohvat     # popis dohvaćenih vijesti, bez troška
python -m vijesti                   # cijeli sažetak, treba ANTHROPIC_API_KEY
python -m vijesti --samo-stranica   # ponovno izradi stranicu iz spremljenih sažetaka
pip install pytest && python -m pytest
```
