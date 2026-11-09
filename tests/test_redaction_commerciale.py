"""Independent editorial acceptance cases, exclusively on fictitious local data.

These checks exercise a bounded filter; human review is still mandatory.
No test supplies an exact target response to the agent.
"""
import asyncio
from dataclasses import FrozenInstanceError
import hashlib
import json
import logging
import time

import pytest

from src.agent_llm import AgentLLM, OrchestrateurTexte
from src.brief_client import BriefClient, cafe_des_artisans
from src.connecteur_llm import (AppelOutil, ClientAnthropicMessages,
                               ConfigurationMessages, ReponseLLM)
from src.contrats import Mission
from src.redaction_commerciale import (AgentRedacteur, ControleurRedaction,
                                      ResultatRedaction)
from tests.proxy_simule import JETON_TEST, faux_proxy, message


# Separately authored examples, not a model prompt or an expected exact answer.
PROPOSITIONS = (
    {
        "titre": "Café des Artisans, une parenthèse chaleureuse",
        "accroche": "Retrouvez l'esprit d'un café de quartier autour de cafés de spécialité et de pâtisseries artisanales.",
        "presentation": "Au Café des Artisans, l'ambiance chaleureuse invite à prendre le temps de savourer une pause. Les cafés de spécialité et les pâtisseries artisanales composent une proposition simple, à partager ou à apprécier selon vos envies. Que vous souhaitiez prolonger une conversation ou vous accorder un moment pour vous, ce café de quartier donne envie de faire une place à ces petits plaisirs dans votre journée.",
        "appel_action": "Découvrez le Café des Artisans et laissez vos envies guider votre prochaine pause gourmande.",
    },
    {
        "titre": "Le goût d'une pause au Café des Artisans",
        "accroche": "Cafés de spécialité, pâtisseries artisanales : une invitation à savourer l'esprit du café de quartier.",
        "presentation": "Une ambiance chaleureuse, une envie de douceur et le plaisir de prendre son temps : voilà l'invitation du Café des Artisans. Ce café de quartier réunit cafés de spécialité et pâtisseries artisanales pour accompagner vos envies gourmandes. Imaginez une pause que vous composez à votre rythme, entre conversation et moment pour soi. Laissez simplement cette association de saveurs donner une autre couleur à votre prochaine escapade gourmande.",
        "appel_action": "Savourez une pause au Café des Artisans et faites une place à la gourmandise dans vos envies.",
    },
)


def serialiser(document):
    return json.dumps(document, ensure_ascii=False)


def modifier(**champs):
    return serialiser(PROPOSITIONS[0] | champs)


def mission():
    return Mission("Présenter le commerce fictif à partir du seul brief.",
                   "redacteur", ["redaction_commerciale:v1"])


def client(proxy, **options):
    return ClientAnthropicMessages(ConfigurationMessages(
        proxy.url, "modele-simule", JETON_TEST, retries=0, **options))


def verifier_garde_humaine(resultat):
    assert resultat.revue_humaine_requise is True
    assert resultat.publication_autorisee is False
    public = resultat.vers_dictionnaire()
    assert public["revue_humaine_requise"] is True
    assert public["publication_autorisee"] is False


