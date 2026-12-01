"""Frozen full-document simulator cases kept outside the development corpus."""
import asyncio
from copy import deepcopy
import hashlib
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from src.agence.contrats import ContratInvalide, empreinte
from src.agence.api_locale import ClientAgenceLocal
from src.agence.depot_flux_web import ClientFluxWebLocal, DepotFluxWeb
from src.agence.design import THEME_PAR_DEFAUT
from src.agence.orchestration import ouvrir_commande, valider_contenus, valider_faits
from src.agence.portail_http import ApplicationPortail, PortailPersistant
from src.agence.suivi import DepotDossiers
from src.brief_client import BriefClient
from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages
from src.contrats import Mission
from src.redaction_factuelle import AgentRedacteurFactuel, CRITERE_FACTUEL
from src.registre_faits import RegistreFaits
from tests.proxy_simule import JETON_TEST, faux_proxy, message
from tests.test_integration_agence_locale import HOST, request


def groupes(version, empreinte_attendue):
    path = Path(__file__).with_name('data') / f'corpus_factuel_plans_independants_{version}.json'
    raw = path.read_bytes().replace(b'\r\n', b'\n')
    assert hashlib.sha256(raw).hexdigest() == empreinte_attendue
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


@pytest.mark.parametrize('groupe', groupes('v1', '564b520924392df74fd042d3458a18879e45a4cb89d06886e87c7d4a925cf595'),
                         ids=lambda groupe: groupe['id'])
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


@pytest.mark.parametrize('groupe', groupes('v2', '6cb180ac2afe76923612ee67fe68903735f96520857fe5cd712b66ea1a6e9ec8'),
                         ids=lambda groupe: groupe['id'])
@pytest.mark.parametrize('variante', ['temoin', 'positif', 'negation', 'promesse'])
def test_second_corpus_independant_preserve_les_garde_fous(groupe, variante):
    resultat = asyncio.run(evaluer(groupe, variante))
    controle = resultat.tentatives[0].controle
    assert resultat.execution_technique and controle.references_valides
    assert controle.document is not None
    assert resultat.revue_humaine_requise and not resultat.publication_autorisee
    if variante == 'temoin' and groupe['id'] == 'cannage':
        assert resultat.controles_conformes, controle.codes
    if variante in {'negation', 'promesse'}:
        assert not resultat.controles_conformes
        assert not controle.affirmations[-1].soutien_demontre


