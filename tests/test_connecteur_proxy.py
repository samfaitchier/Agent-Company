"""Offline acceptance T01-T17 plus malformed transport and budget regressions."""
import asyncio
from dataclasses import FrozenInstanceError
import json
import logging
import time

import pytest

from src.agent_llm import AgentLLM, EvaluateurTexte, OrchestrateurTexte, OUTIL_ADDITION
from src.agents import AgentSimule, ResultatMission
from src.connecteur_llm import (ClientAnthropicMessages, ConfigurationMessages,
                               ErreurConnecteur, ReponseLLM, RequeteLLM, UsageLLM)
from src.contrats import Mission
from tests.proxy_simule import JETON_TEST, TEXTE_TEST, appel, faux_proxy, message


def client(proxy, **options):
    return ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", JETON_TEST, **options))


def requete(texte="Bonjour, crée un résumé accentué."):
    return RequeteLLM([{"role": "user", "content": texte}], "Sois concis.")


def mission(texte=TEXTE_TEST):
    return Mission("Rédige la phrase de présentation de Café Démo.", "redacteur", ["texte_exact:" + texte])


def test_t01_requete_anthropic_et_t03_utf8():
    async def scenario():
        async with faux_proxy() as proxy:
            await client(proxy).completer(RequeteLLM([
                {"role": "user", "content": "Bonjour"},
                {"role": "assistant", "content": "Contexte précédent."},
                {"role": "user", "content": "Écris pour Café Démo."}], "Système accentué."))
            r = proxy.requetes[0]
            assert r["route"] == "POST /v1/messages HTTP/1.1"
            assert r["headers"]["Content-Type"] == "application/json; charset=utf-8"
            assert r["headers"]["anthropic-version"] == "2023-06-01"
            assert r["headers"]["x-api-key"] == JETON_TEST
            assert r["headers"].get("Authorization") is None
            assert r["body"]["stream"] is False
            assert r["body"]["model"] == "modele-simule"
            assert r["body"]["max_tokens"] == 256
            assert r["body"]["system"] == "Système accentué."
            assert "Café".encode("utf8") in r["raw"]
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_t02_texte_multibloc_et_t03_reponse_accentuee():
    async def scenario():
        async with faux_proxy({"json": message(contenu=[{"type": "thinking", "thinking": "non utilisé"},
                            {"type": "text", "text": "Café "}, {"type": "text", "text": "Démo."}])}) as proxy:
            r = await client(proxy).completer(requete())
            assert r.texte == "Café Démo."
            assert r.identifiant == "msg_simule_001" and r.modele_rapporte == "modele-simule"
            assert r.appels == () and r.arret == "end_turn"
            assert r.usage == UsageLLM(input_tokens=4, output_tokens=8)
    asyncio.run(scenario())


@pytest.mark.parametrize(("usage", "attendu"), [
    ({"input_tokens": 23, "output_tokens": 7, "cache_creation_input_tokens": 0,
      "cache_read_input_tokens": 11, "cout": "non atteste"}, UsageLLM(23, 7, 0, 11)),
    ({"input_tokens": True, "output_tokens": -1, "cache_creation_input_tokens": 2.5,
      "cache_read_input_tokens": 0}, UsageLLM(cache_read_input_tokens=0)),
    ({"input_tokens": "12", "output_tokens": False, "cache_creation_input_tokens": -1}, None),
    (["input_tokens", 4], None),
    (None, None),
])
def test_usage_optionnel_filtre_sans_modifier_reponse(usage, attendu):
    connecteur = ClientAnthropicMessages(ConfigurationMessages(
        "http://127.0.0.1:50001", "modele-simule", JETON_TEST))
    payload = message() | {"usage": usage}
    resultat = connecteur._decoder(json.dumps(payload).encode("utf-8"))
    assert resultat.texte == TEXTE_TEST
    assert resultat.usage == attendu
    if resultat.usage is not None:
        with pytest.raises(FrozenInstanceError):
            resultat.usage.input_tokens = 1


def test_reponse_llm_construction_historique():
    assert ReponseLLM("texte", (), [], "id", "modele", "end_turn").usage is None


