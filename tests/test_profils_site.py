import hashlib
import json

import pytest

from src.agence.contrats import ContratInvalide
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.qualite_web import controler_paquet_final
from src.agence.sites import generer_site
from src.agence.web_complet import construire_site_complet, preparer_paquet_web
from tests.test_appels_action_factuels import commande


@pytest.fixture
def brief_et_pages():
    brief = commande(['accueil', 'selection'])
    pages = [{
        'id': pid,
        'titre': 'Une page assez descriptive',
        'blocs': [
            {'titre': 'Rubrique', 'texte': 'Un premier paragraphe.'},
            {'titre': 'Autre rubrique', 'texte': 'Du contenu utile.'},
        ],
    } for pid in brief['pages']]
    pages[0]['appel_action'] = {
        'texte': 'Voir les offres', 'cible': 'selection', 'afficher_destination': True,
    }
    return brief, pages


@pytest.mark.parametrize('exigences', [[], ['Préserver la lisibilité'], ['mise-en-page:grille libre']])
def test_sans_profil_le_rendu_historique_reste_identique(brief_et_pages, exigences):
    brief, pages = brief_et_pages
    brief['exigences'] = exigences
    fichiers = generer_site(brief, pages, THEME_PAR_DEFAUT)
    contenu = json.dumps(fichiers, sort_keys=True, ensure_ascii=False).encode()
    assert hashlib.sha256(contenu).hexdigest() == 'af67ebcd6d352187704fc03b5a06197afbc96c197c8ffee4792ffec9c34dafce'


@pytest.mark.parametrize('profil, marqueur', [
    ('grille', 'grid-template-columns:repeat(2,minmax(0,1fr))'),
    ('editoriale', 'font-family:Georgia,serif'),
])
def test_profil_accessible_dans_le_paquet_final(brief_et_pages, profil, marqueur):
    brief, pages = brief_et_pages
    brief['exigences'] = [f'mise-en-page:{profil}']
    seo = {pid: {'description': 'Rubriques et services'} for pid in brief['pages']}
    theme = {champ: '#111111' for champ in THEME_PAR_DEFAUT}
    site = construire_site_complet(brief, pages, theme, [], seo)
    fichiers = site['fichiers_textes']
    css = fichiers['assets/style.css']
    assert marqueur in css
    assert 'background:#111111;color:#ffffff' in css
    assert 'a{color:#ffffff;' in css
    assert 'min-height:44px' in css
    html = fichiers['selection.html']
    assert '<a href="selection.html" aria-current="page">Sélection</a>' in html
    assert 'href="#principal">Aller au contenu</a>' in html
    assert '<main id="principal" tabindex="-1">' in html
    assert '<div class="rubriques"><section><h2>' in html
    assert controler_paquet_final(preparer_paquet_web(site))['conforme_statiquement']


def test_deux_profils_distincts_ensemble_sont_refuses(brief_et_pages):
    brief, pages = brief_et_pages
    brief['exigences'] = ['mise-en-page:grille', 'mise-en-page:editoriale']
    with pytest.raises(ContratInvalide, match='profil_visuel_ambigu'):
        generer_site(brief, pages, THEME_PAR_DEFAUT)