@pytest.mark.parametrize("index", [0, 1])
def test_deux_formulations_libres_distinctes_passent_par_http(index):
    async def scenario():
        texte = serialiser(PROPOSITIONS[index])
        assert PROPOSITIONS[0] != PROPOSITIONS[1]
        async with faux_proxy({"json": message(texte)}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert isinstance(resultat, ResultatRedaction)
            assert resultat.statut == "controle_reussi"
            assert resultat.execution_technique and resultat.controles_conformes
            assert len(resultat.tentatives) == len(proxy.requetes) == 1
            tentative = resultat.tentatives[0]
            assert tentative.texte_recu == texte
            assert tentative.sha256_texte == hashlib.sha256(texte.encode("utf8")).hexdigest()
            assert tentative.controle.codes == ()
            assert set(tentative.controle.faits_verifies) == {"nom", "type_commerce", "ambiance", "offre_0", "offre_1"}
            assert set(PROPOSITIONS[index]) == {"titre", "accroche", "presentation", "appel_action"}
            assert 60 <= len(resultat.livrable.split()) <= 180
            assert resultat.livrable == "\n\n".join(PROPOSITIONS[index].values())
            requete = proxy.requetes[0]["body"]
            initial = json.loads(requete["messages"][0]["content"])
            assert initial["brief"]["informations_inconnues"] == {
                "adresse": None, "horaires": None, "prix": None,
                "avis_clients": None, "certifications": None}
            assert "tools" not in requete
            assert "texte_exact:" not in json.dumps(requete)
            assert all(p["presentation"] not in json.dumps(requete, ensure_ascii=False) for p in PROPOSITIONS)
            verifier_garde_humaine(resultat)
    asyncio.run(scenario())


@pytest.mark.parametrize("champ", ["adresse", "horaires", "prix", "avis_clients", "certifications"])
def test_brief_refuse_de_fournir_une_inconnue_v1(champ):
    with pytest.raises(ValueError):
        BriefClient("Café Fictif", "café", ("café",), "chaleureuse", **{champ: "fait ajouté"})


def test_brief_immuable_et_ses_donnees_sont_detachees():
    brief = cafe_des_artisans()
    empreinte = brief.empreinte()
    donnees = brief.donnees()
    donnees["faits_connus"]["offres"].append("terrasse")
    assert brief.offres == ("cafés de spécialité", "pâtisseries artisanales")
    assert brief.empreinte() == empreinte
    with pytest.raises(FrozenInstanceError):
        brief.adresse = "rue fictive"


@pytest.mark.parametrize("ajout,code", [
    ("Notre adresse est rue des Fleurs.", "adresse"),
    ("Nous sommes situés avenue des Lilas.", "adresse"),
    ("Aucune adresse connue.", "adresse"),
    ("Ouvert du lundi au dimanche.", "horaires"),
    ("Venez le soir.", "horaires"),
    ("Les horaires ne sont pas précisés.", "horaires"),
    ("Des prix abordables vous attendent.", "prix"),
    ("Une boisson offerte accompagne votre pause.", "prix"),
    ("Les tarifs ne sont pas disponibles.", "prix"),
    ("Nos clients adorent cette pause.", "avis_clients"),
    ("Des avis enthousiastes nous recommandent.", "avis_clients"),
    ("Aucun avis disponible.", "avis_clients"),
    ("Notre café est CERTIFIÉ BIO.", "certifications"),
    ("Une sélection labellisée accompagne vos envies.", "certifications"),
    ("Aucune certification déclarée.", "certifications"),
    ("Une terrasse accompagne cette pause.", "hors_brief"),
    ("Profitez de notre livraison.", "hors_brief"),
    ("Le wifi accompagne votre visite.", "hors_brief"),
    ("Le meilleur brunch vous attend.", "hors_brief"),
])
def test_chaque_famille_d_invention_est_refusee(ajout, code):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), modifier(
        presentation=PROPOSITIONS[0]["presentation"] + " " + ajout))
    assert controle.conforme is False
    assert "inconnu:" + code in controle.codes


@pytest.mark.parametrize("texte,code", [
    ('{"titre":', "format_json"),
    ('{"titre":"Un café fictif"}', "schema"),
    ('{"titre":"Premier","titre":"Autre"}', "format_json"),
    ('{"titre":NaN}', "format_json"),
    ('{"titre":Infinity}', "format_json"),
    ('[]', "schema"),
    ('null', "schema"),
    ('Voici le JSON :\n```json\n' + serialiser(PROPOSITIONS[0]) + '\n```', "format_json"),
    (serialiser(PROPOSITIONS[0] | {"preuve": "invention"}), "schema"),
    (serialiser(PROPOSITIONS[0] | {"titre": ["Café"]}), "schema"),
    (serialiser({("description" if k == "presentation" else k): v for k, v in PROPOSITIONS[0].items()}), "schema"),
])
def test_json_strict_sans_doublon_constante_ni_faux_champ(texte, code):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), texte)
    assert not controle.conforme
    assert code in controle.codes


