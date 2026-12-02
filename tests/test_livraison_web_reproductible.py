"""Conformance of the accepted local delivery workflow on final packages."""
from pathlib import Path
import subprocess
import sys

import pytest

from src.agence.contrats import ContratInvalide, empreinte
from src.agence.depot_flux_web import ClientFluxWebLocal, DepotFluxWeb
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.livraison_binaire import livrer_paquet_web, verifier_livraison_web
from src.agence.orchestration import (ouvrir_commande, soumettre_contenus,
                                      valider_contenus, valider_faits)
from src.agence.orchestration_web import _validate
from src.agence.suivi import DepotDossiers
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


@pytest.fixture
def livraison_approuvee(tmp_path):
    commande = {
        "commande_id": "vitrine", "commerce": {"nom": "Atelier floral", "secteur": "fleuriste"},
        "objectif": "Présenter une offre locale", "pages": ["accueil", "offres"],
        "faits": [{"id": "offre", "cle": "offre", "valeur": "Bouquets de saison", "source_id": "brief"}],
        "sources": [{"id": "brief", "reference": "Déclaration fictive", "sha256": "a" * 64}],
        "exigences": [],
    }
    pages = [{"id": page, "titre": page.capitalize(),
              "blocs": [{"titre": "Offre", "texte": "Bouquets de saison"}]}
             for page in commande["pages"]]
    for name in ("sources", "flux", "livraisons"):
        (tmp_path / name).mkdir()
    sources = DepotDossiers(tmp_path / "sources")
    initial = ouvrir_commande(commande)
    faits = valider_faits(initial, "operateur", initial["registre"]["registre_sha256"], True)
    contenus = soumettre_contenus(faits, pages)
    valide = valider_contenus(contenus, "operateur", empreinte(pages), True)
    for prior, dossier in enumerate((initial, faits, contenus, valide)):
        sources.enregistrer(dossier, prior)
    sdk = _rouvrir(tmp_path)
    seo = {page: {"description": f"Atelier floral - {page}"} for page in commande["pages"]}
    prepare = sdk.preparer("vitrine", 4, THEME_PAR_DEFAUT, [], seo)
    apercu = sdk.apercu_zip("vitrine", 4, 1)
    sdk.decider("vitrine", 4, 1, "operateur", prepare["paquet_sha256"], True, True)
    return valide, apercu


def _rouvrir(root):
    return ClientFluxWebLocal(DepotDossiers(root / "sources"), DepotFluxWeb(root / "flux"),
                              root / "livraisons")


