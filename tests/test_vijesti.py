import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import anthropic
import pytest
import yaml

from vijesti import __main__ as glavni
from vijesti import claude, dohvat, prikaz

CIJENE = {"claude-haiku-5-5": [0.1, 0.5], "claude-sonnet-5-6": [2, 10]}
SADA = datetime(2026, 12, 27, 5, 47, tzinfo=timezone.utc)


def rss(*stavke):
    unosi = "".join(
        f"<item><title>{n}</title><link>{u}</link><pubDate>{d:%a, %d %b %Y %H:%M:%S} GMT</pubDate>"
        f"<description>{o}</description></item>" for n, u, d, o in stavke)
    return f'<rss version="2.0"><channel><title>x</title>{unosi}</channel></rss>'.encode()


@pytest.fixture
def api():
    """Lokalni poslužitelj umjesto Claude API-ja: pravi SDK, zadani odgovori."""
    odgovori, zahtjevi = [], []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            zahtjevi.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            sadrzaj, stop = odgovori.pop(0)
            tijelo = json.dumps({
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
                "content": [{"type": "text", "text": sadrzaj}] if sadrzaj else [],
                "stop_reason": stop, "stop_sequence": None,
                "usage": {"input_tokens": 10_000, "output_tokens": 1000}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(tijelo)))
            self.end_headers()
            self.wfile.write(tijelo)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    klijent = anthropic.Anthropic(api_key="test", base_url=f"http://127.0.0.1:{server.server_port}", max_retries=0)
    yield klijent, odgovori, zahtjevi
    server.shutdown()


@pytest.fixture
def mapa(tmp_path, monkeypatch):
    postavke = {
        "vremenska_zona": "Europe/Zagreb", "model_odabir": "claude-haiku-5-5", "model_sazetak": "claude-sonnet-5-6",
        "model_pricuva": "claude-haiku-5-5", "mjesecni_limit_usd": 2.5, "cijene": CIJENE,
        "broj_vijesti": {"najmanje": 1, "najvise": 2}, "teme": "AI",
        "izvori": [{"naziv": "A", "url": "https://a/rss"}, {"naziv": "B", "url": "https://b/rss"}]}
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(postavke))
    svjeze = SADA - timedelta(hours=3)
    stranice = {"https://a/rss": rss(("Prva", "https://www.x.com/1?utm_source=rss", svjeze, "opis prve"),
                                     ("Stara", "https://x.com/0", SADA - timedelta(days=5), "stara")),
                "https://b/rss": rss(("Prva opet", "https://x.com/1/", svjeze, ""),
                                     ("Druga [x](http://zlo)", "https://x.com/2_(a)", svjeze, "opis druge"))}

    def preuzmi(url, timeout=20):
        if url not in stranice:
            raise OSError("nedostupno")
        return stranice[url]

    monkeypatch.setattr(dohvat, "preuzmi", preuzmi)
    return tmp_path, stranice


ODABIR = (json.dumps({"price": [{"id_vijesti": [1, 0, 99]}]}), "end_turn")
SAZETAK = (json.dumps({"uvod": "Uvod.", "sto_pratiti_dalje": ["Prati ovo."], "vijesti": [
    {"id_price": 0, "naslov": "Naslov <b>", "sazetak": "Tekst [klik](http://zlo)."},
    {"id_price": 7, "naslov": "Izmišljena", "sazetak": "."}]}), "end_turn")


def test_cijeli_tijek(mapa, api):
    put, stranice = mapa
    klijent, odgovori, zahtjevi = api
    odgovori += [ODABIR, SAZETAK]
    glavni.pokreni(put, klijent=klijent, sada=SADA)
    tekst = (put / "stranica/index.html").read_text()
    assert tekst == (put / "stranica/2026-12-27.html").read_text()
    assert "<h1>Dnevni sažetak – 27. prosinca 2026.</h1>" in tekst
    assert "Izmišljena" not in tekst and "Naslov &lt;b&gt;" in tekst
    assert tekst.index('href="https://x.com/2_(a)"') < tekst.index('href="https://www.x.com/1?utm_source=rss"')
    zaglavlja, tijelo = zahtjevi[0]
    assert tijelo["model"] == "claude-haiku-5-5" and "fallbacks" not in tijelo
    assert zahtjevi[1][1]["model"] == "claude-sonnet-5-6" and zahtjevi[1][1]["fallbacks"] == "default"
    assert "Stara" not in tijelo["messages"][0]["content"]
    assert "opis druge" in zahtjevi[1][1]["messages"][0]["content"]

    # Ponovno pokretanje isti dan opet vidi iste vijesti; idući dan ih preskače.
    odgovori += [ODABIR, SAZETAK]
    glavni.pokreni(put, klijent=klijent, sada=SADA + timedelta(minutes=5))
    zapis = json.loads((put / "sazeci/2026-12-27.json").read_text())
    assert zapis["trosak_usd"] == pytest.approx(2 * (0.0015 + 0.03))
    with pytest.raises(RuntimeError, match="Nema novih"):
        glavni.pokreni(put, klijent=klijent, sada=SADA + timedelta(days=1))


