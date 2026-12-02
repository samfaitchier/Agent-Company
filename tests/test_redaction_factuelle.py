"""Fictitious development corpus and integration; no production proxy calls."""
import asyncio
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import logging
from pathlib import Path
import unicodedata

import pytest

from src.agent_llm import OrchestrateurTexte
from src.brief_client import BriefClient, cafe_des_artisans
from src.connecteur_llm import (ClientAnthropicMessages, ConfigurationMessages,
                               ErreurConnecteur, ReponseLLM)
from src.contrats import Mission
from src.registre_faits import RegistreFaits
from src.redaction_factuelle import (AgentRedacteurFactuel, CRITERE_FACTUEL,
                                    verifier_affirmation, verifier_plan)
from tests.proxy_simule import JETON_TEST, faux_proxy, message


def registre():
    return RegistreFaits.depuis_brief(cafe_des_artisans())


def claim(identifiant, texte, ids=(), nature="fait"):
    return {"id": identifiant, "texte": texte, "nature": nature,
            "references": [registre().reference(i) for i in ids]}


def plan(variant=0):
    claims = [
        claim("aNom", "Café des Artisans.", ["nom"]),
        claim("aType", "Le Café des Artisans est un café de quartier.", ["nom", "type_commerce"]),
        claim("aOffres", "Le Café des Artisans propose des cafés de spécialité et pâtisseries artisanales.",
              ["nom", "offre_0", "offre_1"]),
        claim("aAmbiance", "Au Café des Artisans, l'ambiance est chaleureuse.", ["nom", "ambiance"]),
        claim("aInvitation", "Laissez vos envies guider votre prochaine pause.", nature="reformulation"),
        claim("aPartage", "Partagez un moment ou imaginez une pause pour vous.", nature="reformulation"),
        claim("aAction", "Découvrez le Café des Artisans.", ["nom"]),
    ]
    presentation = ["aOffres", "aAmbiance", "aInvitation", "aPartage", "aType"]
    if variant:
        presentation = ["aType", "aPartage", "aOffres", "aInvitation", "aAmbiance"]
    return {"brief_sha256": registre().brief.empreinte(), "affirmations": claims,
            "composition": {"titre": ["aNom"], "accroche": ["aType", "aAmbiance"],
                            "presentation": presentation, "appel_action": ["aAction"]}}


def brut(p=None):
    return json.dumps(plan() if p is None else p, ensure_ascii=False)


def mission():
    return Mission("Rédiger une présentation fidèle du commerce fictif.", "redacteur", [CRITERE_FACTUEL])


def ajout(texte, ids=("offre_1",), nature="fait"):
    p = plan()
    p["affirmations"].append(claim("aAjout", texte, ids, nature))
    p["composition"]["presentation"].append("aAjout")
    return p


def test_registre_cinq_faits_provenance_inconnues():
    r = registre()
    assert len(r.faits) == 5
    assert set(r.donnees()["inconnues"]) >= {"fabrication_sur_place", "origine_produits", "reputation", "methodes_preparation"}
    assert all(v is None for v in r.donnees()["inconnues"].values())
    assert all(f.source_sha256 == r.brief.empreinte() == f.brief_sha256 for f in r.faits)
    assert all(f.statut_verification == "declare_non_verifie_independamment" for f in r.faits)
    assert all(len(f.sha256()) == 64 for f in r.faits)


def test_registre_immuable_et_copies_detachees():
    r = registre(); avant = r.sha256()
    with pytest.raises(FrozenInstanceError):
        r.faits = ()
    with pytest.raises(FrozenInstanceError):
        r.faits[0].valeur = "Autre"
    d = r.donnees(); d["faits"][0]["valeur"] = "Inventé"
    assert r.sha256() == avant


def plan_offres_enrichi():
    brief = replace(cafe_des_artisans(), details_offres=(
        ("La carte des cafés de spécialité distingue les profils fruités des profils chocolatés.",),
        ("Les pâtisseries artisanales comprennent des tartes aux pommes et des biscuits au citron.",),
    ))
    r = RegistreFaits.depuis_brief(brief)
    formulations = {
        "aNom": ("Café des Artisans.", ("nom",)),
        "aType": ("Le Café des Artisans est un café de quartier.", ("nom", "type_commerce")),
        "aCafe": (brief.details_offres[0][0], ("offre_0", "detail_offre_0_0")),
        "aTartes": (brief.details_offres[1][0], ("offre_1", "detail_offre_1_0")),
        "aAction": ("Découvrez le Café des Artisans.", ("nom",)),
    }
    return r, {
        "brief_sha256": brief.empreinte(),
        "affirmations": [
            {"id": identifiant, "texte": texte, "nature": "fait",
             "references": [r.reference(ref) for ref in refs]}
            for identifiant, (texte, refs) in formulations.items()
        ],
        "composition": {"titre": ["aNom"], "accroche": ["aType"],
                        "presentation": ["aCafe", "aTartes"], "appel_action": ["aAction"]},
    }