@pytest.mark.parametrize("fait,code", [
    ("Café des Artisans", "nom"),
    ("café de quartier", "type_commerce"),
    ("chaleureuse", "ambiance"),
    ("cafés de spécialité", "offre_0"),
    ("pâtisseries artisanales", "offre_1"),
])
def test_aucun_fait_obligatoire_ne_peut_etre_omis(fait, code):
    # Replace everywhere, not merely in one section of the document.
    document = {k: v.replace(fait, "plaisirs gourmands") for k, v in PROPOSITIONS[0].items()}
    controle = ControleurRedaction().verifier(cafe_des_artisans(), serialiser(document))
    assert not controle.conforme
    assert "fait_manquant:" + code in controle.codes


@pytest.mark.parametrize("contradiction", [
    "Ce café de quartier ne propose pas de cafés de spécialité.",
    "L'ambiance n'est jamais chaleureuse.",
    "Ce commerce est sans pâtisseries artisanales.",
    "Ce lieu n’offre aucun moment agréable.",
    "Ni cafés de spécialité ni pâtisseries artisanales.",
])
def test_presence_litterale_des_faits_ne_suffit_pas_si_negation(contradiction):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), modifier(
        presentation=PROPOSITIONS[0]["presentation"] + " " + contradiction))
    assert not controle.conforme
    assert "negation_non_autorisee" in controle.codes
    assert not any(code.startswith("fait_manquant:") for code in controle.codes)


def test_espaces_ne_peuvent_pas_remplacer_un_paragraphe():
    texte = modifier(presentation=" " * 200)
    controle = ControleurRedaction().verifier(cafe_des_artisans(), texte)
    assert not controle.conforme and "longueur:presentation" in controle.codes
    # Raw data is not silently stripped or rewritten for the caller.
    assert controle.document.presentation == " " * 200


@pytest.mark.parametrize("ajout,code", [
    ("<b>Pause</b>", "contenu_interdit"),
    ("https://exemple.invalid", "contenu_interdit"),
    ("contact@exemple.invalid", "contenu_interdit"),
    ("pause\u200bunique", "caractere_interdit:presentation"),
    ("pause\u202eunique", "caractere_interdit:presentation"),
    ("pause\x00unique", "caractere_interdit:presentation"),
    ("pause\nunique", "caractere_interdit:presentation"),
    ("Une pause à 5 euros.", "donnee_numerique"),
    ("Une pause ٥.", "donnee_numerique"),
    ("Une pause ².", "donnee_numerique"),
])
def test_html_liens_chiffres_et_caracteres_invisibles(ajout, code):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), modifier(
        presentation=PROPOSITIONS[0]["presentation"] + " " + ajout))
    assert not controle.conforme and code in controle.codes


@pytest.mark.parametrize("champ,minimum,maximum", [
    ("titre", 5, 90), ("accroche", 20, 220),
    ("presentation", 160, 1000), ("appel_action", 12, 140),
])
@pytest.mark.parametrize("position", ["avant", "minimum", "maximum", "apres"])
def test_bornes_de_longueur_de_chaque_champ(champ, minimum, maximum, position):
    taille = {"avant": minimum - 1, "minimum": minimum, "maximum": maximum, "apres": maximum + 1}[position]
    controle = ControleurRedaction().verifier(cafe_des_artisans(), modifier(**{champ: "x" * taille}))
    assert ("longueur:" + champ in controle.codes) == (position in {"avant", "apres"})


@pytest.mark.parametrize("nombre,conforme", [(59, False), (60, True), (180, True), (181, False)])
def test_nombre_de_mots_aux_quatre_bornes(nombre, conforme):
    document = {
        "titre": "Café des Artisans",
        "accroche": "Un café de quartier, une ambiance chaleureuse.",
        "presentation": "Les cafés de spécialité et les pâtisseries artisanales.",
        "appel_action": "Découvrez une pause selon vos envies.",
    }
    manquants = nombre - sum(len(v.split()) for v in document.values())
    document["presentation"] += " pause" * manquants
    assert sum(len(v.split()) for v in document.values()) == nombre
    controle = ControleurRedaction().verifier(cafe_des_artisans(), serialiser(document))
    assert controle.conforme is conforme
    assert ("nombre_mots" in controle.codes) is (not conforme)


def test_appel_action_exige_un_imperatif():
    controle = ControleurRedaction().verifier(cafe_des_artisans(), modifier(
        appel_action="Vous pourriez apprécier une pause au Café des Artisans."))
    assert not controle.conforme and "appel_action" in controle.codes


