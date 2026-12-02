"""Parcours local dans le package officiel, avec données entièrement fictives."""
from base64 import b64decode
from importlib import import_module
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZipFile
import json
import os
import shutil
import sqlite3

import pytest

from src.agence.api_locale import ClientAgenceLocal
from src.agence.contacts_clients import ApplicationContacts, BoiteContacts, router_applications
from src.agence.contrats import ContratInvalide, empreinte
from src.agence.depot_flux_web import ClientFluxWebLocal, DepotFluxWeb
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.livraison_binaire import verifier_livraison_web
from src.agence.maintenance import resoudre_incident, signaler_incident
from src.agence.orchestration import (autoriser_livraison_locale, livrer_local, ouvrir_commande,
                                      produire_site, soumettre_contenus, valider_contenus, valider_faits)
from src.agence.portail_flux import ApplicationFluxWeb, ServiceFluxPortail, router_flux
from src.agence.portail_http import ApplicationPortail, PortailPersistant
from src.agence.portail_web import ApplicationPortailWeb
from src.agence.qualite_web import controler_paquet_final, verifier_reproductibilite
from src.agence.suivi import DepotDossiers
from src.agence.web_complet import construire_site_complet, preparer_paquet_web


HOST = "localhost:8080"
PNG = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMQUDAAAACkAGE0Zn1yAAAAAElFTkSuQmCC")


def test_correction_contenus_refuses_conserve_accord_et_historique(tmp_path):
    depot = DepotDossiers(tmp_path)
    dossier = ouvrir_commande({
        "commande_id": "correction",
        "commerce": {"nom": "Commerce fictif", "secteur": "fleuriste"},
        "objectif": "Présenter l’offre", "pages": ["accueil", "offres"],
        "faits": [{"id": "offre", "cle": "offre", "valeur": "Fleurs de saison", "source_id": "client"}],
        "sources": [{"id": "client", "reference": "Déclaration fictive", "sha256": "a" * 64}],
        "exigences": [],
    })
    faits = valider_faits(dossier, "client", dossier["registre"]["registre_sha256"], True)
    pages = [
        {"id": page_id, "titre": page_id.capitalize(), "blocs": [{"titre": "Offre", "texte": "Fleurs de saison"}]}
        for page_id in ("accueil", "offres")
    ]
    soumis = soumettre_contenus(faits, pages)
    refuse = valider_contenus(soumis, "client", empreinte(pages), False)
    for etape in (dossier, faits, soumis, refuse):
        depot.enregistrer(etape, etape["version"] - 1)
    with pytest.raises(ContratInvalide, match="contenus_inchanges"):
        soumettre_contenus(refuse, pages)
    with pytest.raises(ContratInvalide, match="contenus_inchanges"):
        soumettre_contenus(refuse, list(reversed(pages)))
    correction = [{**pages[0], "titre": "Fleurs de saison"}, pages[1]]
    corrige = soumettre_contenus(refuse, correction)
    depot.enregistrer(corrige, refuse["version"])
    assert corrige["etat"] == "contenus_a_valider"
    assert corrige["accords"] == {"faits": faits["accords"]["faits"]}
    assert corrige["predecesseur_sha256"] == refuse["dossier_sha256"]
    assert depot.charger("correction", refuse["version"]) == refuse
    with pytest.raises(ContratInvalide, match="accord_invalide"):
        valider_contenus(corrige, "client", empreinte(pages), True)
    assert valider_contenus(corrige, "client", empreinte(correction), True)["etat"] == "contenus_valides"


def request(app, path, *, method="POST", body=b"", content_type="application/json", **headers):
    env = {
        "PATH_INFO": path, "REQUEST_METHOD": method, "HTTP_HOST": HOST,
        "HTTP_ORIGIN": f"http://{HOST}", "wsgi.url_scheme": "http",
        "CONTENT_TYPE": content_type, "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": BytesIO(body), "REMOTE_ADDR": "127.0.0.1",
    }
    env.update(headers)
    response = {}

    def start(status, response_headers):
        response.update(status=int(status.split()[0]), headers=dict(response_headers))

    content = b"".join(app(env, start))
    return response["status"], response["headers"], content