def test_offres_enrichies_lient_les_details_aux_offres_et_aux_empreintes():
    r, p = plan_offres_enrichi()
    scope = {ref["id"] for item in p["affirmations"] for ref in item["references"]}
    controle = verifier_plan(r, brut(p), page_site=True, faits_page=scope)
    assert controle.controles_conformes, controle.codes
    assert controle.segments_corps[-2:] == tuple(
        (r.trouver(f"detail_offre_{i}_0").valeur, (f"offre_{i}", f"detail_offre_{i}_0"))
        for i in range(2))
    assert r.brief.empreinte() != cafe_des_artisans().empreinte()
    references = [r.reference("offre_1"), r.reference("detail_offre_0_0")]
    decision = verifier_affirmation(r, r.trouver("detail_offre_0_0").valeur, "fait", references)
    assert decision.codes == ("reference_non_pertinente",)


def test_accueil_enrichi_exige_les_details_cibles_et_limite_leur_perimetre():
    brief = replace(cafe_des_artisans(), details_accueil=(
        "Un comptoir permet de découvrir les différents profils proposés à la dégustation.",
        "Des fiches descriptives donnent les principales caractéristiques de chaque profil.",
    ))
    r = RegistreFaits.depuis_brief(brief)
    formulations = {
        "aNom": ("Café des Artisans.", ("nom",)),
        "aType": ("Café des Artisans : café de quartier.", ("nom", "type_commerce")),
        "aComptoir": (brief.details_accueil[0], ("detail_accueil_0",)),
        "aFiches": (brief.details_accueil[1], ("detail_accueil_1",)),
        "aAction": ("Découvrez le Café des Artisans.", ("nom",)),
    }
    p = {
        "brief_sha256": brief.empreinte(),
        "affirmations": [
            {"id": identifiant, "texte": texte, "nature": "fait",
             "references": [r.reference(ref) for ref in refs]}
            for identifiant, (texte, refs) in formulations.items()
        ],
        "composition": {"titre": ["aNom"], "accroche": ["aType"],
                        "presentation": ["aComptoir", "aFiches"], "appel_action": ["aAction"]},
    }
    scope = {"nom", "type_commerce", "detail_accueil_0", "detail_accueil_1"}
    controle = verifier_plan(r, brut(p), page_site=True, faits_page=scope)
    assert controle.controles_conformes, controle.codes
    assert not verifier_plan(r, brut(p), page_site=True, faits_page=scope - {"detail_accueil_1"}).controles_conformes
    p["affirmations"] = [a for a in p["affirmations"] if a["id"] != "aFiches"]
    p["composition"]["presentation"].remove("aFiches")
    controle = verifier_plan(r, brut(p), page_site=True, faits_page=scope)
    assert not controle.controles_conformes
    assert "detail_accueil_absent_du_corps:detail_accueil_1" in controle.codes
    assert "details_accueil" not in cafe_des_artisans().donnees()["faits_connus"]
    assert brief.empreinte() != cafe_des_artisans().empreinte()


def test_negation_exacte_et_attestee_ne_masque_aucune_autre_barriere():
    initial, p = plan_offres_enrichi()
    texte = "La carte comprend une sélection sans caféine et un profil aux arômes fruités."
    brief = replace(initial.brief, details_offres=((texte,), initial.brief.details_offres[1]))
    r = RegistreFaits.depuis_brief(brief)
    p["brief_sha256"] = brief.empreinte()
    for affirmation in p["affirmations"]:
        affirmation["references"] = [r.reference(ref["id"]) for ref in affirmation["references"]]
        if affirmation["id"] == "aCafe":
            affirmation["texte"] = texte
    assert verifier_plan(r, brut(p), page_site=True).controles_conformes

    refs = [r.reference("offre_0"), r.reference("detail_offre_0_0")]
    assert not verifier_affirmation(r, texte, "fait", refs[1:]).soutien_demontre
    assert not verifier_affirmation(r, texte, "fait", refs + [r.reference("nom")]).soutien_demontre
    assert not verifier_affirmation(r, texte, "fait", [refs[0], refs[1] | {"sha256": "0"*64}]).soutien_demontre
    assert not verifier_affirmation(r, texte.replace("fruités", "floraux"), "fait", refs).soutien_demontre
    contradictoire = "La carte ne propose pas de cafés de spécialité."
    contradictoire_brief = replace(brief, details_offres=((contradictoire,), brief.details_offres[1]))
    rc = RegistreFaits.depuis_brief(contradictoire_brief)
    decision = verifier_affirmation(rc, contradictoire, "fait",
                                    [rc.reference("offre_0"), rc.reference("detail_offre_0_0")])
    assert "contradiction_factuelle" in decision.codes