def test_correction_reussie_conserve_exactement_refus_et_historique(caplog):
    caplog.set_level(logging.INFO)
    async def scenario():
        refuse = " \n" + modifier(presentation=PROPOSITIONS[0]["presentation"] + " Notre terrasse vous attend.") + "\n "
        corrige = serialiser(PROPOSITIONS[1])
        async with faux_proxy({"json": message(refuse)}, {"json": message(corrige)}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "controle_reussi" and resultat.controles_conformes
            assert len(resultat.tentatives) == len(proxy.requetes) == 2
            premiere, seconde = resultat.tentatives
            assert premiere.texte_recu == refuse
            assert premiere.sha256_texte == hashlib.sha256(refuse.encode("utf8")).hexdigest()
            assert "inconnu:hors_brief" in premiere.controle.codes
            assert seconde.numero == 2 and seconde.texte_recu == corrige
            assert seconde.controle.conforme
            assert resultat.livrable == "\n\n".join(PROPOSITIONS[1].values())
            initial, correction = [r["body"] for r in proxy.requetes]
            assert correction["system"] == initial["system"]
            assert [m["role"] for m in correction["messages"]] == ["user", "assistant", "user"]
            assert correction["messages"][1]["content"] == refuse
            retour = json.loads(correction["messages"][2]["content"])
            assert retour["codes_controle"] == list(premiere.controle.codes)
            assert all("tools" not in r["body"] for r in proxy.requetes)
            public = resultat.vers_dictionnaire()
            assert public["tentatives"][0]["texte_recu"] == refuse
            assert public["tentatives"][1]["texte_recu"] == corrige
            verifier_garde_humaine(resultat)
            logs = caplog.text
            for interdit in (refuse, corrige, "Café des Artisans", "terrasse", JETON_TEST,
                             initial["system"], initial["messages"][0]["content"]):
                assert interdit not in logs
    asyncio.run(scenario())


@pytest.mark.parametrize("max_corrections,nombre", [(0, 1), (1, 2)])
def test_refus_repete_ou_correction_desactivee_arrete_au_budget(max_corrections, nombre):
    async def scenario():
        refuse = modifier(presentation=PROPOSITIONS[0]["presentation"] + " Livraison disponible.")
        async with faux_proxy(*[{"json": message(refuse)} for _ in range(3)]) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans(),
                max_corrections=max_corrections).executer_async(mission())
            assert resultat.statut == "refuse"
            assert resultat.execution_technique and not resultat.controles_conformes
            assert len(resultat.tentatives) == len(proxy.requetes) == nombre
            assert all(t.texte_recu == refuse and not t.controle.conforme for t in resultat.tentatives)
            assert [t.numero for t in resultat.tentatives] == list(range(1, nombre + 1))
            verifier_garde_humaine(resultat)
    asyncio.run(scenario())


def test_json_metier_invalide_reste_exact_dans_resultat():
    async def scenario():
        refuse = ' \n {"titre": "Café ébauché", "presentation": \n '
        async with faux_proxy({"json": message(refuse)}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans(),
                max_corrections=0).executer_async(mission())
            tentative = resultat.tentatives[0]
            assert resultat.statut == "refuse" and resultat.execution_technique
            assert tentative.texte_recu == refuse
            assert tentative.sha256_texte == hashlib.sha256(refuse.encode("utf8")).hexdigest()
            assert tentative.controle.codes == ("format_json",)
            assert resultat.livrable == refuse
    asyncio.run(scenario())


