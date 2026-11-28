"""The browser representation preserves the existing local JSON contract."""
from urllib.parse import urlencode

import pytest

from src.agence.contacts_clients import ApplicationContacts, BoiteContacts
from tests.test_integration_agence_locale import HOST, request


@pytest.fixture
def contact(tmp_path):
    box = BoiteContacts(tmp_path)
    return ApplicationContacts(box, "site-fictif", HOST), box


def envoyer(app, fields, accept="text/html,application/xhtml+xml,*/*;q=0.8"):
    return request(app, "/contact", body=urlencode(fields).encode(),
                   content_type="application/x-www-form-urlencoded", HTTP_ACCEPT=accept)


def test_erreurs_ciblees_sans_perdre_la_saisie(contact):
    app, box = contact
    status, headers, body = envoyer(app, {
        "nom": " ", "email": "sans-domaine@example", "message": '</textarea><script>fictif</script>',
    })
    html = body.decode()
    assert status == 400 and headers["Content-Type"].startswith("text/html")
    assert headers["Cache-Control"] == "no-store" and headers["Vary"] == "Accept"
    for champ in ("nom", "email"):
        assert f'href="#{champ}"' in html
        assert f'aria-describedby="erreur-{champ}"' in html
    assert 'id="erreur-message"' not in html
    assert "&lt;/textarea&gt;&lt;script&gt;fictif&lt;/script&gt;" in html
    assert "<script>" not in html and "requete_invalide" not in html
    assert box.lister("site-fictif") == []


def test_contact_accepte_en_html_et_en_json(contact):
    app, box = contact
    fields = {"nom": "Personne fictive", "email": "test@example.invalid", "message": "Message fictif"}
    status, headers, body = envoyer(app, fields)
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert "Message reçu" in body.decode() and b"test@example.invalid" not in body
    status, headers, body = envoyer(app, fields, "application/json,text/html;q=0")
    assert status == 200 and headers["Content-Type"].startswith("application/json")
    assert b'"statut":"recu_localement"' in body
    assert len(box.lister("site-fictif")) == 1


def test_requete_malformee_ne_revele_pas_le_detail(contact):
    app, box = contact
    status, headers, body = envoyer(app, {"inconnu": "contenu-fictif-a-ne-pas-afficher"})
    assert status == 400 and headers["Content-Type"].startswith("text/html")
    assert b"contenu-fictif-a-ne-pas-afficher" not in body and b"requete_invalide" not in body
    assert box.lister("site-fictif") == []


def test_message_multiligne_natif_reste_intact(contact):
    app, box = contact
    fields = {"nom": "", "email": "test@example.invalid", "message": "\r\nPremière ligne\r\nSuite"}
    status, _, body = envoyer(app, fields)
    assert status == 400 and '>\n\nPremière ligne\nSuite</textarea>' in body.decode()
    fields["nom"] = "Personne fictive"
    assert envoyer(app, fields)[0] == 200
    assert box.lister("site-fictif")[0]["donnees"]["message"] == "\nPremière ligne\nSuite"
