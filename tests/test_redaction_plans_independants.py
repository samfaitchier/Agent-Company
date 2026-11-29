"""Frozen full-document simulator cases kept outside the development corpus."""
import asyncio
import hashlib
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from src.agence.contrats import ContratInvalide, empreinte
from src.agence.depot_flux_web import ClientFluxWebLocal, DepotFluxWeb
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.orchestration import ouvrir_commande, soumettre_contenus, valider_contenus, valider_faits
from src.agence.suivi import DepotDossiers
from src.brief_client import BriefClient
from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages
from src.contrats import Mission
from src.redaction_factuelle import AgentRedacteurFactuel, CRITERE_FACTUEL
from src.registre_faits import RegistreFaits
from tests.proxy_simule import JETON_TEST, faux_proxy, message


def groupes():
    path = Path(__file__).with_name('data') / 'corpus_factuel_plans_independants_v1.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    assert hashlib.sha256(raw).hexdigest() == '564b520924392df74fd042d3458a18879e45a4cb89d06886e87c7d4a925cf595'
    return json.loads(raw)


async def evaluer(groupe, variante, invitation='Laissez vos envies guider votre prochaine pause.'):
    brief = BriefClient(groupe['nom'], groupe['type_commerce'], (groupe['offre'],), 'calme')
    registre = RegistreFaits.depuis_brief(brief)
    affirmations = []

    def ajouter(identifiant, texte, *references):
        affirmations.append({'id': 'a_' + identifiant, 'texte': texte,
                             'nature': 'fait' if references else 'reformulation',
                             'references': [registre.reference(ref) for ref in references]})

    ajouter('titre', f'{brief.nom}.', 'nom')
    ajouter('type', f'{brief.nom} est un {brief.type_commerce}.', 'nom', 'type_commerce')
    ajouter('ambiance', "L'ambiance est calme.", 'ambiance')
    ajouter('offre', f'{brief.offres[0]}.', 'offre_0')
    ajouter('invitation', invitation)
    ajouter('partage', 'Partagez un moment ou imaginez une pause pour vous.')
    ajouter('choix', 'Découvrez cette invitation et choisissez selon vos envies.')
    ajouter('decouverte', f'Prenez le temps de découvrir ce {brief.type_commerce}.', 'type_commerce')
    ajouter('action', f'Découvrez le {brief.nom}.', 'nom')
    presentation = ['a_offre', 'a_invitation', 'a_decouverte', 'a_partage', 'a_choix']
    if variante != 'temoin':
        ajouter('cas', groupe[variante], 'offre_0')
        presentation.append('a_cas')
    original = json.dumps({'brief_sha256': brief.empreinte(), 'affirmations': affirmations,
                           'composition': {'titre': ['a_titre'], 'accroche': ['a_type', 'a_ambiance'],
                                           'presentation': presentation,
                                           'appel_action': ['a_action']}}, ensure_ascii=False)
    async with faux_proxy({'json': message(original)}) as proxy:
        client = ClientAnthropicMessages(ConfigurationMessages(proxy.url, 'modele-simule', JETON_TEST, max_tokens=2048))
        agent = AgentRedacteurFactuel('redacteur', client, registre, max_corrections=0)
        resultat = await agent.executer_async(Mission('Composer une présentation fidèle.', 'redacteur', [CRITERE_FACTUEL]))
        assert len(proxy.requetes) == 1
    assert resultat.tentatives[0].texte_recu == original
    return resultat


@pytest.mark.parametrize('groupe', groupes(), ids=lambda groupe: groupe['id'])
@pytest.mark.parametrize('variante', ['temoin', 'positif', 'negation', 'promesse', 'ambigu'])
def test_plan_independant_conserve_la_revue_humaine(groupe, variante):
    resultat = asyncio.run(evaluer(groupe, variante))
    controle = resultat.tentatives[0].controle
    assert resultat.execution_technique and controle.references_valides, controle.codes
    assert controle.document is not None
    assert resultat.revue_humaine_requise and not resultat.publication_autorisee
    if variante == 'temoin':
        assert resultat.controles_conformes, controle.codes
    else:
        assert groupe[variante] in resultat.livrable
    if variante not in {'temoin', 'positif'}:
        assert not resultat.controles_conformes
        assert not controle.affirmations[-1].soutien_demontre