def test_perimetre_des_imports_canoniques():
    package = import_module("src.agence")
    names = """
        api_locale assets_site briefs contacts_clients contrats depot_flux_web design faits
        livraison livraison_binaire maintenance medias orchestration orchestration_web portail
        portail_flux portail_http portail_web publication qualite qualite_web sites
        stockage_comptes suivi web_complet
    """.split()
    for name in names:
        module = import_module(f"src.agence.{name}")
        assert Path(module.__file__).parent == Path(package.__file__).parent


@pytest.fixture(params=[False, True], ids=["chemin-usuel", "chemin-long"])
def racine_agence(tmp_path, request):
    if not request.param:
        yield tmp_path
        return

    racine = tmp_path / ("d" * max(1, 200 - len(str(tmp_path))))
    racine.mkdir()
    # The flux branch must cross the legacy Windows limit, even with a short basetemp.
    assert len(str(racine / "flux" / "commande-fictive" / ("a" * 64))) > 260
    try:
        yield racine
    finally:
        if os.name == "nt":
            racine = Path("\\\\?\\" + str(racine))
        shutil.rmtree(racine)


@pytest.mark.parametrize("acceptee", [True, False], ids=["accord", "refus"])
def test_commande_decision_et_livraison_locale(racine_agence, acceptee):
    tmp_path = racine_agence
    commande = {
        "commande_id": "commande-fictive",
        "commerce": {"nom": "Commerce fictif", "secteur": "fleuriste"},
        "objectif": "Produire un site informatif local", "pages": ["accueil", "offres"],
        "faits": [{"id": "offre", "cle": "offre", "valeur": "Fleurs de saison", "source_id": "brief"}],
        "sources": [{"id": "brief", "reference": "Déclaration fictive", "sha256": "a" * 64}],
        "exigences": ["Aucune publication externe"],
    }
    adresse = "12 rue de la Vitrine fictive"
    commande["faits"].append(
        {"id": "adresse", "cle": "adresse", "valeur": adresse, "source_id": "brief"},
    )
    pages = [
        {"id": name, "titre": name.capitalize(),
         "blocs": [{"titre": "Offre déclarée", "texte": "Fleurs de saison"}]}
        for name in commande["pages"]
    ]
    pages[1]["blocs"].append({"titre": "Adresse du commerce", "texte": adresse})
    order = commande["commande_id"]

    for name in ("sources", "flux", "livraisons", "comptes", "contacts"):
        (tmp_path / name).mkdir()
    sources = DepotDossiers(tmp_path / "sources")
    source_root = tmp_path / "sources"
    depot_flux = DepotFluxWeb(tmp_path / "flux")
    deliveries = tmp_path / "livraisons"

    config = {
        "theme": dict(THEME_PAR_DEFAUT),
        "placements": [{
            "page_id": "accueil", "media_id": "photo", "contenu": PNG,
            "texte_alternatif": "Image fictive",
            "droits": {"titulaire": "Client fictif", "licence": "Déclaration fictive",
                       "source": "Test local", "autorisation": True},
        }],
        "seo": {name: {"description": f"Description fictive {name}"} for name in commande["pages"]},
        "contact": {"page_id": "accueil", "action": "/contact"},
    }
    api = ClientAgenceLocal(sources)
    accounts = str(tmp_path / "comptes")
    secret = "Phrase fictive pour le test local"
    portal = PortailPersistant(api, accounts)
    try:
        portal.ajouter_compte("operateur", "operateur", secret, [])
        portal.ajouter_compte("client-a", "client", secret, [])
        portal.ajouter_compte("client-b", "client", secret, [])
    finally:
        portal.fermer()
    portal = PortailPersistant(api, accounts)
    try:
        sdk = ClientFluxWebLocal(sources, depot_flux, deliveries)
        service = ServiceFluxPortail(portal, sdk, {order: config})
        website = ApplicationPortailWeb(ApplicationPortail(portal, HOST), HOST)
        box = BoiteContacts(tmp_path / "contacts")
        app = router_applications(
            router_flux(website, ApplicationFluxWeb(service, HOST)),
            ApplicationContacts(box, "site-fictif", HOST),
        )

        auth = {}
        for actor in ("operateur", "client-a", "client-b"):
            status, _, response = request(app, "/api/connexion", body=json.dumps({
                "id": actor, "secret": secret,
            }).encode())
            assert status == 200
            auth[actor] = json.loads(response)

        def appel(path, payload, actor, csrf=None):
            credentials = auth[actor]
            status, _, response = request(
                app, path, body=json.dumps(payload).encode(),
                HTTP_AUTHORIZATION=f"Bearer {credentials['session']}",
                HTTP_X_CSRF_TOKEN=credentials["csrf"] if csrf is None else csrf,
            )
            return status, json.loads(response)

        def dossier(action, version, data, actor="operateur"):
            return appel("/api/executer", {"action": action, "commande_id": order,
                         "version_attendue": version, "donnees": data}, actor)

        def flux(action, vf=None, data=None, *, actor="operateur", csrf=None, version=4):
            return appel("/api/flux", {"action": action, "commande_id": order,
                         "version_dossier": version, "version_flux": vf, "donnees": data or {}}, actor, csrf)

        def telecharger(*, actor="client-a", csrf=None, version=4, vf=3, action="telecharger"):
            headers = {}
            if actor:
                credentials = auth[actor]
                headers = {"HTTP_AUTHORIZATION": f"Bearer {credentials['session']}",
                           "HTTP_X_CSRF_TOKEN": csrf if csrf is not None else credentials["csrf"]}
            return request(app, "/api/flux", body=json.dumps({
                "action": action, "commande_id": order, "version_dossier": version,
                "version_flux": vf, "donnees": {},
            }).encode(), **headers)

        status, headers, home = request(app, "/", method="GET")
        assert status == 200 and home and "Content-Security-Policy" in headers
        assert request(app, "/", method="HEAD")[2] == b""
        assert request(app, "/", method="GET", HTTP_HOST="test.invalid")[0] in (400, 403)

        incomplete = {**commande, "commerce": {"nom": "", "secteur": "fleuriste"}}
        assert appel("/api/commandes", {}, "client-a") == (200, {"commandes": []})
        assert dossier("ouvrir", 0, incomplete, "client-a")[0] == 400
        assert not list(source_root.iterdir())
        status, initial = dossier("ouvrir", 0, commande, "client-a")
        assert status == 200 and initial["version"] == 1
        assert appel("/api/commandes", {}, "client-a") == (200, {"commandes": [order]})
        assert appel("/api/commandes", {}, "client-b") == (200, {"commandes": []})
        assert appel("/api/commandes", {}, "operateur") == (200, {"commandes": None})
        assert appel("/api/commandes", {"id": "client-a"}, "client-b")[0] == 400
        assert appel("/api/commandes", {}, "client-a", auth["client-b"]["csrf"])[0] == 401
        decision_faits = {"registre_sha256": initial["dossier"]["registre"]["registre_sha256"],
                          "acceptee": True}
        assert dossier("valider_faits", 1, {**decision_faits, "auteur": "operateur"}, "client-a")[0] == 401
        assert dossier("charger", 1, {}, "client-b")[0] == 401
        assert dossier("valider_faits", 1, decision_faits)[0] == 200
        assert dossier("soumettre_contenus", 1, {"pages": pages}, "client-a")[0] == 400
        assert dossier("soumettre_contenus", 2, {"pages": pages})[0] == 200
        assert dossier("charger", 3, {}, "client-a")[1]["etat"] == "contenus_a_valider"
        status, validation = dossier("valider_contenus", 3, {"pages_sha256": empreinte(pages), "acceptee": True})
        assert status == 200 and validation["version"] == 4
        assert dossier("charger", 4, {}, "client-a") == (200, validation)
        valide = validation["dossier"]
        assert DepotDossiers(source_root).charger(order) == valide
        source_files = {p: p.read_bytes() for p in source_root.rglob("*") if p.is_file()}
        assert dossier("charger", None, {}, "client-a") == (200, validation)
        assert dossier("charger", None, {}, "client-b")[0] == 401
        assert dossier("charger", 1, {}, "client-a")[0] == 400
        assert dossier("charger", False, {}, "client-a")[0] == 400
        assert dossier("modifier_brief", None, {"commande": commande}, "client-a")[0] == 400
        assert {p: p.read_bytes() for p in source_root.rglob("*") if p.is_file()} == source_files

        package = preparer_paquet_web(construire_site_complet(valide["brief"], pages, **config))
        quality = controler_paquet_final(package, config["contact"])
        assert quality["conforme_statiquement"], quality["controles"]
        assert b"Description fictive accueil" in package["fichiers"]["accueil.html"]
        assert b'action="/contact"' in package["fichiers"]["accueil.html"]
        for page_id in commande["pages"]:
            html = package["fichiers"][f"{page_id}.html"]
            assert b'href="#principal"' in html
            assert b'<main id="principal" tabindex="-1">' in html
            assert html.count(b'aria-current="page"') == 1
            assert f'href="{page_id}.html" aria-current="page"'.encode() in html
        historique_site = construire_site_complet(valide["brief"], pages, **config, version_rendu=1)
        assert '<main><h1>' in historique_site["fichiers_textes"]["accueil.html"]
        assert 'aria-current' not in historique_site["fichiers_textes"]["accueil.html"]
        preuve_actuelle = verifier_reproductibilite(valide, config)
        preuve_historique = verifier_reproductibilite(valide, {**config, "version_rendu": 1})
        assert preuve_actuelle["reproductible"] and preuve_historique["reproductible"]
        assert preuve_actuelle["paquet_sha256"] != preuve_historique["paquet_sha256"]
        version_clavier = construire_site_complet(valide["brief"], pages, **config, version_rendu=2)
        assert 'aria-current="page"' in version_clavier["fichiers_textes"]["accueil.html"]
        assert '.contact-form form' not in version_clavier["fichiers_textes"]["assets/style.css"]
        assert b'.contact-form form' in package["fichiers"]["assets/style.css"]

        assert flux("preparer", 0, actor="client-a") == (400, {"erreur": "operation_refusee"})
        assert flux("preparer", 0, {"configuration_par_defaut": True}) == (400, {"erreur": "operation_refusee"})
        assert flux("preparer", 0, csrf=auth["client-a"]["csrf"]) == (401, {"erreur": "auth_refusee"})
        option = {"inclure_preparation": True}
        assert flux("charger", data=option) == (
            200, {"mode_preparation": "specifique", "formulaire_contact": True},
        )
        assert flux("charger", data=option, actor="client-a")[0] == 400
        assert flux("charger", data=option, version=3)[0] == 409
        assert flux("charger", data={"inclure_preparation": 1})[0] == 400
        assert not list((tmp_path / "flux").iterdir())
        status, pending = flux("preparer", 0)
        assert status == 200 and pending["paquet_sha256"] == empreinte(package["manifeste"])
        assert flux("charger", data=option) == (200, pending)
        controle = {"inclure_preparation": True, "inclure_controle": True}
        assert flux("charger", data=controle) == (200, {
            **pending, "controle_final": None,
            "medias_a_controler": [
                {"page_id": media["page_id"], "media_id": media["media_id"],
                 "droits": {cle: media["droits"][cle] for cle in ("titulaire", "licence", "source")}}
                for media in config["placements"]
            ],
        })
        assert flux("charger", actor="client-a", data=controle) == (200, pending)
        assert flux("charger", data={"inclure_controle": 1})[0] == 400
        assert "archive_disponible" not in pending
        assert telecharger(vf=1)[0] == 400
        status, headers, apercu = telecharger(action="apercu_zip", actor="operateur", vf=1)
        assert status == 200
        assert headers["Content-Disposition"] == 'attachment; filename="vitrine-a-controler.zip"'
        assert telecharger(action="apercu_zip", vf=1)[0] == 400
        assert telecharger(action="apercu_zip", actor="operateur", vf=2)[0] == 409
        assert not list(deliveries.iterdir())
        assert flux("charger", actor="client-a", version=None) == (200, pending)
        assert flux("charger", actor="client-b", version=None) == (400, {"erreur": "operation_refusee"})
        decision = {"paquet_sha256": pending["paquet_sha256"], "avis_visuel": True, "acceptee": acceptee}
        assert flux("decider", 1, decision, actor="client-a")[0] == 400
        assert flux("decider", 1, {**decision, "avis_visuel": False, "acceptee": True})[0] == 400
        assert flux("decider", 1, decision, version=3) == (409, {"erreur": "conflit_version"})
        assert flux("livrer", 1, {"livraison_id": "premature", "archive": True})[0] == 400
        assert not list(deliveries.iterdir())
        assert flux("charger", version=None) == (200, pending)
        status, decided = flux("decider", 1, decision)
        assert status == 200
        assert flux("decider", 1, decision)[0] == 409
        assert flux("charger", data=controle) == (200, {**decided, "controle_final": {
            **decision, "auteur": "operateur", "publication_autorisee": False,
        }})
        assert flux("charger", actor="client-a", data=controle) == (200, decided)
        assert telecharger(action="apercu_zip", actor="operateur", vf=2)[0] == 400
        if not acceptee:
            assert decided["etat"] == "refuse"
            assert telecharger(vf=2)[0] == 400
            assert flux("livrer", 2, {"livraison_id": "refuse", "archive": True})[0] == 400
            assert flux("charger", version=None) == (200, decided)
            versions = DepotFluxWeb(tmp_path / "flux").lister_versions(valide)
            assert [record["version_flux"] for record in versions] == [1, 2]
            assert not list(deliveries.iterdir())
            assert {p: p.read_bytes() for p in source_root.rglob("*") if p.is_file()} == source_files
            return
        assert decided["etat"] == "pret_a_livrer"
        assert flux("livrer", 2, {"livraison_id": "final", "archive": True}, actor="client-a")[0] == 400
        status, delivered = flux("livrer", 2, {"livraison_id": "final", "archive": True})
        assert status == 200 and delivered["etat"] == "livre_local"
        assert flux("livrer", 2, {"livraison_id": "final", "archive": True}) == (200, delivered)
        assert {entry.name for entry in deliveries.iterdir()} == {"final"}
        assert delivered["archive_disponible"] is True
        assert dossier("signaler_incident", 4, {"incident_id": "suivi", "categorie": "affichage",
                                               "resume": "Incident fictif"})[0] == 400
        assert flux("charger", actor="client-a", version=4) == (200, delivered)
        assert delivered["publication_effectuee"] is False
        assert not {"livraison", "repertoire", "contenu_b64"} & delivered.keys()
        stored = DepotFluxWeb(tmp_path / "flux").charger(valide)
        assert verifier_livraison_web(stored["livraison"], deliveries)
        with ZipFile(deliveries / "final" / "site.zip") as archive:
            assert {name: archive.read(name) for name in archive.namelist()} == package["fichiers"]
            assert adresse.encode() in archive.read("offres.html")
        archive_path = deliveries / "final" / "site.zip"
        archive_bytes = archive_path.read_bytes()
        status, headers, downloaded = telecharger()
        assert status == 200 and downloaded == archive_bytes
        assert apercu == archive_bytes
        assert telecharger(action="apercu_zip", actor="operateur")[0] == 400
        assert headers["Content-Type"] == "application/zip"
        assert headers["Content-Disposition"] == 'attachment; filename="site.zip"'
        assert headers["Cache-Control"] == "no-store"
        for kwargs, expected in (({"actor": "client-b"}, 400), ({"actor": None}, 401),
                                 ({"csrf": auth["client-b"]["csrf"]}, 401), ({"version": 3}, 409), ({"vf": 2}, 409)):
            status, headers, body = telecharger(**kwargs)
            assert status == expected and headers["Content-Type"].startswith("application/json")
            assert "Content-Disposition" not in headers and b"livraisons" not in body
        archive_path.write_bytes(archive_bytes[:-1] + bytes([archive_bytes[-1] ^ 1]))
        assert telecharger()[0] == 400
        archive_path.write_bytes(archive_bytes)

        contact = urlencode({
            "nom": "Personne fictive", "email": "test@example.invalid", "message": "Contact fictif",
        }).encode()

        def submit_contact(origin, body=contact):
            status, _, response = request(
                app, "/contact", body=body, content_type="application/x-www-form-urlencoded",
                HTTP_ORIGIN=origin,
            )
            return status, json.loads(response)

        assert submit_contact("http://test.invalid")[0] == 403
        assert submit_contact(f"http://{HOST}", b"nom=Incomplet")[0] == 400
        assert box.lister("site-fictif") == []
        status, first = submit_contact(f"http://{HOST}")
        assert status == 200 and first["envoi_externe_effectue"] is False
        assert submit_contact(f"http://{HOST}") == (200, first)
        assert [item["id"] for item in box.lister("site-fictif")] == [first["id"]]
        assert {p: p.read_bytes() for p in source_root.rglob("*") if p.is_file()} == source_files

        revision = {**commande, "faits": [{**commande["faits"][0], "valeur": "Bouquets sur commande"}]}
        assert dossier("modifier_brief", 3, {"commande": revision}, "client-a") == (400, {"erreur": "operation_refusee"})
        status, revise = dossier("modifier_brief", 4, {"commande": revision}, "client-a")
        assert status == 200 and revise["version"] == 5
        assert revise["etat"] == "faits_a_valider" and revise["dossier"]["accords"] == {}
        historique = revise["dossier"]["pieces"]["revision"]["archive"]
        assert historique["version"] == 4 and historique["accords"] == valide["accords"]
        assert historique["brief"]["faits"] == commande["faits"]
        assert all(fait["cle"] != "adresse" for fait in revise["dossier"]["brief"]["faits"])
        assert all(path.read_bytes() == raw for path, raw in source_files.items())
        assert telecharger()[0] == 409
        assert telecharger(version=5)[0] == 400
        assert flux("livrer", 2, {"livraison_id": "sans-accord", "archive": True}, version=5)[0] == 400
        assert {entry.name for entry in deliveries.iterdir()} == {"final"}

        assert dossier("valider_faits", 5, decision_faits)[0] == 400
        nouvelle_decision = {"registre_sha256": revise["dossier"]["registre"]["registre_sha256"], "acceptee": True}
        assert dossier("valider_faits", 5, nouvelle_decision)[0] == 200
        nouvelle_offre = revision["faits"][0]["valeur"]
        pages_revisees = [{**page, "blocs": [{"titre": "Offre déclarée", "texte": nouvelle_offre}]} for page in pages]
        assert dossier("soumettre_contenus", 6, {"pages": pages_revisees})[0] == 200
        assert dossier("valider_contenus", 7, {"pages_sha256": empreinte(pages), "acceptee": True})[0] == 400
        status, valide_revision = dossier("valider_contenus", 7, {"pages_sha256": empreinte(pages_revisees), "acceptee": True})
        assert status == 200
        status, paquet_revise = flux("preparer", 0, version=8)
        assert status == 200 and paquet_revise["paquet_sha256"] != pending["paquet_sha256"]
        assert flux("decider", 1, decision, version=8)[0] == 400
        assert flux("decider", 1, {**decision, "paquet_sha256": paquet_revise["paquet_sha256"]}, version=8)[0] == 200
        status, livre_revise = flux("livrer", 2, {"livraison_id": "final-revise", "archive": True}, version=8)
        assert status == 200 and livre_revise["archive_disponible"] is True
        status, _, zip_revise = telecharger(version=8)
        assert status == 200 and zip_revise != archive_bytes
        attendu_revise = preparer_paquet_web(
            construire_site_complet(valide_revision["dossier"]["brief"], pages_revisees, **config))
        with ZipFile(BytesIO(zip_revise)) as archive:
            assert {name: archive.read(name) for name in archive.namelist()} == attendu_revise["fichiers"]
            assert nouvelle_offre.encode() in archive.read("accueil.html")
            assert all(adresse.encode() not in archive.read(name) for name in archive.namelist() if name.endswith(".html"))
        assert telecharger()[0] == 409
        assert archive_path.read_bytes() == archive_bytes
    finally:
        portal.fermer()