@pytest.mark.parametrize("etape", [
    "avant_manifeste", "pendant_page", "avant_zip", "pendant_zip", "avant_snapshot",
    "pendant_snapshot", "snapshot_vide",
])
def test_reprise_apres_arret_du_processus(tmp_path, livraison_approuvee, etape):
    _, apercu = livraison_approuvee
    programme = """
import os
from pathlib import Path
import sys
from src.agence import livraison_binaire
from src.agence.depot_flux_web import ClientFluxWebLocal, DepotFluxWeb
from src.agence.suivi import DepotDossiers
r = Path(sys.argv[1])
depot = DepotFluxWeb(r / 'flux')
client = ClientFluxWebLocal(DepotDossiers(r / 'sources'), depot, r / 'livraisons')
if sys.argv[2] in ('pendant_snapshot', 'snapshot_vide'):
    ouvrir = Path.open
    class Interruption:
        def __init__(self, path): self.path = path
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def write(self, raw):
            with ouvrir(self.path, 'xb') as sortie:
                if sys.argv[2] == 'pendant_snapshot':
                    sortie.write(raw[:len(raw) // 2])
            os._exit(79)
    def ouvrir_avec_interruption(path, mode='r', *args, **kwargs):
        if mode == 'xb' and path.name.startswith('.flux-3-'):
            return Interruption(path)
        return ouvrir(path, mode, *args, **kwargs)
    Path.open = ouvrir_avec_interruption
elif sys.argv[2] != 'avant_snapshot':
    ecrire = livraison_binaire._write_new
    def interrompre(path, raw):
        etape = sys.argv[2]
        if (etape == 'avant_manifeste' and path.name == 'manifeste.json'
                or etape == 'avant_zip' and path.name == 'site.zip'):
            os._exit(79)
        if (etape == 'pendant_page' and path.name == 'accueil.html'
                or etape == 'pendant_zip' and path.name == 'site.zip'):
            with path.open('xb') as sortie:
                sortie.write(raw[:len(raw) // 2])
            os._exit(79)
        ecrire(path, raw)
    livraison_binaire._write_new = interrompre
else:
    depot.enregistrer = lambda *args: os._exit(79)
client.livrer('vitrine', 4, 2, 'final', archive=True)
"""
    enfant = subprocess.run([sys.executable, "-B", "-c", programme, str(tmp_path), etape],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True,
                            timeout=30, check=False)
    assert enfant.returncode == 79, enfant.stderr.decode(errors="replace")
    archive_path = tmp_path / "livraisons" / "final" / "site.zip"
    assert archive_path.exists() == (etape in ("avant_snapshot", "pendant_snapshot", "snapshot_vide"))
    archive_stat = archive_path.stat() if archive_path.exists() else None
    staging = list((tmp_path / "livraisons").glob(".p2-livraison-*"))
    assert len(staging) == (0 if archive_stat is not None else 1)
    depot = DepotFluxWeb(tmp_path / "flux")
    dossier = livraison_approuvee[0]
    assert depot.charger(dossier)["version"] == 2
    branch = depot._stockage / dossier["commande_id"] / dossier["dossier_sha256"]
    snapshot_preparation = list(branch.glob(".flux-3-*.tmp"))
    assert len(snapshot_preparation) == (1 if etape in ("pendant_snapshot", "snapshot_vide") else 0)
    sdk = _rouvrir(tmp_path)
    if staging:
        with pytest.raises(ContratInvalide, match="collision_livraison"):
            sdk.livrer("vitrine", 4, 2, "final", archive=False)
        assert staging[0].is_dir()
    if etape == "pendant_page":
        page = staging[0] / "accueil.html"
        partial = page.read_bytes()
        page.write_bytes(b"contenu etranger")
        with pytest.raises(ContratInvalide, match="collision_livraison"):
            sdk.livrer("vitrine", 4, 2, "final", archive=True)
        assert page.read_bytes() == b"contenu etranger"
        page.write_bytes(partial)
    if snapshot_preparation:
        with pytest.raises(ContratInvalide, match="rapprochement_livraison_requis"):
            sdk.livrer("vitrine", 4, 2, "autre", archive=True)
        with pytest.raises(ContratInvalide, match="rapprochement_livraison_requis"):
            sdk.livrer("vitrine", 4, 2, "final", archive=False)
        assert not (tmp_path / "livraisons" / "autre").exists()
        stage = snapshot_preparation[0]
        partial = stage.read_bytes()
        stage.write_bytes(b"contenu etranger")
        with pytest.raises(ContratInvalide, match="livraison_effectuee_persistance_refusee"):
            sdk.livrer("vitrine", 4, 2, "final", archive=True)
        assert stage.read_bytes() == b"contenu etranger"
        stage.write_bytes(partial)
    livraison = sdk.livrer("vitrine", 4, 2, "final", archive=True)
    assert livraison["version"] == 3
    assert not list((tmp_path / "livraisons").glob(".p2-livraison-*"))
    assert not list(branch.glob(".flux-3-*.tmp"))
    if snapshot_preparation:
        assert (branch / "flux-3.json").read_bytes().startswith(partial)
    assert sdk.telecharger("vitrine", 4, 3) == apercu
    if archive_stat is not None:
        assert archive_path.stat().st_mtime_ns == archive_stat.st_mtime_ns
    # A caller that lost its response after snapshot persistence can replay the request.
    sdk = _rouvrir(tmp_path)
    assert sdk.livrer("vitrine", 4, 2, "final", archive=True) == livraison
    with pytest.raises(ContratInvalide, match="version_obsolete"):
        sdk.livrer("vitrine", 4, 2, "autre", archive=True)
    with pytest.raises(ContratInvalide, match="version_obsolete"):
        sdk.livrer("vitrine", 4, 2, "final", archive=False)
    archive_path.write_bytes(b"archive corrompue")
    with pytest.raises(ContratInvalide, match="archive_alteree"):
        sdk.livrer("vitrine", 4, 2, "final", archive=True)


@pytest.mark.parametrize("nom", ["site.zip", "manifeste.json", "accueil.html", "ajout"])
def test_reprise_refuse_sortie_alteree_sans_ecrasement(tmp_path, livraison_approuvee, nom, monkeypatch):
    depot = DepotFluxWeb(tmp_path / "flux")
    sdk = ClientFluxWebLocal(DepotDossiers(tmp_path / "sources"), depot, tmp_path / "livraisons")

    def echouer(*_):
        raise OSError("panne simulée")

    monkeypatch.setattr(depot, "enregistrer", echouer)
    with pytest.raises(ContratInvalide, match="livraison_effectuee_persistance_refusee"):
        sdk.livrer("vitrine", 4, 2, "final", archive=True)
    with pytest.raises(ContratInvalide, match="rapprochement_livraison_requis"):
        sdk.livrer("vitrine", 4, 2, "autre", archive=True)
    cible = tmp_path / "livraisons" / "final" / nom
    cible.write_bytes(b"contenu etranger")
    with pytest.raises(ContratInvalide, match="collision_livraison"):
        _rouvrir(tmp_path).livrer("vitrine", 4, 2, "final", archive=True)
    assert cible.read_bytes() == b"contenu etranger"
    assert depot.charger(livraison_approuvee[0])["version"] == 2


@pytest.mark.parametrize("origine", [None, "f" * 64])
def test_reprise_refuse_un_autre_producteur_meme_si_zip_identique(tmp_path, livraison_approuvee, origine):
    dossier, apercu = livraison_approuvee
    depot = DepotFluxWeb(tmp_path / "flux")
    _, paquet = _validate(depot.charger(dossier), dossier)
    racine = tmp_path / "livraisons"
    etrangere = livrer_paquet_web(paquet, racine, "final", archive=True, origine_flux_sha256=origine)
    zip_etranger = Path(etrangere["archive"]["chemin"])
    assert zip_etranger.read_bytes() == apercu
    with pytest.raises(ContratInvalide, match="collision_livraison"):
        _rouvrir(tmp_path).livrer("vitrine", 4, 2, "final", archive=True)
    assert verifier_livraison_web(etrangere, racine)
    assert depot.charger(dossier)["version"] == 2