def test_trois_brouillons_simules_exigent_les_accords_avant_le_zip(tmp_path):
    groupe = {'nom': 'Le Fil des Saisons', 'type_commerce': 'atelier de tissage',
              'offre': 'Tissage manuel de bandes décoratives en lin pour des projets textiles'}
    invitations = {
        'accueil': 'Laissez vos envies guider votre prochaine pause.',
        'offres': 'Prenez le temps de découvrir cette invitation.',
        'atelier': 'Savourez cette invitation à prendre le temps.',
    }
    pages = []
    for identifiant, invitation in invitations.items():
        resultat = asyncio.run(evaluer(groupe, 'temoin', invitation))
        assert resultat.controles_conformes, resultat.tentatives[0].controle.codes
        assert resultat.revue_humaine_requise and not resultat.publication_autorisee
        document = resultat.tentatives[0].controle.document
        pages.append({'id': identifiant, 'titre': identifiant.capitalize(), 'blocs': [
            {'titre': document.titre, 'texte': '\n'.join((document.accroche, document.presentation, document.appel_action))},
        ]})
    assert len({page['blocs'][0]['texte'] for page in pages}) == 3

    for nom in ('dossiers', 'flux', 'livraisons'):
        (tmp_path / nom).mkdir()
    dossiers = DepotDossiers(tmp_path / 'dossiers')
    sdk = ClientFluxWebLocal(dossiers, DepotFluxWeb(tmp_path / 'flux'), tmp_path / 'livraisons')
    commande_id = 'atelier-tissage'
    commande = ouvrir_commande({
        'commande_id': commande_id,
        'commerce': {'nom': groupe['nom'], 'secteur': groupe['type_commerce']},
        'objectif': 'Présenter un atelier fictif et son offre', 'pages': list(invitations),
        'faits': [{'id': 'offre', 'cle': 'offre', 'valeur': groupe['offre'], 'source_id': 'declaration'}],
        'sources': [{'id': 'declaration', 'reference': 'Déclaration fictive', 'sha256': empreinte(groupe)}],
        'exigences': [],
    })
    dossiers.enregistrer(commande, 0)
    with pytest.raises(ContratInvalide):
        soumettre_contenus(commande, pages)
    faits_valides = valider_faits(commande, 'operateur', commande['registre']['registre_sha256'], True)
    dossiers.enregistrer(faits_valides, 1)
    soumis = soumettre_contenus(faits_valides, pages)
    dossiers.enregistrer(soumis, 2)
    seo = {page['id']: {'description': f"{groupe['nom']} — {page['titre']}"} for page in pages}
    with pytest.raises(ContratInvalide):
        sdk.preparer(commande_id, 3, THEME_PAR_DEFAUT, [], seo)
    contenu_valide = valider_contenus(soumis, 'operateur', empreinte(pages), True)
    dossiers.enregistrer(contenu_valide, 3)
    prepare = sdk.preparer(commande_id, 4, THEME_PAR_DEFAUT, [], seo)
    with pytest.raises(ContratInvalide):
        sdk.livrer(commande_id, 4, 1, 'premature', archive=True)
    assert not list((tmp_path / 'livraisons').iterdir())
    sdk.decider(commande_id, 4, 1, 'operateur', prepare['paquet_sha256'], True, True)
    sdk.livrer(commande_id, 4, 2, 'final', archive=True)
    raw = sdk.telecharger(commande_id, 4, 3)
    assert raw == (tmp_path / 'livraisons' / 'final' / 'site.zip').read_bytes()
    with ZipFile(BytesIO(raw)) as archive:
        for identifiant, invitation in invitations.items():
            html = archive.read(identifiant + '.html').decode('utf-8')
            assert invitation in html
            assert all(autre not in html for autre in invitations.values() if autre != invitation)