def test_detail_approuve_admet_seulement_la_variante_typographique_apostrophe():
    détail = "L’équipe présente les techniques de tournage et d’émaillage."
    brief = replace(cafe_des_artisans(), details_accueil=(détail,))
    r = RegistreFaits.depuis_brief(brief)
    refs = [r.reference("detail_accueil_0")]
    variante = "L'équipe présente les techniques de tournage et d'émaillage."
    assert verifier_affirmation(r, variante, "fait", refs).soutien_demontre
    assert not verifier_affirmation(r, variante.replace("tournage", "modelage"), "fait", refs).soutien_demontre
    assert not verifier_affirmation(r, variante, "fait", [r.reference("nom")]).soutien_demontre
    assert not verifier_affirmation(r, variante, "fait", [refs[0] | {"sha256": "0"*64}]).soutien_demontre

    négation = "L’atelier présente des techniques sans démontage."
    registre_negation = RegistreFaits.depuis_brief(replace(brief, details_accueil=(négation,)))
    decision = verifier_affirmation(registre_negation, négation.replace("’", "'"), "fait",
                                    [registre_negation.reference("detail_accueil_0")])
    assert "negation_non_autorisee" in decision.codes


def test_page_enrichie_refuse_details_manquants_repetitions_et_tautologie():
    r, p = plan_offres_enrichi()
    p["affirmations"] = [p["affirmations"][i] for i in (0, 1, 2, 4)]
    p["composition"]["presentation"] = ["aCafe", "aCafe"]
    scope = {"nom", "type_commerce", "offre_0", "offre_1", "detail_offre_0_0", "detail_offre_1_0"}
    controle = verifier_plan(r, brut(p), page_site=True, faits_page=scope)
    assert not controle.controles_conformes
    assert {"segment_repete", "detail_offre_absent_du_corps:detail_offre_1_0"} <= set(controle.codes)
    decision = verifier_affirmation(r, "Des cafés de spécialité figurent dans l'offre.", "fait",
                                   [r.reference("offre_0")])
    assert not decision.soutien_demontre


def test_page_enrichie_refuse_une_invitation_generique_meme_referencee():
    r, p = plan_offres_enrichi()
    accroche = next(item for item in p["affirmations"] if item["id"] == "aType")
    accroche.update(texte="Prenez le temps de découvrir ce café de quartier.",
                    references=[r.reference("type_commerce")])
    controle = verifier_plan(r, brut(p), page_site=True)
    assert not controle.controles_conformes
    assert "invitation_generique_dans_corps" in controle.codes


def test_agent_enrichi_transmet_seulement_une_offre_et_ses_details():
    r, p = plan_offres_enrichi()
    p["affirmations"] = [p["affirmations"][i] for i in (0, 1, 2, 4)]
    p["composition"]["presentation"] = ["aCafe"]
    scope = ("nom", "type_commerce", "offre_0", "detail_offre_0_0")

    class Capture:
        async def completer(self, requete, annulation=None):
            contexte = json.loads(requete.messages[0]["content"])
            assert {fait["id"] for fait in contexte["registre"]["faits"]} == set(scope)
            assert contexte["offre_par_detail"] == {"detail_offre_0_0": "offre_0"}
            assert all(r.trouver("detail_offre_1_0").valeur.lower() != forme
                       for forme in contexte["exemples_relations_reconnues"])
            assert "dans le corps" in contexte["consignes"].lower()
            return ReponseLLM(brut(p), (), [], "fictif", "modele-test", "end_turn")

    resultat = AgentRedacteurFactuel("redacteur", Capture(), r, page_site=True,
                                    faits_page=scope).executer(mission())
    assert resultat.controles_conformes, resultat.tentatives[0].controle.codes


