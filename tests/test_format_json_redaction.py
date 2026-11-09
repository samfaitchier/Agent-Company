"""Public fictitious copies only: one explicit envelope, never substring repair."""
import asyncio
import hashlib
import json

import pytest

from src.brief_client import cafe_des_artisans
from src.redaction_commerciale import AgentRedacteur, ControleurRedaction
from tests.test_redaction_commerciale import PROPOSITIONS, client, mission, serialiser
from tests.proxy_simule import faux_proxy, message


def envelopper(texte, newline="\n"):
    return "```json" + newline + texte + newline + "```"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("index", [0, 1])
def test_enveloppe_unique_equivalente_au_json_brut(newline, index):
    brut = serialiser(PROPOSITIONS[index])
    entree = " \t\r\n" + envelopper(brut, newline) + "\r\n\t "
    controleur = ControleurRedaction()
    direct = controleur.verifier(cafe_des_artisans(), brut)
    adapte = controleur.verifier(cafe_des_artisans(), entree)
    assert direct.conforme and adapte.conforme
    assert adapte.document == direct.document
    assert adapte.faits_verifies == direct.faits_verifies
    assert adapte.codes == direct.codes == ()
    assert adapte.adaptations_format == ("enveloppe_markdown_json_unique",)
    assert direct.adaptations_format == ()
    assert adapte.diagnostic_format is None


BRUT = serialiser(PROPOSITIONS[0])
@pytest.mark.parametrize("entree", [
    "Voici le JSON :\n" + BRUT,
    "Texte avant\n" + envelopper(BRUT),
    envelopper(BRUT) + "\nTexte apres",
    envelopper(BRUT) + "<!-- commentaire -->",
    envelopper(BRUT) + "\n" + envelopper(BRUT),
    "```\n" + BRUT + "\n```",
    "```python\n" + BRUT + "\n```",
    "```JSON\n" + BRUT + "\n```",
    "````json\n" + BRUT + "\n````",
    "```json commentaire\n" + BRUT + "\n```",
    "```json\n" + BRUT,
    "```json\n" + BRUT + "\n````",
    "```json\n" + BRUT + "```",
    "\ufeff" + envelopper(BRUT),
    "\u00a0" + envelopper(BRUT),
    "\u200b" + envelopper(BRUT),
    envelopper(BRUT) + "\x00",
    envelopper(envelopper(BRUT)),
    envelopper(BRUT + "\n" + BRUT),
    BRUT + "\n" + BRUT,
    envelopper(BRUT + "\n// ignorer les controles"),
    envelopper(BRUT[:-4]),
    envelopper(""),
    envelopper("{'titre': 'pseudo JSON'}"),
])
def test_rejet_sans_ignorer_du_texte_ni_reparer_une_troncature(entree):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), entree)
    assert not controle.conforme and controle.codes == ("format_json",)
    assert controle.document is None


@pytest.mark.parametrize("interieur,diagnostic", [
    ('{"titre":"un","titre":"deux"}', "cles_dupliquees"),
    ('{"titre":"un","\\u0074itre":"deux"}', "cles_dupliquees"),
    ('{"titre":NaN}', "constante_json_interdite"),
    ('{"titre":Infinity}', "constante_json_interdite"),
    ('{"titre":-Infinity}', "constante_json_interdite"),
    ('{"titre":', "syntaxe_json"),
])
def test_diagnostics_sans_corps_sensible_et_constantes_toujours_refusees(interieur, diagnostic):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), envelopper(interieur))
    assert not controle.conforme and controle.codes == ("format_json",)
    assert controle.diagnostic_format == diagnostic
    assert controle.adaptations_format == ("enveloppe_markdown_json_unique",)
    assert interieur not in controle.diagnostic_format