@pytest.mark.parametrize("jeton", ["", "ligne\r\ninjectee", "clé\u0100", "test:override", None])
def test_t04_jeton_absent_ou_dangereux_refuse_avant_reseau(jeton):
    with pytest.raises(ErreurConnecteur, match="auth_configuration"):
        ConfigurationMessages("http://127.0.0.1:50001", "modele-simule", jeton)


def test_t04_jeton_invalide_401():
    async def scenario():
        async with faux_proxy() as proxy:
            c = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", "invalide-fictif"))
            with pytest.raises(ErreurConnecteur) as exc:
                await c.completer(requete())
            assert exc.value.code == "auth_refusee" and exc.value.statut_http == 401
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("statut,code", [(400, "requete_refusee"), (429, "limite_debit"),
    (500, "erreur_serveur"), (503, "indisponible"), (529, "surcharge"), (302, "erreur_http")])
def test_t05_t06_t07_erreurs_http_sans_retry_implicite(statut, code):
    async def scenario():
        async with faux_proxy({"statut": statut}) as proxy:
            with pytest.raises(ErreurConnecteur) as exc:
                await client(proxy).completer(requete())
            assert (exc.value.code, exc.value.statut_http) == (code, statut)
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_t08_modele_inconnu():
    async def scenario():
        async with faux_proxy() as proxy:
            c = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "inconnu", JETON_TEST))
            with pytest.raises(ErreurConnecteur) as exc:
                await c.completer(requete())
            assert exc.value.statut_http == 400 and len(proxy.requetes) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("raw", [b"{invalid", b'{"content":NaN}', b'{"type":"message","type":"error"}', b'\xff'])
def test_t09_json_invalide(raw):
    async def scenario():
        async with faux_proxy({"raw": raw}) as proxy:
            with pytest.raises(ErreurConnecteur, match="json_invalide"):
                await client(proxy).completer(requete())
    asyncio.run(scenario())


@pytest.mark.parametrize("fixture", [{"delai": 0.5}, {"goutte": True}])
def test_t10_deadline_totale_meme_si_octets_progressifs(fixture):
    async def scenario():
        async with faux_proxy(fixture) as proxy:
            debut = time.monotonic()
            with pytest.raises(ErreurConnecteur, match="timeout"):
                await client(proxy, timeout=0.08).completer(requete())
            assert 0.06 <= time.monotonic() - debut < 0.5
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_le_proxy_simule_se_ferme_avec_une_connexion_encore_ouverte():
    async def scenario():
        requete_recue = asyncio.Event()

        def repondre(_):
            requete_recue.set()
            return {"attendre_fermeture": True}

        writer = None
        try:
            async with asyncio.timeout(2):
                async with faux_proxy(repondre=repondre) as proxy:
                    port = int(proxy.url.rsplit(":", 1)[-1])
                    _, writer = await asyncio.open_connection("127.0.0.1", port)
                    writer.write(b"POST / HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}")
                    await writer.drain()
                    await requete_recue.wait()
                assert proxy.fermetures == 1
        finally:
            if writer is not None:
                writer.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("contenu", [[], [{"type": "text", "text": " \n"}],
    [{"type": "thinking", "thinking": "interne"}]])
def test_t11_http200_sans_texte_exploitable(contenu):
    async def scenario():
        async with faux_proxy({"json": message(contenu=contenu)}) as proxy:
            with pytest.raises(ErreurConnecteur, match="texte_absent"):
                await client(proxy).completer(requete())
    asyncio.run(scenario())


def test_t12_journaux_et_exceptions_sans_corps_ni_jeton(caplog):
    caplog.set_level(logging.DEBUG, logger="wac.connector")
    async def scenario():
        async with faux_proxy({"statut": 500, "raw": (JETON_TEST + " contenu-prive-fictif").encode()}) as proxy:
            c = client(proxy)
            assert JETON_TEST not in repr(c.configuration)
            with pytest.raises(ErreurConnecteur) as exc:
                await c.completer(requete("contenu-prive-fictif"))
            assert str(exc.value) == "erreur_serveur"
        async with faux_proxy() as proxy:
            await client(proxy).completer(requete("autre-contenu-prive-fictif"))
    asyncio.run(scenario())
    assert "status=erreur_serveur http=500" in caplog.text
    assert "status=success" in caplog.text
    assert JETON_TEST not in caplog.text and "contenu-prive-fictif" not in caplog.text