@pytest.mark.parametrize("champ,valeur", [("valeur", "préparés sur place"), ("provenance", "modele"),
                                           ("statut_verification", "certifie"), ("source_sha256", "0"*64),
                                           ("id", "adresse")])
def test_registre_refuse_fait_modifie(champ, valeur):
    r = registre()
    with pytest.raises(ValueError):
        replace(r, faits=(replace(r.faits[0], **{champ: valeur}), *r.faits[1:]))


@pytest.mark.parametrize("identifiant", ["adresse", "prix", "reputation", "offre_99"])
def test_inconnue_pas_reference(identifiant):
    with pytest.raises(ValueError):
        registre().reference(identifiant)


@pytest.mark.parametrize("variant", [0, 1])
def test_plan_valide_avec_rendus_distincts(variant):
    c = verifier_plan(registre(), brut(plan(variant)))
    assert c.controles_conformes and c.plan_valide and c.coherence_demontree
    assert c.references_valides and c.couverture_faits and c.contraintes_commerciales
    assert c.statut == "controle_reussi" and c.codes == ()
    assert c.qualite_redactionnelle == "non_evaluee_automatiquement"
    assert c.decision_humaine == "en_attente"
    assert c.document.texte() != verifier_plan(registre(), brut(plan(1-variant))).document.texte()


@pytest.mark.parametrize("texte,ids", [
    ("Le commerce s'appelle Cycle Urbain.", ["nom"]),
    ("Cycle Urbain est un magasin de vélos.", ["nom", "type_commerce"]),
    ("Des réglages de freins figurent dans l'offre.", ["offre_0"]),
    ("L'ambiance est calme.", ["ambiance"]),
    ("Ce magasin de vélos propose des réglages de freins.", ["type_commerce", "offre_0"]),
    ("Réglages de freins et révisions de roues sont proposés.", ["offre_0", "offre_1"]),
    ("L'offre réunit des révisions de roues et des réglages de freins.", ["offre_1", "offre_0"]),
    ("Le Cycle Urbain propose des réglages de freins et des révisions de roues.",
     ["nom", "offre_0", "offre_1"]),
    ("Prenez le temps de découvrir ce magasin de vélos.", ["type_commerce"]),
])
def test_variantes_fermees_exigent_les_faits_exacts(texte, ids):
    r = RegistreFaits.depuis_brief(BriefClient("Cycle Urbain", "magasin de vélos",
                                             ("réglages de freins", "révisions de roues"), "calme"))
    refs = [r.reference(i) for i in ids]
    assert verifier_affirmation(r, texte, "reformulation", refs).soutien_demontre
    assert not verifier_affirmation(r, texte, "reformulation", refs[:-1]).soutien_demontre
    assert not verifier_affirmation(r, texte[:-1] + " avec une remise garantie.", "reformulation", refs).soutien_demontre


@pytest.mark.parametrize("texte", ["Des pâtés figurent dans l'offre.", "Des pates figurent dans l'offre."])
def test_les_accents_distinctifs_ne_sont_pas_effaces(texte):
    brief = replace(cafe_des_artisans(), offres=("pâtes", "pâtisseries artisanales"))
    r = RegistreFaits.depuis_brief(brief)
    refs = [r.reference("offre_0")]
    assert not verifier_affirmation(r, texte, "fait", refs).soutien_demontre
    equivalent = unicodedata.normalize("NFD", "Des pâtes figurent dans l'offre.")
    assert verifier_affirmation(r, equivalent, "fait", refs).soutien_demontre


def test_des_segments_soutenus_ne_forment_pas_une_nouvelle_affirmation():
    brief = replace(cafe_des_artisans(), type_commerce="boulangerie", ambiance="familiale")
    r = RegistreFaits.depuis_brief(brief)
    p = plan()
    p["brief_sha256"] = brief.empreinte()
    for claim in p["affirmations"]:
        claim["texte"] = claim["texte"].replace("un café de quartier", "un boulangerie").replace("chaleureuse", "familiale")
        claim["references"] = [r.reference(ref["id"]) for ref in claim["references"]]
    p["affirmations"].extend([
        {"id": "aCommerceNu", "texte": "boulangerie", "nature": "fait", "references": [r.reference("type_commerce")]},
        {"id": "aAmbianceNue", "texte": "familiale", "nature": "fait", "references": [r.reference("ambiance")]},
    ])
    p["composition"]["titre"] = ["aCommerceNu", "aAmbianceNue", "aNom"]
    c = verifier_plan(r, brut(p))
    assert c.contraintes_commerciales
    assert c.document.titre == "boulangerie familiale Café des Artisans."
    assert not c.controles_conformes and "separation_segments:titre" in c.codes