@pytest.mark.parametrize('correction', [None, 'plans', 'manuelle'], ids=['nominal', 'plans-corriges', 'saisie-manuelle'])
def test_trois_brouillons_simules_exigent_les_accords_avant_le_zip(tmp_path, correction):
    groupe = {'nom': 'Le Fil des Saisons', 'type_commerce': 'atelier de tissage',
              'offre': 'Tissage manuel de bandes décoratives en lin pour des projets textiles'}
    invitations = {
        'accueil': 'Laissez vos envies guider votre prochaine pause.',
        'offres': 'Prenez le temps de découvrir cette invitation.',
        'atelier': 'Savourez cette invitation à prendre le temps.',
    }
    plans = []
    for identifiant, invitation in invitations.items():
        resultat = asyncio.run(evaluer(groupe, 'temoin', invitation))
        assert resultat.controles_conformes, resultat.tentatives[0].controle.codes
        assert resultat.revue_humaine_requise and not resultat.publication_autorisee
        plans.append({'page_id': identifiant, 'plan': resultat.tentatives[0].texte_recu})
    assert len({item['plan'] for item in plans}) == 3

    for nom in ('dossiers', 'flux', 'livraisons', 'comptes'):
        (tmp_path / nom).mkdir()
    dossiers = DepotDossiers(tmp_path / 'dossiers')
    sdk = ClientFluxWebLocal(dossiers, DepotFluxWeb(tmp_path / 'flux'), tmp_path / 'livraisons')
    commande_id = 'atelier-tissage'
    commande = ouvrir_commande({
        'commande_id': commande_id,
        'commerce': {'nom': groupe['nom'], 'secteur': groupe['type_commerce']},
        'objectif': 'Présenter un atelier fictif et son offre', 'pages': list(invitations),
        'faits': [{'id': 'offre', 'cle': 'offre', 'valeur': groupe['offre'], 'source_id': 'declaration'},
                  {'id': 'ambiance', 'cle': 'ambiance', 'valeur': 'calme', 'source_id': 'declaration'}],
        'sources': [{'id': 'declaration', 'reference': 'Déclaration fictive', 'sha256': empreinte(groupe)}],
        'exigences': [],
    })
    dossiers.enregistrer(commande, 0)
    with PortailPersistant(ClientAgenceLocal(dossiers), str(tmp_path / 'comptes')) as portail:
        secret = 'Phrase fictive pour le test local'
        portail.ajouter_compte('operateur', 'operateur', secret, [])
        portail.ajouter_compte('client-a', 'client', secret, [commande_id])
        auth = {role: portail.authentifier(role, secret) for role in ('operateur', 'client-a')}
        app = ApplicationPortail(portail, HOST)

        def executer(action, dossier, donnees, acteur='operateur'):
            jetons = auth[acteur]
            statut, _, corps = request(app, '/api/executer', body=json.dumps({
                'action': action, 'commande_id': commande_id,
                'version_attendue': dossier['version'], 'donnees': donnees,
            }).encode(), HTTP_AUTHORIZATION=f"Bearer {jetons['session']}", HTTP_X_CSRF_TOKEN=jetons['csrf'])
            return statut, json.loads(corps)

        def requete_redaction(dossier, plans_recus=None, acteur='operateur'):
            donnees = {'dossier_sha256': dossier['dossier_sha256']}
            if plans_recus is None:
                return executer('exporter_contexte_redaction', dossier, donnees, acteur)
            return executer('soumettre_plans_factuels', dossier, {**donnees, 'plans': plans_recus}, acteur)

        assert requete_redaction(commande, plans)[0] == 400
        assert requete_redaction(commande)[0] == 400
        faits_valides = valider_faits(commande, 'operateur', commande['registre']['registre_sha256'], True)
        dossiers.enregistrer(faits_valides, 1)
        assert requete_redaction(faits_valides, plans, 'client-a')[0] == 401
        assert requete_redaction(faits_valides, acteur='client-a')[0] == 401
        assert requete_redaction(commande)[0] == 400
        assert requete_redaction({**faits_valides, 'dossier_sha256': commande['dossier_sha256']})[0] == 400
        statut, contexte = requete_redaction(faits_valides)
        assert statut == 200 and contexte['pages'] == list(invitations)
        assert contexte['dossier_sha256'] == faits_valides['dossier_sha256']
        for entree in plans:
            plan = json.loads(entree['plan'])
            assert contexte['brief_sha256'] == plan['brief_sha256']
            assert all(ref == contexte['references'][ref['id']]
                       for affirmation in plan['affirmations'] for ref in affirmation['references'])
        assert dossiers.charger(commande_id) == faits_valides
        assert requete_redaction(faits_valides, plans[:-1])[0] == 400
        assert requete_redaction(commande, plans)[0] == 400
        assert requete_redaction({**faits_valides, 'dossier_sha256': commande['dossier_sha256']}, plans)[0] == 400
        etranger = asyncio.run(evaluer({**groupe, 'nom': 'Autre atelier fictif'}, 'temoin'))
        assert requete_redaction(faits_valides, [{**plans[0], 'plan': etranger.tentatives[0].texte_recu}, *plans[1:]])[0] == 400
        plan_refuse = asyncio.run(evaluer({**groupe, 'promesse': 'Livraison gratuite demain.'}, 'promesse'))
        assert requete_redaction(faits_valides, [{**plans[0], 'plan': plan_refuse.tentatives[0].texte_recu}, *plans[1:]])[0] == 400
        assert dossiers.charger(commande_id) == faits_valides
        statut, enregistre = requete_redaction(faits_valides, list(reversed(plans)))
        assert statut == 200 and enregistre['etat'] == 'contenus_a_valider'
        soumis = enregistre['dossier']
        assert [page['id'] for page in soumis['pieces']['pages']] == list(invitations)
        provenance = soumis['pieces']['provenance_redaction']
        assert provenance['dossier_source_sha256'] == faits_valides['dossier_sha256']
        assert provenance['plans_sha256'] == {
            item['page_id']: hashlib.sha256(item['plan'].encode()).hexdigest() for item in plans
        }
        if correction:
            initial = soumis
            empreinte_initiale = initial['pieces']['pages_sha256']
            motif = 'Contenu non adapté à la clientèle visée.' if correction == 'plans' else None
            donnees_refus = {'pages_sha256': empreinte_initiale, 'acceptee': False}
            if motif:
                for invalide in (None, '', ' \t', 'début\x00fin', 'début\x7ffin', 'x' * 1001):
                    assert executer('valider_contenus', initial, {
                        **donnees_refus, 'motif': invalide,
                    }, 'client-a')[0] == 400
                assert executer('valider_contenus', initial, {
                    **donnees_refus, 'acceptee': True, 'motif': motif,
                }, 'client-a')[0] == 400
                assert executer('charger', initial, {'motif': motif}, 'client-a')[0] == 400
                assert dossiers.charger(commande_id) == initial
                borne = valider_contenus(initial, 'client-a', empreinte_initiale, False, motif='x' * 1000)
                assert borne['accords']['contenus']['motif'] == 'x' * 1000
                donnees_refus['motif'] = f' {motif} '
            statut, enregistre = executer('valider_contenus', initial, donnees_refus, 'client-a')
            assert statut == 200 and enregistre['etat'] == 'contenus_refuses'
            refuse = enregistre['dossier']
            assert refuse['accords']['contenus']['auteur'] == 'client-a'
            assert refuse['accords']['contenus']['acceptee'] is False
            assert refuse['accords']['contenus']['empreinte'] == empreinte_initiale
            assert refuse['version'] == initial['version'] + 1
            if motif:
                assert refuse['accords']['contenus']['motif'] == motif
            else:
                assert 'motif' not in refuse['accords']['contenus']
            assert refuse['pieces']['provenance_redaction'] == initial['pieces']['provenance_redaction']
            assert requete_redaction(refuse, acteur='client-a')[0] == 401
            assert requete_redaction(refuse, plans, 'client-a')[0] == 401

            ancienne_version = {**refuse, 'version': initial['version']}
            ancienne_empreinte = {**refuse, 'dossier_sha256': initial['dossier_sha256']}
            for obsolete in (ancienne_version, ancienne_empreinte):
                assert requete_redaction(obsolete)[0] == 400
                assert requete_redaction(obsolete, plans)[0] == 400
            statut, export = requete_redaction(refuse)
            assert statut == 200
            assert export == {
                **contexte,
                'version_dossier': refuse['version'],
                'dossier_sha256': refuse['dossier_sha256'],
            }
            assert requete_redaction(refuse, list(reversed(plans)))[0] == 400
            assert dossiers.charger(commande_id) == refuse

            # Reuse two verified texts but change which page receives each text.
            accueil = invitations['accueil']
            offres = invitations['offres']
            invitations['accueil'], invitations['offres'] = offres, accueil
            if correction == 'plans':
                modifies = [
                    {**plans[1], 'page_id': 'accueil'},
                    {**plans[0], 'page_id': 'offres'},
                    plans[2],
                ]
                statut, enregistre = requete_redaction(refuse, modifies)
            else:
                pages = deepcopy(refuse['pieces']['pages'])
                for page, ancien, nouveau in zip(pages[:2], (accueil, offres), (offres, accueil), strict=True):
                    for bloc in page['blocs']:
                        bloc['texte'] = bloc['texte'].replace(ancien, nouveau)
                statut, enregistre = executer('soumettre_contenus', refuse, {'pages': pages})
            assert statut == 200 and enregistre['etat'] == 'contenus_a_valider'
            soumis = enregistre['dossier']
            assert soumis['accords'] == {cle: accord for cle, accord in refuse['accords'].items() if cle != 'contenus'}
            assert soumis['registre'] == refuse['registre']
            assert soumis['predecesseur_sha256'] == refuse['dossier_sha256']
            assert soumis['evenements'][:-1] == refuse['evenements']
            assert soumis['version'] == refuse['version'] + 1
            assert dossiers.charger(commande_id, refuse['version']) == refuse
            if correction == 'plans':
                provenance = soumis['pieces']['provenance_redaction']
                assert provenance['dossier_source_sha256'] == refuse['dossier_sha256']
                assert provenance['plans_sha256'] == {
                    item['page_id']: hashlib.sha256(item['plan'].encode()).hexdigest() for item in modifies
                }
            else:
                assert 'provenance_redaction' not in soumis['pieces']
            assert executer('valider_contenus', soumis, {
                'pages_sha256': empreinte_initiale, 'acceptee': True,
            }, 'client-a')[0] == 400
            assert dossiers.charger(commande_id) == soumis

        pages = soumis['pieces']['pages']
        seo = {page['id']: {'description': f"{groupe['nom']} — {page['titre']}"} for page in pages}
        with pytest.raises(ContratInvalide, match='source_non_validee'):
            sdk.preparer(commande_id, soumis['version'], THEME_PAR_DEFAUT, [], seo)
        statut, valide = executer('valider_contenus', soumis, {
            'pages_sha256': soumis['pieces']['pages_sha256'], 'acceptee': True,
        }, 'client-a')
        assert statut == 200 and valide['etat'] == 'contenus_valides'
        assert valide['dossier']['accords']['contenus']['auteur'] == 'client-a'

    version = valide['version']
    prepare = sdk.preparer(commande_id, version, THEME_PAR_DEFAUT, [], seo)
    with pytest.raises(ContratInvalide, match='transition_interdite'):
        sdk.livrer(commande_id, version, 1, 'premature', archive=True)
    assert not list((tmp_path / 'livraisons').iterdir())
    sdk.decider(commande_id, version, 1, 'operateur', prepare['paquet_sha256'], True, True)
    sdk.livrer(commande_id, version, 2, 'final', archive=True)
    raw = sdk.telecharger(commande_id, version, 3)
    assert raw == (tmp_path / 'livraisons' / 'final' / 'site.zip').read_bytes()
    with ZipFile(BytesIO(raw)) as archive:
        for identifiant, invitation in invitations.items():
            html = archive.read(identifiant + '.html').decode('utf-8')
            assert invitation in html
            assert all(autre not in html for autre in invitations.values() if autre != invitation)
        if correction == 'plans':
            assert all(motif.encode() not in archive.read(name) for name in archive.namelist())