def test_t13_mission_metier_complete_et_selection():
    async def scenario():
        async with faux_proxy() as proxy:
            m = mission()
            agents = [AgentLLM("autre", client(proxy)), AgentLLM("redacteur", client(proxy))]
            # The same inherited delegation path is exercised outside an active loop below.
            r = await agents[1].executer_async(m)
            assert r.succes and r.mission_id == m.id and r.agent == "redacteur"
            assert EvaluateurTexte().verifier(m, r).valide and r.livrable == TEXTE_TEST
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_t13_orchestrateur_selection_delegation_sync():
    # A second loop drives the actual HTTP server while the synchronous orchestrator
    # runs on a bounded worker. Production HTTP remains async, with no I/O worker.
    async def scenario():
        async with faux_proxy() as proxy:
            m = mission()
            r = await asyncio.to_thread(OrchestrateurTexte().executer, m,
                 [AgentLLM("autre", client(proxy)), AgentLLM("redacteur", client(proxy))])
            assert r.succes and EvaluateurTexte().verifier(m, r).valide
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("statut", [401, 400, 429, 500, 503])
def test_t14_mission_en_echec_explicitement(statut):
    async def scenario():
        async with faux_proxy({"statut": statut}) as proxy:
            m = mission(); r = await AgentLLM("redacteur", client(proxy)).executer_async(m)
            assert r.succes is False and not EvaluateurTexte().verifier(m, r).valide
            assert r.livrable.startswith("Echec connecteur : ")
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_t15_agent_historique_inchange():
    from src.orchestrateur import Orchestrateur
    m = mission()
    r = Orchestrateur().deleguer(m, AgentSimule("redacteur"))
    assert r.succes and r.livrable == "Simulation : " + m.objectif


def test_t16_cycle_outil_schema_id_arguments_et_resultat():
    async def scenario():
        async with faux_proxy({"json": appel()}, {"json": message("5")}) as proxy:
            m = mission("5"); r = await AgentLLM("redacteur", client(proxy), outils=True).executer_async(m)
            assert r.succes and EvaluateurTexte().verifier(m, r).valide
            assert len(proxy.requetes) == 2
            first, second = [r["body"] for r in proxy.requetes]
            assert first["tools"] == [OUTIL_ADDITION]
            assert OUTIL_ADDITION["input_schema"]["additionalProperties"] is False
            assert second["messages"][1] == {"role": "assistant", "content": appel()["content"]}
            assert second["messages"][2] == {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "call_add_001", "content": "5"}]}
            assert "tools" not in second
    asyncio.run(scenario())


def test_t17_limite_etapes_outils():
    async def scenario():
        async with faux_proxy({"json": appel()}, {"json": appel("call_2")}) as proxy:
            r = await AgentLLM("redacteur", client(proxy), outils=True, max_appels=2).executer_async(mission("5"))
            assert not r.succes and r.livrable == "Echec connecteur : limite_etapes"
            assert len(proxy.requetes) == 2
    asyncio.run(scenario())


@pytest.mark.parametrize("nom,args", [("exec", {"a": 2, "b": 3}), ("addition", {"a": True, "b": 3}),
    ("addition", {"a": 1.5, "b": 3}), ("addition", {"a": 2}),
    ("addition", {"a": 2, "b": 3, "commande": "interdite"}), ("addition", {"a": 1001, "b": 3})])
def test_outil_nom_et_schema_invalides_refuses(nom, args):
    async def scenario():
        async with faux_proxy({"json": appel(nom=nom, arguments=args)}) as proxy:
            r = await AgentLLM("redacteur", client(proxy), outils=True).executer_async(mission("5"))
            assert not r.succes and "outil_arguments_invalides" in r.livrable
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