def test_preparation_locale_explicite_sans_catalogue(tmp_path):
    commande = {
        "commande_id": "nouvelle-vitrine", "commerce": {"nom": "Fleuriste fictif", "secteur": "fleuriste"},
        "objectif": "Présenter une offre locale", "pages": ["accueil", "offres"],
        "faits": [{"id": "offre", "cle": "offre", "valeur": "Bouquets de saison", "source_id": "brief"}],
        "sources": [{"id": "brief", "reference": "Déclaration fictive", "sha256": "a" * 64}],
        "exigences": [],
    }
    pages = [{"id": page, "titre": page.capitalize(), "blocs": [{"titre": "Offre", "texte": "Bouquets de saison"}]}
             for page in commande["pages"]]
    pages[0]["titre"] = " " * 120 + "Accueil"
    for name in ("sources", "flux", "livraisons", "comptes", "incidents"):
        (tmp_path / name).mkdir()
    sources = DepotDossiers(tmp_path / "sources")
    depot = DepotFluxWeb(tmp_path / "flux")
    sdk = ClientFluxWebLocal(sources, depot, tmp_path / "livraisons", racine_incidents=tmp_path / 'incidents')
    with pytest.raises(ContratInvalide, match='racine_incidents_invalide'):
        ClientFluxWebLocal(sources, depot, tmp_path / 'livraisons', racine_incidents=depot.racine)
    initial = ouvrir_commande(commande)
    sources.enregistrer(initial, 0)
    with PortailPersistant(ClientAgenceLocal(sources), str(tmp_path / "comptes")) as portal:
        secret = "Phrase fictive pour le test local"
        ordre = commande["commande_id"]
        portal.ajouter_compte("operateur", "operateur", secret, [])
        portal.ajouter_compte("client-a", "client", secret, [ordre])
        portal.ajouter_compte("client-b", "client", secret, [])
        auth = {actor: portal.authentifier(actor, secret) for actor in ("operateur", "client-a", "client-b")}
        app = ApplicationFluxWeb(ServiceFluxPortail(portal, sdk, {}), HOST)

        def flux(action, version, donnees, *, actor="operateur", version_flux=0, csrf=None):
            return request(app, "/api/flux", body=json.dumps({
                "action": action, "commande_id": ordre, "version_dossier": version,
                "version_flux": version_flux, "donnees": donnees,
            }).encode(), HTTP_AUTHORIZATION=f"Bearer {auth[actor]['session']}",
                HTTP_X_CSRF_TOKEN=auth[actor]["csrf"] if csrf is None else csrf)

        choix = {"configuration_par_defaut": True}
        option = {"inclure_preparation": True}
        assert flux("preparer", 1, choix)[0] == 400
        assert flux("charger", 1, option, version_flux=None)[0] == 400
        assert not list((tmp_path / "flux").iterdir())
        faits = valider_faits(initial, "operateur", initial["registre"]["registre_sha256"], True)
        contenus = soumettre_contenus(faits, pages)
        valide = valider_contenus(contenus, "operateur", empreinte(pages), True)
        for prior, dossier in enumerate((faits, contenus, valide), 1):
            sources.enregistrer(dossier, prior)
        assert flux("preparer", 4, choix, actor="client-a")[0] == 400
        assert flux("preparer", 4, {})[0] == 400
        assert flux("preparer", 4, {"configuration_par_defaut": 1})[0] == 400
        status, _, body = flux("charger", 4, option, version_flux=None)
        assert status == 200 and json.loads(body) == {
            "mode_preparation": "standard", "formulaire_contact": False,
        }
        assert flux("charger", 4, option, actor="client-a", version_flux=None)[0] == 400
        assert not list((tmp_path / "flux").iterdir())
        status, _, body = flux("preparer", 4, choix)
        assert status == 200
        seo_attendu = {"accueil": {"description": "Fleuriste fictif — Accueil"},
                       "offres": {"description": "Fleuriste fictif — Offres"}}
        attendu = preparer_paquet_web(construire_site_complet(commande, pages, THEME_PAR_DEFAUT, [], seo_attendu))
        assert json.loads(body)["paquet_sha256"] == empreinte(attendu["manifeste"])
        assert flux("livrer", 4, {"livraison_id": "premature", "archive": True}, version_flux=1)[0] == 400
        with pytest.raises(ContratInvalide, match='livraison_indisponible'):
            sdk.charger_incidents(ordre, 4, 1)
        assert not list((tmp_path / "livraisons").iterdir())
        decision = {"paquet_sha256": empreinte(attendu["manifeste"]), "avis_visuel": True, "acceptee": True}
        assert flux("decider", 4, decision, version_flux=1)[0] == 200
        assert flux("livrer", 4, {"livraison_id": "final", "archive": True}, version_flux=2)[0] == 200
        replay_status, _, replay_body = flux("livrer", 4, {"livraison_id": "final", "archive": True}, version_flux=2)
        assert replay_status == 200
        assert json.loads(replay_body)["version_flux"] == 3
        assert flux("livrer", 4, {"livraison_id": "autre", "archive": True}, version_flux=2)[0] == 409
        status, _, raw = flux("telecharger", 4, {}, actor="client-a", version_flux=3)
        assert status == 200
        with ZipFile(BytesIO(raw)) as archive:
            assert {name: archive.read(name) for name in archive.namelist()} == attendu["fichiers"]
            assert b"<form" not in archive.read("accueil.html")
        params = (ordre, 4, 3)
        assert sdk.charger_incidents(*params) == {'revision': 0, 'incidents': []}
        opt = flux('charger', 4, {'inclure_suivi': True}, actor='client-a', version_flux=3)
        assert opt[0] == 200 and json.loads(opt[2])['suivi_zip_disponible'] is True
        signalement = {'revision_attendue': 0, 'incident_id': 'zip-mobile',
                       'categorie': 'affichage', 'resume': '🧪' * 1500}
        assert flux('signaler_incident_zip', 4, signalement, actor='client-a', version_flux=3)[0] == 400
        assert flux('signaler_incident_zip', 4, {**signalement, 'auteur': 'client-a'}, version_flux=3)[0] == 400
        statut, _, corps = flux('signaler_incident_zip', 4, signalement, version_flux=3)
        assert statut == 200 and len(corps) > 4096
        suivi = json.loads(corps)
        assert suivi['incidents'][0]['auteur'] == 'operateur'
        assert suivi['revision'] == 1
        statut, _, corps = flux('charger_incidents_zip', 4, {}, actor='client-a', version_flux=3)
        assert statut == 200 and json.loads(corps) == suivi
        assert flux('charger_incidents_zip', 4, {}, actor='client-b', version_flux=3)[0] == 400
        assert flux('charger_incidents_zip', 4, {}, actor='client-a', version_flux=3, csrf=auth['client-b']['csrf'])[0] == 401
        assert flux('signaler_incident_zip', 4, signalement, version_flux=3)[0] == 409
        with pytest.raises(ContratInvalide, match='conflit_incidents'):
            sdk.signaler_incident(*params, 0, 'autre', 'contenu', 'Conflit fictif', 'operateur')
        chemin_db = tmp_path / 'incidents' / 'incidents-zip.sqlite3'
        with sqlite3.connect(chemin_db) as connexion:
            connexion.execute("CREATE TRIGGER refuser_resolution BEFORE UPDATE ON suivi "
                              "BEGIN SELECT RAISE(ABORT, 'erreur simulee'); END")
        connexion.close()
        with pytest.raises(ContratInvalide, match='stockage_incidents_refuse'):
            sdk.resoudre_incident(*params, 1, 'zip-mobile', 'b' * 64, 'operateur')
        assert sdk.charger_incidents(*params) == suivi
        with sqlite3.connect(chemin_db) as connexion:
            connexion.execute('DROP TRIGGER refuser_resolution')
        connexion.close()
        statut, _, corps = flux('resoudre_incident_zip', 4, {'revision_attendue': 1,
            'incident_id': 'zip-mobile', 'preuve_sha256': 'b' * 64}, version_flux=3)
        assert statut == 200
        resolution = json.loads(corps)
        assert resolution['revision'] == 2 and resolution['incidents'][0]['statut'] == 'resolution_declaree'
        assert ClientFluxWebLocal(sources, depot, tmp_path / 'livraisons',
                                  racine_incidents=tmp_path / 'incidents').charger_incidents(*params) == resolution
        archive_path = tmp_path / 'livraisons' / 'final' / 'site.zip'
        archive_path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        try:
            with pytest.raises(ContratInvalide):
                sdk.signaler_incident(*params, 2, 'altere', 'affichage', 'Archive altérée', 'operateur')
        finally:
            archive_path.write_bytes(raw)
        assert sdk.charger_incidents(*params) == resolution
        assert flux('telecharger', 4, {}, actor='client-a', version_flux=3)[2] == raw
        site = produire_site(valide, THEME_PAR_DEFAUT)
        sources.enregistrer(site, 4)
        site_relu = sources.charger(ordre)
        bon = autoriser_livraison_locale(site_relu, 'operateur', empreinte(site['pieces']['site']), True)
        sources.enregistrer(bon, 5)
        historique = livrer_local(sources.charger(ordre), tmp_path / 'livraisons', 'historique')
        sources.enregistrer(historique, 6)
        incident = signaler_incident(sources.charger(ordre), 'mobile', 'affichage', 'Affichage à vérifier.', 'operateur')
        sources.enregistrer(incident, 7)
        resolu = resoudre_incident(sources.charger(ordre), 'mobile', 'b' * 64, 'operateur')
        sources.enregistrer(resolu, 8)
        assert sources.charger(ordre)['pieces']['incidents'][0]['statut'] == 'resolution_declaree'
        assert flux('telecharger', 4, {}, actor='client-a', version_flux=3)[0] == 409
        with pytest.raises(ContratInvalide, match='version_obsolete'):
            sdk.charger_incidents(*params)
        assert (tmp_path / 'livraisons' / 'final' / 'site.zip').read_bytes() == raw