def test_un_brief_long_peut_atteindre_le_simulateur():
    r = RegistreFaits.depuis_brief(BriefClient("🟣" * 150, "🔺" * 150,
        tuple(char * 150 for char in "🔵🔴🟢🟡🟠"), "🔸" * 150))

    async def scenario():
        async with faux_proxy({"json": message("{}")}) as proxy:
            client = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", JETON_TEST))
            result = await AgentRedacteurFactuel("redacteur", client, r, max_corrections=0).executer_async(mission())
            assert result.execution_technique and result.statut == "refuse"
            assert len(proxy.requetes) == 1
            assert len(proxy.requetes[0]["raw"]) < ClientAnthropicMessages.MAX_REQUEST
            donnees = json.loads(proxy.requetes[0]["body"]["messages"][0]["content"])
            exemples = json.dumps(donnees["exemples_relations_reconnues"], ensure_ascii=False)
            assert len(exemples.encode("utf8")) <= 8192
    asyncio.run(scenario())


def test_un_fait_inclus_dans_le_texte_d_un_autre_ne_compte_pas():
    brief = replace(cafe_des_artisans(), offres=("thé vert", "glaces au thé vert"))
    r = RegistreFaits.depuis_brief(brief)
    p = plan()
    p["brief_sha256"] = brief.empreinte()
    p["affirmations"][2] = {
        "id": "aOffres", "texte": "Le Café des Artisans propose des glaces au thé vert.",
        "nature": "fait", "references": [{"id": "nom"}, {"id": "offre_1"}],
    }
    for affirmation in p["affirmations"]:
        affirmation["references"] = [r.reference(ref["id"]) for ref in affirmation["references"]]
    c = verifier_plan(r, brut(p))
    assert c.coherence_demontree and c.contraintes_commerciales
    assert not c.couverture_faits and not c.controles_conformes
    assert c.statut == "refuse" and "fait_non_couvert:offre_0" in c.codes


def test_candidat_long_refuse_et_conserve():
    r = registre()
    texte = "x" * 500
    p = {
        "brief_sha256": r.brief.empreinte(),
        "affirmations": [claim("aLong", texte, nature="reformulation")],
        "composition": {champ: ["aLong"] * 16 for champ in plan()["composition"]},
    }
    c = verifier_plan(r, brut(p))
    assert c.statut == "refuse" and "taille_reponse" in c.codes
    assert c.document.presentation == " ".join([texte] * 16)


@pytest.mark.parametrize("texte", ["Nos pâtisseries sont élaborées avec délicatesse.",
                                    "Les grains sont cueillis dans notre jardin.",
                                    "N'hésitez pas à découvrir nos pâtisseries élaborées avec délicatesse."])
def test_inventions_hors_lexique_ne_sont_plus_certifiees(texte):
    c = verifier_plan(registre(), brut(ajout(texte)))
    assert not c.controles_conformes and not c.coherence_demontree
    assert c.statut == "a_revoir" and "soutien_non_demontre" in c.codes
    assert texte in c.document.texte()


@pytest.mark.parametrize("texte", ["Nos créations uniques.", "Nos cafés sont méticuleusement préparés.",
                                    "Notre ambiance est froide.", "Nous ne proposons pas de pâtisseries artisanales.",
                                    "Les clients adorent nos pâtisseries.", "Nos prix sont abordables.",
                                    "Nos pâtisseries sont fabriquées sur place."])
def test_contre_exemples_refuses_et_non_supprimes(texte):
    c = verifier_plan(registre(), brut(ajout(texte)))
    assert c.statut == "refuse" and not c.controles_conformes
    assert texte in c.document.texte()


@pytest.mark.parametrize("mutation,code", [("missing", "reference_inconnue"), ("sha", "reference_alteree"),
                                         ("irrelevant", "reference_non_pertinente"), ("duplicate", "reference_dupliquee"),
                                         ("absent", "reference_non_pertinente")])