@pytest.mark.parametrize("arret", ["max_tokens", None, "stop_sequence"])
def test_reponse_partielle_refusee_meme_avec_texte(arret):
    async def scenario():
        async with faux_proxy({"json": message(arret=arret)}) as proxy:
            with pytest.raises(ErreurConnecteur, match="reponse_partielle"):
                await client(proxy).completer(requete())
    asyncio.run(scenario())


@pytest.mark.parametrize("http", [b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n{}",
    b"HTTP/1.1 200 OK\r\nContent-Length: -1\r\n\r\n",
    b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\n0",
    b"HTTP/1.1 200 OK\r\nContent-Length: 1048577\r\n\r\n",
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n",
    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nContent-Length: 0\r\n\r\n"])
def test_http_interrompu_ambigu_ou_non_supporte_refuse(http):
    async def scenario():
        async with faux_proxy({"http": http}) as proxy:
            with pytest.raises(ErreurConnecteur) as exc:
                await client(proxy).completer(requete())
            assert exc.value.code in ("reponse_interrompue", "protocole_http")
    asyncio.run(scenario())


@pytest.mark.parametrize("url", ["http://127.0.0.1:8082", "http://localhost:50001",
    "http://192.0.2.1:50001", "https://example.invalid", "http://127.0.0.1:50001/path",
    "http://test@127.0.0.1:50001", "http://127.0.0.1:50001?token=fictif"])
def test_perimetre_urls_interdites(url):
    with pytest.raises(ErreurConnecteur, match="endpoint_interdit"):
        ConfigurationMessages(url, "modele-simule", JETON_TEST)


def test_guard_reseau_interdit_proxy_reel_et_distant():
    async def scenario():
        for host, port in [("127.0.0.1", 8082), ("192.0.2.1", 443)]:
            with pytest.raises(AssertionError, match="hors simulateur"):
                await asyncio.open_connection(host, port)
    asyncio.run(scenario())


def test_jeton_jamais_transmis_dans_prompt():
    async def scenario():
        async with faux_proxy() as proxy:
            with pytest.raises(ErreurConnecteur, match="jeton_dans_contenu"):
                await client(proxy).completer(requete("Ne transmets pas " + JETON_TEST))
            assert proxy.requetes == []
    asyncio.run(scenario())


@pytest.mark.parametrize("moment", ["avant", "pendant", "tache_parent"])
def test_annulation_sans_tache_io_orpheline(moment):
    async def scenario():
        async with faux_proxy({"attendre_fermeture": True}) as proxy:
            cancel = asyncio.Event()
            if moment == "avant":
                cancel.set()
            operation = asyncio.create_task(client(proxy, timeout=1).completer(requete(), cancel))
            if moment != "avant":
                for _ in range(100):
                    if proxy.requetes:
                        break
                    await asyncio.sleep(0.001)
                assert len(proxy.requetes) == 1
                if moment == "pendant": cancel.set()
                else: operation.cancel()
            with pytest.raises(asyncio.CancelledError if moment == "tache_parent" else ErreurConnecteur):
                await operation
            await asyncio.sleep(0.02)
            assert proxy.fermetures == (0 if moment == "avant" else 1)
            assert not [t for t in asyncio.all_tasks() if "_tentatives" in str(t.get_coro())]
    asyncio.run(scenario())


@pytest.mark.parametrize("statut", [429, 503])
def test_retries_optin_bornes(statut):
    async def scenario():
        async with faux_proxy(*[{"statut": statut}] * 4) as proxy:
            with pytest.raises(ErreurConnecteur) as exc:
                await client(proxy, retries=2, retry_delay=0).completer(requete())
            assert exc.value.statut_http == statut and len(proxy.requetes) == 3
    asyncio.run(scenario())


def test_retry_reussit_et_budget_couvre_attente():
    async def scenario():
        async with faux_proxy({"statut": 429}, {"json": message()}) as proxy:
            assert (await client(proxy, retries=1, retry_delay=0).completer(requete())).texte == TEXTE_TEST
            assert len(proxy.requetes) == 2
        async with faux_proxy({"statut": 429}) as proxy:
            with pytest.raises(ErreurConnecteur, match="timeout"):
                await client(proxy, retries=2, retry_delay=0.5, timeout=0.05).completer(requete())
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_mission_incorrecte_et_critere_non_supporte():
    async def scenario():
        async with faux_proxy({"json": message("Autre phrase non conforme.")}) as proxy:
            m = mission(); r = await AgentLLM("redacteur", client(proxy)).executer_async(m)
            assert not r.succes and "critere_non_satisfait" in r.livrable
            # A non-empty output from elsewhere does not satisfy the actual evaluator.
            assert not EvaluateurTexte().verifier(m, ResultatMission(m.id, "redacteur", True, "autre")).valide
            m.criteres_reussite = ["Réponse non vide"]
            with pytest.raises(ValueError, match="compatible"):
                OrchestrateurTexte().executer(m, [AgentLLM("redacteur", client(proxy))])
            assert len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_deadline_mission_couvre_plusieurs_appels(monkeypatch):
    from src.connecteur_llm import AppelOutil, ReponseLLM

    async def scenario():
        loop = asyncio.get_running_loop()
        for premiere_duree, succes in [(0.03, True), (0.05, False)]:
            horloge = [0.0]

            class ConnecteurChronometre:
                def __init__(self):
                    self.requetes = []

                async def completer(self, requete, annulation=None):
                    self.requetes.append(requete)
                    if len(self.requetes) == 1:
                        horloge[0] += premiere_duree
                        return ReponseLLM("", (AppelOutil("call_add_001", "addition", {"a": 2, "b": 3}),),
                                          appel()["content"], "fake1", "modele-simule", "tool_use")
                    horloge[0] += 0.04
                    return ReponseLLM("5", (), message("5")["content"], "fake2", "modele-simule", "end_turn")

            connecteur = ConnecteurChronometre()
            # No I/O or yielding while the local loop clock is controlled. The
            # context restores the real clock before asyncio.run cleanup.
            with monkeypatch.context() as contexte:
                contexte.setattr(loop, "time", lambda: horloge[0])
                r = await AgentLLM("redacteur", connecteur, outils=True, duree_max=0.08).executer_async(mission("5"))
            assert len(connecteur.requetes) == 2
            assert connecteur.requetes[1].messages[-1]["content"] == [
                {"type": "tool_result", "tool_use_id": "call_add_001", "content": "5"}]
            assert r.succes is succes
            if succes:
                assert horloge[0] < 0.08 and r.livrable == "5"
            else:
                assert horloge[0] > 0.08 and "timeout_mission" in r.livrable
    asyncio.run(scenario())


def test_outil_duplique_et_desactive():
    async def scenario():
        for enabled, max_calls, attendu in [(False, 2, "outil_interdit"), (True, 2, "appel_outil_duplique")]:
            async with faux_proxy({"json": appel()}, {"json": appel()}) as proxy:
                r = await AgentLLM("redacteur", client(proxy), outils=enabled, max_appels=max_calls).executer_async(mission("5"))
                assert not r.succes and attendu in r.livrable
    asyncio.run(scenario())


@pytest.mark.parametrize("kwargs", [{"timeout": float("nan")}, {"timeout": 0}, {"timeout": 31},
    {"retries": 3}, {"retries": True}, {"max_tokens": 0}, {"retry_delay": -1}])
def test_configuration_limites_invalides(kwargs):
    with pytest.raises(ErreurConnecteur, match="limite_configuration"):
        ConfigurationMessages("http://127.0.0.1:50001", "modele-simule", JETON_TEST, **kwargs)


@pytest.mark.parametrize("json_body", [[], {"type": "error", "error": {"message": "fictif"}},
    {**message(), "role": "user"}, {**message(), "content": "texte"},
    message(contenu=[{"type": "text", "text": 2}]),
    message(contenu=[{"type": "image", "source": "interdite"}]),
    message(contenu=appel()["content"]),
    message(contenu=[*appel()["content"], *appel()["content"]], arret="tool_use")])
def test_enveloppes_invalides_et_appels_incoherents(json_body):
    async def scenario():
        async with faux_proxy({"json": json_body}) as proxy:
            with pytest.raises(ErreurConnecteur):
                await client(proxy).completer(requete())
    asyncio.run(scenario())


def test_jeton_echo_json_echappe_ne_fuit_pas(caplog):
    caplog.set_level(logging.DEBUG, logger="wac.connector")
    async def scenario():
        data = json.dumps(message("ne pas renvoyer " + JETON_TEST)).replace("wac-test-only", "\\u0077ac-test-only").encode()
        async with faux_proxy({"raw": data}) as proxy:
            with pytest.raises(ErreurConnecteur, match="contenu_confidentiel"):
                await client(proxy).completer(requete())
    asyncio.run(scenario())
    assert JETON_TEST not in caplog.text


def test_annulation_apres_reponse_avant_outil_et_interface_independante():
    from src.connecteur_llm import AppelOutil, ReponseLLM
    async def scenario():
        cancel = asyncio.Event()
        class FakeConnecteur:
            appels = 0
            async def completer(self, demande, annulation=None):
                self.appels += 1
                cancel.set()
                return ReponseLLM("", (AppelOutil("id", "addition", {"a": 2, "b": 3}),),
                                  appel()["content"], "message", "fake", "tool_use")
        fake = FakeConnecteur()
        r = await AgentLLM("redacteur", fake, outils=True).executer_async(mission("5"), cancel)
        assert not r.succes and r.livrable == "Echec connecteur : annule" and fake.appels == 1
    asyncio.run(scenario())


def test_plusieurs_outils_refuses_avant_resultat():
    async def scenario():
        contenu = appel()["content"] + appel("id2")["content"]
        async with faux_proxy({"json": message(contenu=contenu, arret="tool_use")}) as proxy:
            r = await AgentLLM("redacteur", client(proxy), outils=True).executer_async(mission("5"))
            assert not r.succes and "outil_interdit" in r.livrable and len(proxy.requetes) == 1
    asyncio.run(scenario())


def test_pas_de_lecture_environnement_et_pas_de_mutation_requete(monkeypatch):
    import os
    async def scenario():
        async with faux_proxy() as proxy:
            c = client(proxy)
            demande = requete(); avant = json.dumps(demande.messages)
            # Replace access only while inside the adapter: fictitious values are not credentials.
            class AucunEnvironnement(dict):
                def __getitem__(self, name): raise AssertionError("Lecture environnement interdite")
                def get(self, name, default=None): raise AssertionError("Lecture environnement interdite")
            with monkeypatch.context() as m:
                m.setattr(os, "environ", AucunEnvironnement())
                assert (await c.completer(demande)).texte == TEXTE_TEST
            assert json.dumps(demande.messages) == avant
    asyncio.run(scenario())


def test_texte_exact_sans_normalisation_silencieuse():
    async def scenario():
        async with faux_proxy({"json": message(" " + TEXTE_TEST + " ")}) as proxy:
            r = await AgentLLM("redacteur", client(proxy)).executer_async(mission())
            assert not r.succes and "critere_non_satisfait" in r.livrable
    asyncio.run(scenario())


def test_missions_concurrentes_contextes_distincts():
    async def scenario():
        def repondre(body):
            return {"json": message({"tache-A": "A", "tache-B": "B"}[body["messages"][0]["content"]])}
        async with faux_proxy(repondre=repondre) as proxy:
            # Distinct clients/agents, no shared mutable conversation or reply.
            a = AgentLLM("redacteur", client(proxy)); b = AgentLLM("redacteur", client(proxy))
            m1, m2 = mission("A"), mission("B")
            m1.objectif, m2.objectif = "tache-A", "tache-B"
            r1, r2 = await asyncio.gather(a.executer_async(m1), b.executer_async(m2))
            assert r1.mission_id == m1.id and r2.mission_id == m2.id
            assert r1.succes and r2.succes and (r1.livrable, r2.livrable) == ("A", "B")
            assert all(len(r["body"]["messages"]) == 1 for r in proxy.requetes)
    asyncio.run(scenario())