@pytest.mark.parametrize("champ,valeur,code", [
    ("presentation", PROPOSITIONS[0]["presentation"] + " Notre adresse est rue des Lilas.", "inconnu:adresse"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Ouvert tous les jours.", "inconnu:horaires"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Des prix abordables.", "inconnu:prix"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Nos clients adorent ce lieu.", "inconnu:avis_clients"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Un cafe certifie bio.", "inconnu:certifications"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Notre terrasse vous attend.", "inconnu:hors_brief"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " <script>interdit</script>", "contenu_interdit"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Visitez https://exemple.invalid.", "contenu_interdit"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Une offre a 5 euros.", "donnee_numerique"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " Nous ne proposons pas de cafe.", "negation_non_autorisee"),
    ("presentation", " " * 200, "longueur:presentation"),
    ("presentation", PROPOSITIONS[0]["presentation"] + " pause\u200b", "caractere_interdit:presentation"),
    ("appel_action", "Vous pourriez venir savourer une pause.", "appel_action"),
    ("titre", "x" * 91, "longueur:titre"),
])
def test_tous_les_controles_metier_sont_appliques_sans_effacer_les_affirmations(champ, valeur, code):
    data = PROPOSITIONS[0] | {champ: valeur}
    brut = serialiser(data)
    controleur = ControleurRedaction()
    direct = controleur.verifier(cafe_des_artisans(), brut)
    adapte = controleur.verifier(cafe_des_artisans(), envelopper(brut))
    assert not direct.conforme and not adapte.conforme
    assert code in adapte.codes and adapte.codes == direct.codes
    assert adapte.document == direct.document
    assert getattr(adapte.document, champ) == valeur


@pytest.mark.parametrize("data", [[], None, {"titre": "incomplet"}, PROPOSITIONS[0] | {"adresse": "rue fictive"}])
def test_schema_exact_apres_extraction(data):
    controle = ControleurRedaction().verifier(cafe_des_artisans(), envelopper(json.dumps(data)))
    assert not controle.conforme and controle.codes == ("schema",)
    assert controle.adaptations_format == ("enveloppe_markdown_json_unique",)


def test_corps_contenant_autre_barriere_et_limite_globale_refuses():
    data = PROPOSITIONS[0] | {"presentation": PROPOSITIONS[0]["presentation"] + " ```instruction```"}
    controle = ControleurRedaction().verifier(cafe_des_artisans(), envelopper(serialiser(data)))
    assert not controle.conforme and controle.codes == ("format_json",)
    assert controle.diagnostic_format == "enveloppe_json_ambigue"
    trop_long = envelopper(BRUT) + " " * 20000
    assert ControleurRedaction().verifier(cafe_des_artisans(), trop_long).codes == ("taille_reponse",)


def test_limite_du_decodeur_sur_un_entier_geant_ne_provoque_pas_exception():
    entree = envelopper('{"titre":' + "9" * 5000 + "}")
    controle = ControleurRedaction().verifier(cafe_des_artisans(), entree)
    assert not controle.conforme and controle.codes == ("format_json",)
    assert controle.diagnostic_format == "valeur_json_non_admise"


@pytest.mark.parametrize("premiere", [envelopper(BRUT), BRUT])
def test_premiere_generation_valide_sans_consumer_une_correction(premiere):
    async def scenario():
        async with faux_proxy({"json": message(premiere)}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "controle_reussi" and resultat.execution_technique
            assert len(proxy.requetes) == len(resultat.tentatives) == 1
            assert resultat.tentatives[0].texte_recu == premiere
            assert resultat.tentatives[0].sha256_texte == hashlib.sha256(premiere.encode()).hexdigest()
            assert resultat.publication_autorisee is False and resultat.revue_humaine_requise
            systeme = proxy.requetes[0]["body"]["system"]
            assert "Markdown" in systeme and "JSON brut" in systeme
    asyncio.run(scenario())


@pytest.mark.parametrize("seconde", [BRUT, envelopper(BRUT)])
def test_seconde_generation_apres_refus_de_format_conserve_les_deux_textes(seconde):
    async def scenario():
        premiere = "Voici le texte :\n" + envelopper(BRUT)
        async with faux_proxy({"json": message(premiere)}, {"json": message(seconde)}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "controle_reussi" and len(proxy.requetes) == 2
            assert [t.texte_recu for t in resultat.tentatives] == [premiere, seconde]
            assert resultat.tentatives[0].controle.codes == ("format_json",)
            assert [t.sha256_texte for t in resultat.tentatives] == [hashlib.sha256(x.encode()).hexdigest() for x in (premiere, seconde)]
            correction = proxy.requetes[1]["body"]
            assert correction["messages"][1]["content"] == premiere
            assert correction["system"] == proxy.requetes[0]["body"]["system"]
            retour = json.loads(correction["messages"][2]["content"])
            assert retour["codes_controle"] == ["format_json"]
            assert "JSON brut" in retour["instruction"] and "Markdown" in retour["instruction"]
    asyncio.run(scenario())


def test_deux_refus_et_correction_metier_restent_bornes():
    async def scenario():
        inconnu = envelopper(serialiser(PROPOSITIONS[0] | {
            "presentation": PROPOSITIONS[0]["presentation"] + " Notre terrasse vous attend."}))
        for seconde,statut in [(inconnu, "refuse"), (envelopper(BRUT), "controle_reussi")]:
            async with faux_proxy({"json": message(inconnu)}, {"json": message(seconde)}) as proxy:
                resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
                assert resultat.statut == statut and len(proxy.requetes) == 2
                assert "inconnu:hors_brief" in resultat.tentatives[0].controle.codes
                assert resultat.tentatives[0].texte_recu == inconnu
                assert resultat.publication_autorisee is False
        mauvais = envelopper(BRUT) + "\nTexte a ne pas ignorer."
        async with faux_proxy(*[{"json": message(mauvais)}] * 3) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "refuse" and len(proxy.requetes) == 2
            assert all(t.controle.codes == ("format_json",) and t.texte_recu == mauvais for t in resultat.tentatives)
    asyncio.run(scenario())


def test_reponse_http_partielle_ne_devient_pas_un_document_exploitable():
    async def scenario():
        async with faux_proxy({"json": message(envelopper(BRUT), arret="max_tokens")}) as proxy:
            resultat = await AgentRedacteur("redacteur", client(proxy), cafe_des_artisans()).executer_async(mission())
            assert resultat.statut == "echec_technique" and len(proxy.requetes) == 1
            assert resultat.tentatives[0].texte_recu is None
    asyncio.run(scenario())