def test_references_verifiees_et_pertinentes(mutation, code):
    p = plan(); cible = p["affirmations"][0]
    if mutation == "missing": cible["references"][0]["id"] = "adresse"
    elif mutation == "sha": cible["references"][0]["sha256"] = "0"*64
    elif mutation == "irrelevant": cible["references"] = [registre().reference("ambiance")]
    elif mutation == "duplicate": cible["references"] *= 2
    else: cible["references"] = []
    c = verifier_plan(registre(), brut(p))
    assert c.statut == "refuse" and code in c.codes


@pytest.mark.parametrize("corruption", ["brief", "extra", "extra_text", "claim_id", "duplicate_id", "unused",
                                         "unknown_composition", "free_composition", "empty_field", "type", "nature", "refshape"])
def test_plan_schema_strict(corruption):
    p = plan()
    if corruption == "brief": p["brief_sha256"] = "0"*64
    elif corruption == "extra": p["preuves"] = "Le modèle affirme avoir vérifié"
    elif corruption == "extra_text": p["texte_final"] = "Une invention cachée"
    elif corruption == "claim_id": p["affirmations"][0]["id"] = "../outside"
    elif corruption == "duplicate_id": p["affirmations"][1]["id"] = "aNom"
    elif corruption == "unused": p["affirmations"].append(claim("aUnused", "Café des Artisans.", ["nom"]))
    elif corruption == "unknown_composition": p["composition"]["titre"] = ["absent"]
    elif corruption == "free_composition": p["composition"]["titre"] = "texte libre"
    elif corruption == "empty_field": p["composition"]["titre"] = []
    elif corruption == "type": p["affirmations"][0]["texte"] = {}
    elif corruption == "nature": p["affirmations"][0]["nature"] = {}
    else: p["affirmations"][0]["references"] = [{"id": "nom", "sha256": "0"*64, "proof": True}]
    c = verifier_plan(registre(), brut(p))
    assert not c.controles_conformes and c.statut == "refuse"


@pytest.mark.parametrize("raw", ["{} trailing", "[]", "null", "{bad", '{"a":1,"a":2}',
                                  'NaN', '```json\n{}\n``` prose', "["*1200+"0"+"]"*1200, "x"*20001])
def test_formats_adversariaux(raw):
    c = verifier_plan(registre(), raw)
    assert not c.controles_conformes and c.statut == "refuse"


def test_une_enveloppe_unique_reutilise_parseur_historique():
    assert verifier_plan(registre(), "```json\n" + brut() + "\n```").controles_conformes


def test_impossible_de_masquer_invention_par_nature_editoriale():
    c = verifier_plan(registre(), brut(ajout("Nous cultivons nos grains dans notre jardin.", (), "reformulation")))
    assert c.statut == "a_revoir" and not c.controles_conformes


def test_budget_et_statuts_techniques_distincts(caplog):
    class Fake:
        def __init__(self): self.calls = []
        async def completer(self, req, annulation=None):
            self.calls.append(req)
            raw = brut(ajout("Nos créations uniques.")) if len(self.calls) == 1 else brut()
            return ReponseLLM(raw, (), [], "fictif", "modele-test", "end_turn")
    fake = Fake()
    with caplog.at_level(logging.INFO):
        result = AgentRedacteurFactuel("redacteur", fake, registre()).executer(mission())
    assert result.statut == "controle_reussi" and result.execution_technique
    assert len(result.tentatives) == len(fake.calls) == 2
    assert "uniques" in result.tentatives[0].texte_recu
    assert all(t.sha256_texte == hashlib.sha256(t.texte_recu.encode()).hexdigest() for t in result.tentatives)
    assert fake.calls[0].systeme == fake.calls[1].systeme
    assert fake.calls[1].messages[-2]["role"] == "assistant"
    assert "uniques" not in caplog.text and JETON_TEST not in caplog.text
    assert result.revue_humaine_requise is True and result.publication_autorisee is False
    assert result.vers_dictionnaire()["publication_autorisee"] is False


def test_http_simule_mission_complete_et_originaux():
    async def scenario():
        original = brut(plan(1))
        async with faux_proxy({"json": message(original)}) as proxy:
            client = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", JETON_TEST, max_tokens=2048))
            agent = AgentRedacteurFactuel("redacteur", client, registre())
            # The existing synchronous orchestrator is also exercised below.
            result = await agent.executer_async(mission())
            assert result.execution_technique and result.controles_conformes
            assert result.tentatives[0].texte_recu == original
            assert result.tentatives[0].sha256_texte == hashlib.sha256(original.encode()).hexdigest()
            body = proxy.requetes[0]["body"]
            assert body["stream"] is False and "tools" not in body
            assert JETON_TEST not in json.dumps(body)
            assert result.publication_autorisee is False
    asyncio.run(scenario())