def test_nedostupan_izvor(mapa, api):
    put, stranice = mapa
    klijent, odgovori, _ = api
    del stranice["https://b/rss"]
    odgovori += [(json.dumps({"price": [{"id_vijesti": [0]}]}), "end_turn"), SAZETAK]
    glavni.pokreni(put, klijent=klijent, sada=SADA)
    assert "nisu bili dostupni: B." in (put / "stranica/index.html").read_text()
    del stranice["https://a/rss"]
    with pytest.raises(RuntimeError, match="Nijedan izvor"):
        glavni.pokreni(put, klijent=klijent, sada=SADA)


@pytest.mark.parametrize("los", [("", "refusal"), ("{nije json", "max_tokens"), ("{}", "schema_enforcement_failed")])
def test_ponavlja_pa_odustaje(api, los):
    klijent, odgovori, _ = api
    odgovori += [los, ODABIR]
    trosak = claude.Trosak({"cijene": CIJENE, "mjesecni_limit_usd": 2.5})
    poziv = (klijent, trosak, "claude-sonnet-5-6", "s", "p", claude.Odabir, "low", 8000)
    assert claude.pitaj(*poziv).price
    assert trosak.pokretanje >= 0.06  # i neuspjeli pokušaj se naplaćuje
    odgovori += [los, los]
    with pytest.raises(RuntimeError):
        claude.pitaj(*poziv)


@pytest.mark.parametrize("potroseno,model", [(2.0, "claude-sonnet-5-6"), (2.45, "claude-haiku-5-5"), (2.5, None)])
def test_mjesecni_limit(mapa, api, potroseno, model):
    put, _ = mapa
    klijent, odgovori, zahtjevi = api
    (put / "sazeci").mkdir()
    for dan, iznos in (("2026-11-30", 9), ("2026-12-26", potroseno)):  # prošli mjesec se ne broji
        (put / f"sazeci/{dan}.json").write_text(json.dumps({
            "vrijeme": f"{dan}T05:47:00+00:00", "uvod": "", "vijesti": [], "sto_pratiti_dalje": [],
            "nedostupni": [], "trosak_usd": iznos}))
    odgovori += [ODABIR, SAZETAK]
    if model:
        glavni.pokreni(put, klijent=klijent, sada=SADA)
        assert zahtjevi[1][1]["model"] == model
    else:
        with pytest.raises(claude.LimitDosegnut):
            glavni.pokreni(put, klijent=klijent, sada=SADA)
        assert not zahtjevi


def test_razdoblje_nakon_preskocenog_dana():
    ranije = [{"vrijeme": (SADA - timedelta(days=2)).isoformat()}]
    assert glavni.pocetak_razdoblja(ranije, SADA) == SADA - timedelta(days=2, hours=2)


def test_arhiva(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "netko/vijesti")
    for dan in ("2026-12-26", "2026-12-27"):
        (tmp_path / f"{dan}.json").write_text(json.dumps(
            {"uvod": dan, "vijesti": [], "sto_pratiti_dalje": [], "nedostupni": []}))
    prikaz.izradi_stranicu(tmp_path, tmp_path / "stranica")
    assert "2026-12-26.html" in (tmp_path / "stranica/index.html").read_text()
    assert "27. prosinca 2026. →" in (tmp_path / "stranica/2026-12-26.html").read_text()
    assert (tmp_path / "stranica/arhiva.html").read_text().count("<li>") == 2
    assert "https://github.com/netko/vijesti/actions/workflows/dnevni-sazetak.yml" in (
        tmp_path / "stranica/index.html").read_text()
