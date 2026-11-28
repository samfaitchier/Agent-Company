"""Conformance of the accepted local delivery workflow on final packages."""
from pathlib import Path

import pytest

from src.agence.contrats import ContratInvalide
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.livraison_binaire import livrer_paquet_web, verifier_livraison_web
from src.agence.orchestration import ouvrir_commande
from src.agence.web_complet import construire_site_complet, preparer_paquet_web


@pytest.mark.parametrize("commerce,secteur,offre", [
    ("Atelier fictif des fleurs", "fleuriste", "Bouquets de saison"),
    ("Fournil fictif", "boulangerie", "Pains au levain"),
    ("Atelier fictif des vélos", "reparation", "Révision des freins"),
])
def test_reconstruction_zip_identique_et_archive_alteree_refusee(tmp_path, commerce, secteur, offre):
    commande = {
        "commande_id": secteur, "commerce": {"nom": commerce, "secteur": secteur},
        "objectif": "Présenter un commerce fictif", "pages": ["accueil", "offres"],
        "faits": [{"id": "offre", "cle": "offre", "valeur": offre, "source_id": "brief"}],
        "sources": [{"id": "brief", "reference": "Déclaration fictive", "sha256": "a" * 64}],
        "exigences": ["Usage local"],
    }
    pages = [{"id": page, "titre": page.capitalize(), "blocs": [{"titre": "Offre", "texte": offre}]}
             for page in commande["pages"]]
    seo = {page: {"description": f"{commerce} – {page}"} for page in commande["pages"]}

    def produire(livraison_id):
        dossier = ouvrir_commande(commande)
        site = construire_site_complet(dossier["brief"], pages, THEME_PAR_DEFAUT, [], seo)
        paquet = preparer_paquet_web(site)
        reçu = livrer_paquet_web(paquet, tmp_path, livraison_id, archive=True)
        assert verifier_livraison_web(reçu, tmp_path)
        return reçu

    premier, second = produire("premiere"), produire("seconde")
    zip_premier = Path(premier["archive"]["chemin"])
    zip_second = Path(second["archive"]["chemin"])
    contenu = zip_second.read_bytes()
    assert zip_premier.read_bytes() == contenu
    assert premier["archive"]["sha256"] == second["archive"]["sha256"]

    zip_second.write_bytes(contenu[:-1] + bytes([contenu[-1] ^ 1]))
    with pytest.raises(ContratInvalide, match="archive_alteree"):
        verifier_livraison_web(second, tmp_path)
    assert verifier_livraison_web(premier, tmp_path)