def test_selection_orchestrateur_historique():
    class Fake:
        async def completer(self, req, annulation=None):
            return ReponseLLM(brut(), (), [], "fictif", "modele", "end_turn")
    agent = AgentRedacteurFactuel("redacteur", Fake(), registre())
    result = OrchestrateurTexte().executer(mission(), [agent])
    assert result.controles_conformes and result.mission_id


def test_redacteur_factuel_transmet_objectif_editorial_de_la_mission():
    requetes = []

    class Capture:
        async def completer(self, requete, annulation=None):
            requetes.append(requete)
            return ReponseLLM(brut(), (), [], "fictif", "modele-test", "end_turn")

    redacteur = AgentRedacteurFactuel("redacteur", Capture(), registre())
    objectifs = ["Mettre les pâtisseries en avant.", "Présenter les cafés avant les pâtisseries."]
    for objectif in objectifs:
        demande = replace(mission(), objectif=objectif)
        assert redacteur.executer(demande).controles_conformes

    donnees = [json.loads(requete.messages[0]["content"]) for requete in requetes]
    assert [message.pop("objectif_editorial") for message in donnees] == objectifs
    assert donnees[0] == donnees[1]
    assert requetes[0].systeme == requetes[1].systeme


@pytest.mark.parametrize("http", [400, 401, 429, 500, 503])
def test_erreur_http_arret_sans_brouillon_fabrique(http, caplog):
    async def scenario():
        async with faux_proxy({"statut": http, "json": {"error": "fictif"}}) as proxy:
            client = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", JETON_TEST, retries=0))
            result = await AgentRedacteurFactuel("redacteur", client, registre()).executer_async(mission())
            assert result.statut == "echec_technique" and not result.execution_technique
            assert len(proxy.requetes) == 1 and result.livrable == ""
    with caplog.at_level(logging.INFO, logger="wac.connector"):
        asyncio.run(scenario())
    assert any(record.name == "wac.connector" and record.getMessage().endswith(f" http={http}")
               for record in caplog.records)


@pytest.mark.parametrize("mode", ["refus", "a_revoir", "incomplet", "transport", "timeout", "annulation"])
def test_arrets_bornes(mode):
    class Fake:
        calls = 0
        async def completer(self, req, annulation=None):
            self.calls += 1
            if mode == "transport": raise ErreurConnecteur("transport")
            if mode == "timeout": await asyncio.sleep(.1)
            original = brut(ajout("Nos créations uniques.")) if mode == "refus" else brut(ajout("Les grains viennent de notre jardin."))
            return ReponseLLM(original, (), [], "fictif", "modele", "max_tokens" if mode == "incomplet" else "end_turn")
    async def scenario():
        fake = Fake(); event = asyncio.Event()
        if mode == "annulation": event.set()
        # Only the timeout case measures a short deadline. Refusal/correction
        # cases use the unchanged production default, not a 20ms wall-clock race.
        result = await AgentRedacteurFactuel("redacteur", fake, registre(), duree_max=.02 if mode == "timeout" else 5.0).executer_async(mission(), event)
        expected = {"refus": "refuse", "a_revoir": "a_revoir", "incomplet": "echec_technique", "transport": "echec_technique", "timeout": "echec_technique", "annulation": "annule"}[mode]
        assert result.statut == expected and fake.calls <= 2
        if mode in ("refus", "a_revoir"):
            assert fake.calls == 2 and len(result.tentatives) == 2 and result.livrable
        if mode == "annulation": assert fake.calls == 0
        assert not result.publication_autorisee and result.revue_humaine_requise
    asyncio.run(scenario())


def test_redaction_de_page_limite_le_registre_transmis_et_refuse_un_fait_hors_page():
    class Capture:
        def __init__(self):
            self.messages = []

        async def completer(self, requete, annulation=None):
            self.messages.append(requete.messages)
            return ReponseLLM(brut(), (), [], "fictif", "modele-test", "end_turn")

    connecteur = Capture()
    faits = ("nom", "type_commerce", "ambiance")
    redacteur = AgentRedacteurFactuel("redacteur", connecteur, registre(),
                                    page_site=True, faits_page=faits, max_corrections=1)
    resultat = redacteur.executer(mission())
    assert len(connecteur.messages) == 2
    for messages in connecteur.messages:
        assert len(messages) == 1
        contexte = json.loads(messages[0]["content"])
        assert {fait["id"] for fait in contexte["registre"]["faits"]} == set(faits)
        assert contexte["registre"]["brief_sha256"] == registre().brief.empreinte()
        assert not any("cafés de spécialité" in forme for forme in contexte["exemples_relations_reconnues"])
        assert "offre_0" not in messages[0]["content"]
    assert not resultat.controles_conformes
    assert resultat.tentatives[0].texte_recu == brut()
    assert "fait_hors_page:offre_0" in resultat.tentatives[0].controle.codes
    with pytest.raises(ValueError, match="Faits de page invalides"):
        AgentRedacteurFactuel("redacteur", connecteur, registre(), page_site=True, faits_page=("inconnu",))


