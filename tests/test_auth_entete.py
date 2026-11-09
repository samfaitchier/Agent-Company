"""Fictitious credentials only: byte-level HTTP header compatibility and safety."""
import asyncio
from http.client import parse_headers
from io import BytesIO
import logging

import pytest

from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages, ErreurConnecteur, RequeteLLM
from tests.proxy_simule import TEXTE_TEST, faux_proxy, message


@pytest.mark.parametrize("jeton,octets", [
    ("fictif-clé", b"fictif-cl\xe9"),
    ("fictif-¡ÿ", b"fictif-\xa1\xff"),
    ("!fictif~", b"!fictif~"),
    ("é" * 512, b"\xe9" * 512),
])
def test_jeton_visible_transmis_exactement_en_latin1(jeton, octets):
    async def scenario():
        async with faux_proxy(jeton_attendu=jeton) as proxy:
            c = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", jeton))
            resultat = await c.completer(RequeteLLM([{"role": "user", "content": "Été fictif."}]))
            assert resultat.texte == TEXTE_TEST and len(proxy.requetes) == 1
            r = proxy.requetes[0]
            assert b"\r\nx-api-key: " + octets + b"\r\n" in r["raw_headers"]
            # Independent standard-library HTTP parser, not the fake's decoding assertion.
            headers = parse_headers(BytesIO(r["raw_headers"].split(b"\r\n", 1)[1]))
            assert headers["x-api-key"] == jeton
            assert len(headers.get_all("x-api-key")) == 1
            assert headers["Host"].startswith("127.0.0.1:")
            assert headers["anthropic-version"] == "2023-06-01"
            assert len(r["raw"]) == int(headers["Content-Length"])
            assert "Été".encode("utf8") in r["raw"]
            assert jeton not in repr(c.configuration)
    asyncio.run(scenario())


def test_table_complete_256_points_de_code_et_bornes():
    # Explicit expected policy: visible ASCII without colon, visible Latin-1
    # without NBSP/soft-hyphen. C0, DEL, C1 and invisible formatting stay rejected.
    permis = (set(range(0x21, 0x7F)) - {0x3A}) | (set(range(0xA1, 0x100)) - {0xAD})
    for point in range(256):
        valeur = "fictif-" + chr(point)
        if point in permis:
            assert ConfigurationMessages("http://127.0.0.1:50001", "modele", valeur).jeton == valeur
        else:
            with pytest.raises(ErreurConnecteur, match="^auth_configuration$"):
                ConfigurationMessages("http://127.0.0.1:50001", "modele", valeur)
    for valeur in ["", None, b"fictif", "x" * 513, "é" * 513, "fictif-Ā", "fictif-€",
                   "fictif-😀", "fictif-e\u0301", "fictif-\ud800", "fictif-\u2028", "fictif-\u2029"]:
        with pytest.raises(ErreurConnecteur, match="^auth_configuration$"):
            ConfigurationMessages("http://127.0.0.1:50001", "modele", valeur)


def test_injections_et_controles_refuses_avant_toute_connexion(monkeypatch):
    async def scenario():
        async with faux_proxy() as proxy:
            ouvertures = []
            async def interdit(*args, **kwargs):
                ouvertures.append(True)
                raise AssertionError("Une entree invalide ne doit jamais ouvrir de connexion")
            monkeypatch.setattr(asyncio, "open_connection", interdit)
            caracteres = [chr(c) for c in range(0x21)] + [chr(c) for c in range(0x7F, 0xA1)]
            caracteres += ["\r\nX-Injected: yes", "\r", "\n", "\u00ad", "\u0100", "\u200b", ":"]
            for caractere in caracteres:
                with pytest.raises(ErreurConnecteur, match="^auth_configuration$"):
                    ConfigurationMessages(proxy.url, "modele", "fictif" + caractere)
            assert not ouvertures and proxy.requetes == []
    asyncio.run(scenario())


def test_mauvais_jeton_latin1_reste_401_sans_retry():
    async def scenario():
        async with faux_proxy(jeton_attendu="fictif-clé-attendue") as proxy:
            c = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", "fictif-clé-autre"))
            with pytest.raises(ErreurConnecteur) as erreur:
                await c.completer(RequeteLLM([{"role": "user", "content": "Bonjour fictif."}]))
            assert erreur.value.code == "auth_refusee" and erreur.value.statut_http == 401
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_jeton_latin1_absent_des_logs_erreurs_et_corps(caplog):
    caplog.set_level(logging.DEBUG, logger="wac.connector")
    jeton = "fictif-clé-confidentielle"
    async def scenario():
        async with faux_proxy({"statut": 500, "raw": (jeton + " prompt-fictif").encode("utf8")},
                              jeton_attendu=jeton) as proxy:
            c = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", jeton))
            with pytest.raises(ErreurConnecteur, match="^erreur_serveur$") as erreur:
                await c.completer(RequeteLLM([{"role": "user", "content": "prompt-fictif"}]))
            assert jeton not in str(erreur.value) and jeton not in repr(c.configuration)
            assert jeton.encode("utf8") not in proxy.requetes[0]["raw"]
            with pytest.raises(ErreurConnecteur, match="^jeton_dans_contenu$"):
                await c.completer(RequeteLLM([{"role": "user", "content": jeton}]))
            assert len(proxy.requetes) == 1
        async with faux_proxy({"json": message(jeton)}, jeton_attendu=jeton) as proxy:
            c = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", jeton))
            with pytest.raises(ErreurConnecteur, match="^contenu_confidentiel$"):
                await c.completer(RequeteLLM([{"role": "user", "content": "Bonjour fictif."}]))
    asyncio.run(scenario())
    assert jeton not in caplog.text and "prompt-fictif" not in caplog.text
