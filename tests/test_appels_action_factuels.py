from copy import deepcopy
from hashlib import sha256
from html import escape

import pytest

from src.agence.contrats import ContratInvalide
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.orchestration import (ouvrir_commande, soumettre_contenus, soumettre_plans_factuels,
                                      valider_contenus, valider_faits)
from src.agence.plans_factuels import assembler_plans_factuels
from src.agence.qualite import controler_site
from src.agence.sites import generer_site
from src.brief_client import cafe_des_artisans
from tests.test_redaction_factuelle import brut, claim, plan


def plan_sans(*ids):
    contenu = plan()
    contenu["affirmations"] = [a for a in contenu["affirmations"] if a["id"] not in ids]
    contenu["composition"] = {
        champ: [identifiant for identifiant in segments if identifiant not in ids]
        for champ, segments in contenu["composition"].items()
    }
    return brut(contenu)


def commande(pages):
    contenu = cafe_des_artisans()
    faits = [
        {"id": f"offre-{i}", "cle": "offre", "valeur": offre, "source_id": "brief"}
        for i, offre in enumerate(contenu.offres)
    ]
    faits.append({"id": "ambiance", "cle": "ambiance", "valeur": contenu.ambiance, "source_id": "brief"})
    return {
        "commande_id": "cafe",
        "commerce": {"nom": contenu.nom, "secteur": contenu.type_commerce},
        "objectif": "Présenter le café et ses offres.",
        "pages": pages,
        "faits": faits,
        "sources": [{"id": "brief", "reference": "Brief de test", "sha256": "a" * 64}],
        "exigences": [],
    }


def test_les_appels_des_plans_factuels_menent_aux_pages_du_site():
    brief = commande(["accueil", "offres"])
    offres = plan()
    offres["composition"]["titre"] = ["aOffres"]
    offres["affirmations"] = [a for a in offres["affirmations"] if a["id"] != "aNom"]
    plans = [{"page_id": "accueil", "plan": brut()}, {"page_id": "offres", "plan": brut(offres)}]
    pages, _ = assembler_plans_factuels(brief, plans)
    fichiers = generer_site(brief, pages, THEME_PAR_DEFAUT)
    libelle = escape("Découvrez le Café des Artisans.")
    titres = {p["id"]: p["titre"] for p in pages}
    for origine, cible in (("accueil", "offres"), ("offres", "accueil")):
        html = fichiers[f"{origine}.html"]
        assert f'<a class="appel-action" href="{cible}.html">{libelle}' in html
        assert f'<span class="destination-action"> — {escape(titres[cible])}</span>' in html
        assert html.count(libelle) == 1
    assert controler_site(fichiers)["conforme"]

    for destination in ("externe", "accueil", "https://example.test"):
        invalide = deepcopy(pages)
        invalide[0]["appel_action"]["cible"] = destination
        with pytest.raises(ContratInvalide):
            generer_site(brief, invalide, THEME_PAR_DEFAUT)


def test_plan_monopage_conserve_un_appel_sans_lien_interne():
    brief = commande(["accueil"])
    pages, _ = assembler_plans_factuels(brief, [{"page_id": "accueil", "plan": brut()}])
    fichiers = generer_site(brief, pages, THEME_PAR_DEFAUT)
    assert "Découvrez le Café des Artisans." in fichiers["accueil.html"]
    assert 'class="appel-action"' not in fichiers["accueil.html"]


@pytest.mark.parametrize("titre", ["Café des Artisans.", "Café  des Artisans.", "Cafe\u0301 des Artisans."])
def test_des_titres_identiques_ne_masquent_pas_les_destinations(titre):
    brief = commande(["accueil", "offres"])
    offres = plan()
    offres["affirmations"][0]["texte"] = titre
    plans = [{"page_id": "accueil", "plan": brut()}, {"page_id": "offres", "plan": brut(offres)}]
    pages, _ = assembler_plans_factuels(brief, plans)
    fichiers = generer_site(brief, pages, THEME_PAR_DEFAUT)
    for origine, cible in (("accueil", "offres"), ("offres", "accueil")):
        assert f'<a href="{cible}.html">{cible.capitalize()}</a>' in fichiers[f"{origine}.html"]
        assert f'<span class="destination-action"> — {cible.capitalize()}</span>' in fichiers[f"{origine}.html"]