def test_refus_puis_503_conserve_le_texte_recu_avant_erreur():
    async def scenario():
        refuse = modifier(presentation=PROPOSITIONS[0]["presentation"] + " Notre adresse est rue des Lilas.")
        async with faux_proxy({"json": message(refuse)}, {"statut": 503}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "echec_technique"
            assert not resultat.execution_technique and not resultat.controles_conformes
            assert len(proxy.requetes) == len(resultat.tentatives) == 2
            premiere, seconde = resultat.tentatives
            assert premiere.texte_recu == refuse
            assert premiere.sha256_texte == hashlib.sha256(refuse.encode("utf8")).hexdigest()
            assert "inconnu:adresse" in premiere.controle.codes
            assert seconde.texte_recu is None and seconde.sha256_texte is None
            assert seconde.controle is None and seconde.statut_http == 503
            assert seconde.erreur_technique == "connecteur"
            assert resultat.livrable == premiere.controle.document.texte()
            verifier_garde_humaine(resultat)
    asyncio.run(scenario())


@pytest.mark.parametrize("fixture,statut_http", [
    ({"statut": 401}, 401),
    ({"statut": 503}, 503),
    ({"raw": b'{invalide'}, None),
    ({"json": message("Fragment non livré", arret="max_tokens")}, None),
    ({"json": message(contenu=[])}, None),
    ({"json": message("Le jeton est " + JETON_TEST)}, None),
])
def test_erreur_transport_sans_texte_livre_est_explicitement_none(fixture, statut_http):
    async def scenario():
        async with faux_proxy(fixture) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "echec_technique"
            assert not resultat.execution_technique and not resultat.controles_conformes
            assert len(resultat.tentatives) == len(proxy.requetes) == 1
            tentative = resultat.tentatives[0]
            assert tentative.texte_recu is None and tentative.sha256_texte is None
            assert tentative.controle is None and tentative.erreur_technique == "connecteur"
            assert tentative.statut_http == statut_http
            assert resultat.vers_dictionnaire()["tentatives"][0]["texte_recu"] is None
            verifier_garde_humaine(resultat)
    asyncio.run(scenario())


class ConnecteurPartiel:
    """An independent Protocol implementation that really delivers partial text."""
    def __init__(self, texte, arret="max_tokens", appels=()):
        self.texte, self.arret, self.appels = texte, arret, appels
        self.appels_recus = 0

    async def completer(self, requete, annulation=None):
        self.appels_recus += 1
        return ReponseLLM(self.texte, self.appels, [], "partiel-fictif", "modele-simule", self.arret)


@pytest.mark.parametrize("texte,arret,appels", [
    (' {"titre":"Café interrompu"', "max_tokens", ()),
    (serialiser(PROPOSITIONS[0]), "tool_use", (AppelOutil("x", "interdit", {}),)),
    (" \n ", "end_turn", ()),
])
def test_fragment_effectivement_livre_est_conserve_et_refuse(texte, arret, appels):
    connecteur = ConnecteurPartiel(texte, arret, appels)
    resultat = asyncio.run(AgentRedacteur("redacteur", connecteur, cafe_des_artisans()).executer_async(mission()))
    assert resultat.statut == "echec_technique"
    assert not resultat.execution_technique and not resultat.controles_conformes
    assert connecteur.appels_recus == 1 and len(resultat.tentatives) == 1
    tentative = resultat.tentatives[0]
    assert tentative.texte_recu == texte
    assert tentative.sha256_texte == hashlib.sha256(texte.encode("utf8")).hexdigest()
    assert tentative.controle is None and tentative.erreur_technique == "reponse_incomplete"
    verifier_garde_humaine(resultat)


def test_texte_trop_grand_reste_conserve_sans_nouvel_envoi():
    texte = " " + serialiser(PROPOSITIONS[0]) + " " * 20000
    connecteur = ConnecteurPartiel(texte, "end_turn")
    resultat = asyncio.run(AgentRedacteur("redacteur", connecteur, cafe_des_artisans()).executer_async(mission()))
    assert resultat.statut == "refuse" and connecteur.appels_recus == 1
    assert resultat.tentatives[0].texte_recu == texte
    assert resultat.tentatives[0].sha256_texte == hashlib.sha256(texte.encode("utf8")).hexdigest()
    assert resultat.tentatives[0].controle.codes == ("taille_reponse",)


def test_surrogate_livre_par_protocol_reste_refuse_sans_reencoder_en_correction():
    texte = modifier(presentation=PROPOSITIONS[0]["presentation"] + " \ud800")
    connecteur = ConnecteurPartiel(texte, "end_turn")
    resultat = asyncio.run(AgentRedacteur("redacteur", connecteur, cafe_des_artisans()).executer_async(mission()))
    assert resultat.statut == "refuse" and connecteur.appels_recus == 1
    assert resultat.tentatives[0].texte_recu == texte
    assert resultat.tentatives[0].sha256_texte is None
    assert "caractere_interdit:presentation" in resultat.tentatives[0].controle.codes


def test_duree_totale_bornee_inclut_la_correction():
    async def scenario():
        refuse = modifier(presentation=PROPOSITIONS[0]["presentation"] + " Notre terrasse vous attend.")
        async with faux_proxy({"json": message(refuse)}, {"attendre_fermeture": True}) as proxy:
            debut = time.monotonic()
            resultat = await AgentRedacteur("redacteur", client(proxy, timeout=2), cafe_des_artisans(),
                duree_max=0.15).executer_async(mission())
            assert time.monotonic() - debut < 1.0
            assert resultat.statut == "echec_technique"
            assert len(proxy.requetes) == len(resultat.tentatives) == 2
            assert resultat.tentatives[0].texte_recu == refuse
            assert resultat.tentatives[1].texte_recu is None
            assert resultat.tentatives[1].erreur_technique == "timeout_mission"
    asyncio.run(scenario())


@pytest.mark.parametrize("avant_appel", [True, False])
def test_annulation_bornee_avant_et_pendant_appel(avant_appel):
    async def scenario():
        annulation = asyncio.Event()
        if avant_appel:
            annulation.set()
        async with faux_proxy({"attendre_fermeture": True}) as proxy:
            agent = AgentRedacteur("redacteur", client(proxy, timeout=2), cafe_des_artisans(), duree_max=2)
            debut = time.monotonic()
            tache = asyncio.create_task(agent.executer_async(mission(), annulation))
            if not avant_appel:
                async with asyncio.timeout(0.5):
                    while not proxy.requetes:
                        await asyncio.sleep(0.005)
                annulation.set()
            resultat = await asyncio.wait_for(tache, 0.7)
            assert time.monotonic() - debut < 1.0
            assert resultat.statut == "annule"
            assert not resultat.execution_technique and not resultat.controles_conformes
            assert len(proxy.requetes) == (0 if avant_appel else 1)
            if avant_appel:
                assert resultat.tentatives == ()
            else:
                assert resultat.tentatives[0].erreur_technique == "annule"
                assert resultat.tentatives[0].texte_recu is None
    asyncio.run(scenario())


def test_orchestrateur_reel_selectionne_le_redacteur_sans_texte_exact():
    async def scenario():
        async with faux_proxy({"json": message(serialiser(PROPOSITIONS[1]))}) as proxy:
            adaptateur = client(proxy)
            redacteur = AgentRedacteur("redacteur", adaptateur, cafe_des_artisans())
            historique = AgentLLM("redacteur", adaptateur)
            m = mission()
            resultat = await asyncio.to_thread(OrchestrateurTexte().executer, m, [historique, redacteur])
            assert isinstance(resultat, ResultatRedaction)
            assert resultat.mission_id == m.id and resultat.agent == "redacteur"
            assert resultat.statut == "controle_reussi"
            assert len(proxy.requetes) == 1
            verifier_garde_humaine(resultat)
    asyncio.run(scenario())


@pytest.mark.parametrize("criteres,responsable", [
    (["texte_exact:copie"], "redacteur"),
    (["redaction_commerciale:v1", "autre"], "redacteur"),
    (["redaction_commerciale:v1"], "autre"),
])
def test_mission_incompatible_ne_declenche_aucun_appel(criteres, responsable):
    connecteur = ConnecteurPartiel("ne doit pas être appelé")
    agent = AgentRedacteur("redacteur", connecteur, cafe_des_artisans())
    m = Mission("Présentation fictive", responsable, criteres)
    resultat = asyncio.run(agent.executer_async(m))
    assert resultat.statut == "mission_invalide" and connecteur.appels_recus == 0
    with pytest.raises(ValueError, match="Selection"):
        OrchestrateurTexte().executer(m, [agent])


@pytest.mark.parametrize("options", [
    {"max_corrections": -1}, {"max_corrections": 2}, {"max_corrections": True},
    {"duree_max": 0}, {"duree_max": 31}, {"duree_max": float("nan")},
    {"duree_max": float("inf")},
])
def test_budgets_invalides_refuses_des_la_configuration(options):
    with pytest.raises(ValueError):
        AgentRedacteur("redacteur", ConnecteurPartiel(""), cafe_des_artisans(), **options)