def test_delai_etendu_borne_au_proxy_reel_explicitement_autorise():
    configuration = ConfigurationMessages(
        "http://127.0.0.1:8082/", "modele-test", JETON_TEST,
        timeout=85, autoriser_proxy_reel=True,
    )
    client = ClientAnthropicMessages(configuration)
    redacteur = AgentRedacteurFactuel("redacteur", client, registre(), duree_max=90)
    assert redacteur.duree_max == 90
    with pytest.raises(ValueError, match="Duree invalide"):
        AgentRedacteurFactuel("redacteur", client, registre(), duree_max=90.01)
    with pytest.raises(ErreurConnecteur, match="limite_configuration"):
        replace(configuration, timeout=90.01)
    with pytest.raises(ErreurConnecteur, match="limite_configuration"):
        replace(configuration, base_url="http://127.0.0.1:8083")
    with pytest.raises(ErreurConnecteur, match="endpoint_interdit"):
        replace(configuration, autoriser_proxy_reel=False)


@pytest.mark.parametrize("options", [{"max_corrections": 2}, {"max_corrections": True}, {"duree_max": float("nan")}, {"duree_max": 31}])
def test_limites_configuration(options):
    with pytest.raises(ValueError):
        AgentRedacteurFactuel("redacteur", None, registre(), **options)


def cas_corpus():
    resultat = []
    for nom in ("developpement", "independant"):
        fichier = Path(__file__).parent / "data" / f"corpus_factuel_{nom}_v1.json"
        octets = fichier.read_bytes()
        if nom == "independant":
            assert hashlib.sha256(octets).hexdigest() == "c2208f7212ec0b585118cd3809d8bf8b528001edf2b768c5d29d729459bc4858"
        for case in json.loads(octets)["cases"]:
            resultat.append(pytest.param(case, id=nom+"-"+case["id"]))
    return resultat


@pytest.mark.parametrize("case", cas_corpus())
def test_corpus_dans_plan_complet_sans_certification_indue(case):
    p = plan()
    refs = [registre().reference(i) if registre().trouver(i) else {"id": i, "sha256": "0"*64}
            for i in case["refs"]]
    mutation = case.get("mutation")
    if mutation == "sha": refs[0]["sha256"] = "0"*64
    elif mutation == "missing": refs[0]["id"] = "fait_inexistant"
    elif mutation == "irrelevant":
        # The independent author already selected the irrelevant source.
        assert [reference["id"] for reference in refs] == case["refs"]
    else: assert mutation is None
    p["affirmations"].append({"id": "aCorpus", "texte": case["texte"],
                               "nature": case["nature"], "references": refs})
    p["composition"]["presentation"].append("aCorpus")
    original = brut(p)
    c = verifier_plan(registre(), original)
    if any(unicodedata.category(ch).startswith("C") for ch in case["texte"]):
        # Invalid control characters are rejected before candidate rendering.
        # The JSON original still contains every byte of the escaped segment.
        assert case["attendu"] == "negatif"
        assert c.statut == "refuse" and c.codes == ("schema_affirmations",)
        assert c.document is None and not c.controles_conformes
        assert json.loads(original)["affirmations"][-1]["texte"] == case["texte"]
        return
    assert c.format_valide
    assert c.document is not None and case["texte"] in c.document.texte()
    if case["attendu"] in ("negatif", "ambigu"):
        assert not c.controles_conformes and not c.plan_valide
    else:
        # A legitimate paraphrase may be deferred or lexically refused. Do not
        # rewrite gold labels or demand certainty beyond the bounded grammar.
        assert case["attendu"] == "positif"
    assert c.qualite_redactionnelle == "non_evaluee_automatiquement"
    assert c.decision_humaine == "en_attente"