def test_un_site_couvre_tous_les_faits_avec_des_pages_partielles():
    brief = commande(["accueil", "offres"])
    plans = [{"page_id": "accueil", "plan": plan_sans("aOffres")},
             {"page_id": "offres", "plan": plan_sans("aAmbiance")}]
    pages, provenance = assembler_plans_factuels(brief, plans)
    assert len(pages) == 2 and len(provenance["plans_sha256"]) == 2
    plans[1]["plan"] = plan_sans("aOffres")
    with pytest.raises(ContratInvalide, match="faits_site_non_couverts"):
        assembler_plans_factuels(brief, plans)
    altere = plan()
    altere["affirmations"][2]["references"][0]["sha256"] = "0" * 64
    plans[1]["plan"] = brut(altere)
    with pytest.raises(ContratInvalide, match="plan_factuel_non_conforme"):
        assembler_plans_factuels(brief, plans)


@pytest.mark.parametrize("dans_accroche", [False, True])
def test_une_page_separe_les_offres_et_preserve_leur_ordre_et_le_plan(dans_accroche):
    brief = commande(["accueil", "offres"])
    profil = plan()
    profil["affirmations"] = [a for a in profil["affirmations"] if a["id"] != "aOffres"]
    profil["affirmations"] += [
        claim("aPatisserie", "Des pâtisseries artisanales figurent dans l'offre.", ["offre_1"]),
        claim("aCafe", "Des cafés de spécialité figurent dans l'offre.", ["offre_0"]),
    ]
    profil["composition"]["presentation"][0:1] = ["aPatisserie", "aCafe"]
    if dans_accroche:
        profil["composition"]["accroche"].append(profil["composition"]["presentation"].pop(0))
    original = brut(profil)
    pages, provenance = assembler_plans_factuels(brief, [
        {"page_id": "accueil", "plan": brut()}, {"page_id": "offres", "plan": original}])
    assert provenance["plans_sha256"]["offres"] == sha256(original.encode()).hexdigest()
    result = generer_site(brief, pages, THEME_PAR_DEFAUT)
    html = result["offres.html"]
    assert html.index("<h2>pâtisseries artisanales</h2>") < html.index("<h2>cafés de spécialité</h2>")
    assert html.count(escape("Des pâtisseries artisanales figurent dans l'offre.")) == 1
    assert controler_site(result)["conforme"]


def test_un_libelle_de_destination_ne_constitue_pas_une_correction_du_contenu():
    brief = commande(["accueil", "offres"])
    plans = [{"page_id": page, "plan": brut()} for page in brief["pages"]]
    pages, _ = assembler_plans_factuels(brief, plans)
    for page in pages:
        page["appel_action"].pop("afficher_destination")
    dossier = ouvrir_commande(brief)
    dossier = valider_faits(dossier, "operateur", dossier["registre"]["registre_sha256"], True)
    dossier = soumettre_contenus(dossier, pages)
    dossier = valider_contenus(dossier, "operateur", dossier["pieces"]["pages_sha256"], False)
    with pytest.raises(ContratInvalide, match="contenus_inchanges"):
        soumettre_plans_factuels(dossier, dossier["dossier_sha256"], plans)


@pytest.mark.parametrize("ancien", [True, False], ids=["ancien-vers-factuel", "factuel-vers-ancien"])
def test_refus_ne_peut_etre_resoumis_avec_le_seul_changement_de_rendu(ancien):
    brief = commande(["accueil", "offres"])
    plans = [{"page_id": page, "plan": brut()} for page in brief["pages"]]
    pages, _ = assembler_plans_factuels(brief, plans)
    pages_anciennes = deepcopy(pages)
    for page in pages_anciennes:
        action = page.pop("appel_action")
        page["blocs"][-1]["texte"] += "\n" + action["texte"]
    dossier = ouvrir_commande(brief)
    dossier = valider_faits(dossier, "operateur", dossier["registre"]["registre_sha256"], True)
    dossier = soumettre_contenus(dossier, pages_anciennes if ancien else pages)
    dossier = valider_contenus(dossier, "operateur", dossier["pieces"]["pages_sha256"], False)
    with pytest.raises(ContratInvalide, match="contenus_inchanges"):
        if ancien:
            soumettre_plans_factuels(dossier, dossier["dossier_sha256"], plans)
        else:
            soumettre_contenus(dossier, pages_anciennes)
