"""Business lifecycle with explicit human gates bound to exact artifact hashes.

Data envelopes provide consistency, not authentication against a malicious host.
No network or model call; deployment never follows a local delivery approval.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import re
from .briefs import analyser_commande
from .faits import construire_registre
from .contrats import ContratInvalide, empreinte, identifiant, enveloppe, texte
from .design import THEME_PAR_DEFAUT, controler_palette
from .sites import generer_site
from .qualite import controler_site
from .livraison import preparer_livraison
from .plans_factuels import assembler_plans_factuels, registre_redaction


def _ouvrir(dossier):
    enveloppe(dossier, {'commande_id', 'version', 'etat', 'brief', 'registre', 'pieces', 'accords', 'evenements', 'dossier_sha256', 'predecesseur_sha256'})
    if (type(dossier['version']) is not int or dossier['version'] < 1
            or type(dossier['etat']) is not str
            or type(dossier['pieces']) is not dict or type(dossier['accords']) is not dict
            or type(dossier['evenements']) is not list or len(dossier['evenements']) != dossier['version']
            or not 1 <= len(dossier['evenements']) <= 2048
            or dossier['etat'] not in {'faits_a_valider', 'faits_valides', 'faits_refuses', 'contenus_a_valider',
                'contenus_valides', 'contenus_refuses', 'site_controle', 'site_refuse', 'livrable_local', 'livre_local'}
            or dossier['dossier_sha256'] != empreinte({k:v for k,v in dossier.items() if k != 'dossier_sha256'})
            or dossier['registre'] != construire_registre(dossier['brief'])
            or dossier['commande_id'] != dossier['brief']['commande_id']):
        raise ContratInvalide('dossier_altere')
    previous = dossier['predecesseur_sha256']
    if (dossier['version'] == 1 and previous is not None) or (dossier['version'] > 1
            and (type(previous) is not str or not re.fullmatch('[a-f0-9]{64}', previous))):
        raise ContratInvalide('predecesseur_invalide')
    for i, event in enumerate(dossier['evenements'], 1):
        enveloppe(event, {'sequence', 'action', 'etat', 'auteur', 'timestamp'})
        if type(event['sequence']) is not int or event['sequence'] != i:
            raise ContratInvalide('historique_invalide')
        identifiant(event['auteur']); identifiant(event['action']); identifiant(event['etat'])
    if dossier['evenements'][-1]['etat'] != dossier['etat']: raise ContratInvalide('etat_incoherent')
    stage = dossier['etat']; pieces = dossier['pieces']; accords = dossier['accords']
    if stage not in {'faits_a_valider', 'faits_refuses'}:
        _accord(accords.get('faits'), dossier['registre']['registre_sha256'], True)
    if stage in {'contenus_a_valider', 'contenus_valides', 'contenus_refuses', 'site_controle', 'site_refuse', 'livrable_local', 'livre_local'}:
        if not {'pages', 'pages_sha256'} <= set(pieces) or pieces['pages_sha256'] != empreinte(pieces['pages']):
            raise ContratInvalide('pieces_incompletes')
        generer_site(dossier['brief'], pieces['pages'], THEME_PAR_DEFAUT)
    if stage in {'contenus_valides', 'site_controle', 'site_refuse', 'livrable_local', 'livre_local'}:
        _accord(accords.get('contenus'), pieces['pages_sha256'], True)
    if stage in {'site_controle', 'site_refuse', 'livrable_local', 'livre_local'}:
        if not {'site', 'controle', 'theme'} <= set(pieces) or type(pieces['controle']) is not dict:
            raise ContratInvalide('pieces_incompletes')
        site_attendu = generer_site(dossier['brief'], pieces['pages'], pieces['theme'])
        if pieces['site'] != site_attendu:
            raise ContratInvalide('rendu_altere')
        if pieces['controle'] != controler_site(site_attendu): raise ContratInvalide('controle_altere')
    if stage in {'livrable_local', 'livre_local'}:
        approval = accords.get('livraison')
        if (type(approval) is not dict or approval.get('empreinte') != empreinte(pieces['site'])
                or approval.get('publication_autorisee') is not False or approval.get('avis_visuel_fourni') is not True):
            raise ContratInvalide('accord_invalide')
    if stage == 'livre_local':
        delivery = pieces.get('livraison')
        enveloppe(delivery, {'livraison_id', 'repertoire', 'fichiers', 'publication_effectuee'})
        identifiant(delivery['livraison_id'])
        if (type(delivery['repertoire']) is not str or not delivery['repertoire']
                or delivery['publication_effectuee'] is not False or type(delivery['fichiers']) is not list):
            raise ContratInvalide('livraison_invalide')
        records = {}
        for item in delivery['fichiers']:
            enveloppe(item, {'chemin', 'sha256', 'taille'})
            if type(item['chemin']) is not str or item['chemin'] in records or type(item['taille']) is not int:
                raise ContratInvalide('livraison_invalide')
            records[item['chemin']] = (item['sha256'], item['taille'])
        expected = {name: (hashlib.sha256(raw.encode('utf8')).hexdigest(), len(raw.encode('utf8')))
                    for name, raw in pieces['site'].items()}
        if records != expected: raise ContratInvalide('livraison_alteree')
    if 'incidents' in pieces:
        from .maintenance import _valider_incidents
        _valider_incidents(pieces['incidents'])
    return deepcopy(dossier)


def _accord(accord, digest, accepted):
    if (type(accord) is not dict or accord.get('empreinte') != digest or accord.get('acceptee') is not accepted):
        raise ContratInvalide('accord_invalide')
    identifiant(accord.get('auteur'))


def _fin(dossier, action, etat, auteur='systeme'):
    identifiant(auteur)
    if len(dossier['evenements']) >= 2048: raise ContratInvalide('historique_plein')
    dossier['predecesseur_sha256'] = dossier.get('dossier_sha256')
    dossier['version'] += 1; dossier['etat'] = etat
    dossier['evenements'].append({'sequence': len(dossier['evenements'])+1, 'action': action,
        'etat': etat, 'auteur': auteur, 'timestamp': datetime.now(timezone.utc).isoformat()})
    dossier['dossier_sha256'] = empreinte({k:v for k,v in dossier.items() if k != 'dossier_sha256'})
    return dossier


def _etat(dossier, *attendus):
    if dossier['etat'] not in attendus: raise ContratInvalide('transition_interdite')


def ouvrir_commande(commande):
    result = analyser_commande(commande)
    if not result['valide']: raise ContratInvalide('brief_incomplet')
    brief = result['brief']
    return _fin({'commande_id': brief['commande_id'], 'version': 0, 'brief': brief,
        'registre': construire_registre(brief), 'pieces': {}, 'accords': {}, 'evenements': []},
        'commande_enregistree', 'faits_a_valider')


def valider_faits(dossier, auteur, registre_sha256, acceptee):
    d = _ouvrir(dossier); _etat(d, 'faits_a_valider')
    if type(acceptee) is not bool or registre_sha256 != d['registre']['registre_sha256']:
        raise ContratInvalide('accord_invalide')
    d['accords']['faits'] = {'empreinte': registre_sha256, 'auteur': identifiant(auteur), 'acceptee': acceptee,
                             'portee': 'declarations_client_non_verifiees_exterieurement'}
    return _fin(d, 'decision_faits', 'faits_valides' if acceptee else 'faits_refuses', auteur)


def soumettre_contenus(dossier, pages):
    d = _ouvrir(dossier); _etat(d, 'faits_valides', 'contenus_refuses')
    if d['etat'] == 'faits_valides':
        return _soumettre_pages(d, pages)
    _accord(d['accords'].get('contenus'), d['pieces']['pages_sha256'], False)
    precedentes = d['pieces']['pages']
    # The rejected proposal and decision remain in the predecessor snapshot.
    del d['accords']['contenus']
    d['pieces'].pop('provenance_redaction', None)
    corrige = _soumettre_pages(d, pages)
    if _contenus_identiques(precedentes, corrige['pieces']['pages']):
        raise ContratInvalide('contenus_inchanges')
    return corrige


def _texte_page(page):
    vue = deepcopy(page)
    action = vue.pop('appel_action', None)
    if action is not None:
        vue['blocs'][-1]['texte'] += '\n' + action['texte']
    return vue


def _contenus_identiques(precedentes, proposees):
    nouvelles = {page['id']: page for page in proposees}
    for ancienne in precedentes:
        nouvelle = nouvelles[ancienne['id']]
        if ancienne == nouvelle:
            continue
        if 'appel_action' in ancienne and 'appel_action' in nouvelle:
            # The destination label is a rendering change, not a resubmission.
            gauche, droite = deepcopy(ancienne), deepcopy(nouvelle)
            gauche['appel_action'].pop('afficher_destination', None)
            droite['appel_action'].pop('afficher_destination', None)
            if gauche != droite:
                return False
            continue
        # Compare with the old text shape only when moving between formats.
        if ('appel_action' in ancienne) == ('appel_action' in nouvelle):
            return False
        if _texte_page(ancienne) != _texte_page(nouvelle):
            return False
    return True


def soumettre_plans_factuels(dossier, dossier_sha256, plans):
    d = _ouvrir(dossier); _etat(d, 'faits_valides', 'contenus_refuses')
    if d['dossier_sha256'] != dossier_sha256:
        raise ContratInvalide('dossier_obsolete')
    if d['etat'] == 'faits_valides':
        pages, preuves = assembler_plans_factuels(d['brief'], plans)
        d['pieces']['provenance_redaction'] = {**preuves, 'dossier_source_sha256': dossier_sha256}
        return _soumettre_pages(d, pages)
    # contenus_refuses: recover from rejected factual plans, like soumettre_contenus.
    _accord(d['accords'].get('contenus'), d['pieces']['pages_sha256'], False)
    precedentes = d['pieces']['pages']
    empreintes_precedentes = d['pieces'].get('provenance_redaction', {}).get('plans_sha256')
    # The rejected proposal and decision remain in the predecessor snapshot.
    del d['accords']['contenus']
    d['pieces'].pop('provenance_redaction', None)
    pages, preuves = assembler_plans_factuels(d['brief'], plans)
    d['pieces']['provenance_redaction'] = {**preuves, 'dossier_source_sha256': dossier_sha256}
    corrige = _soumettre_pages(d, pages)
    if preuves['plans_sha256'] == empreintes_precedentes or _contenus_identiques(precedentes, corrige['pieces']['pages']):
        raise ContratInvalide('contenus_inchanges')
    return corrige


def exporter_contexte_redaction(dossier, dossier_sha256):
    d = _ouvrir(dossier); _etat(d, 'faits_valides', 'contenus_refuses')
    if d['dossier_sha256'] != dossier_sha256:
        raise ContratInvalide('dossier_obsolete')
    registre = registre_redaction(d['brief'])
    return {'commande_id': d['commande_id'], 'version_dossier': d['version'],
            'dossier_sha256': dossier_sha256, 'brief_sha256': registre.brief.empreinte(),
            'registre_sha256': registre.sha256(), 'pages': d['brief']['pages'],
            'registre': registre.donnees(),
            'references': {fait.id: registre.reference(fait.id) for fait in registre.faits}}


def _soumettre_pages(d, pages):
    generer_site(d['brief'], pages, THEME_PAR_DEFAUT)  # Pure schema validation only, no files emitted.
    d['pieces']['pages'] = deepcopy(pages)
    d['pieces']['pages_sha256'] = empreinte(pages)
    return _fin(d, 'contenus_soumis', 'contenus_a_valider')


_MOTIF_ABSENT = object()


def valider_contenus(dossier, auteur, pages_sha256, acceptee, *, motif=_MOTIF_ABSENT):
    d = _ouvrir(dossier); _etat(d, 'contenus_a_valider')
    if type(acceptee) is not bool or pages_sha256 != empreinte(d['pieces']['pages']):
        raise ContratInvalide('accord_invalide')
    accord = {'empreinte': pages_sha256, 'auteur': identifiant(auteur), 'acceptee': acceptee,
              'portee': 'decision_humaine_explicitement_fournie'}
    if motif is not _MOTIF_ABSENT:
        if acceptee:
            raise ContratInvalide('motif_interdit')
        motif = texte(motif, maximum=1000)
        if '\x7f' in motif:
            raise ContratInvalide('texte_invalide')
        accord['motif'] = motif.strip()
    d['accords']['contenus'] = accord
    return _fin(d, 'decision_contenus', 'contenus_valides' if acceptee else 'contenus_refuses', auteur)


def produire_site(dossier, theme):
    d = _ouvrir(dossier); _etat(d, 'contenus_valides')
    if not controler_palette(theme)['conforme']: raise ContratInvalide('contraste_insuffisant')
    if d['accords']['contenus']['empreinte'] != empreinte(d['pieces']['pages']):
        raise ContratInvalide('contenus_alteres')
    fichiers = generer_site(d['brief'], d['pieces']['pages'], theme)
    controle = controler_site(fichiers)
    d['pieces'].update(site=fichiers, controle=controle, theme=deepcopy(theme))
    return _fin(d, 'site_produit', 'site_controle' if controle['conforme'] else 'site_refuse')


def autoriser_livraison_locale(dossier, auteur, site_sha256, avis_visuel):
    d = _ouvrir(dossier); _etat(d, 'site_controle')
    if type(avis_visuel) is not bool or not avis_visuel or site_sha256 != empreinte(d['pieces']['site']):
        raise ContratInvalide('accord_invalide')
    if not controler_site(d['pieces']['site'])['conforme']: raise ContratInvalide('site_non_conforme')
    d['accords']['livraison'] = {'empreinte': site_sha256, 'auteur': identifiant(auteur),
        'avis_visuel_fourni': True, 'publication_autorisee': False}
    return _fin(d, 'bon_a_livrer_local', 'livrable_local', auteur)


def livrer_local(dossier, racine_autorisee, livraison_id):
    d = _ouvrir(dossier); _etat(d, 'livrable_local')
    if d['accords']['livraison']['empreinte'] != empreinte(d['pieces']['site']):
        raise ContratInvalide('site_altere')
    d['pieces']['livraison'] = preparer_livraison(d['pieces']['site'], racine_autorisee, livraison_id)
    return _fin(d, 'livraison_locale', 'livre_local')


def demander_revision(dossier, version_cible, objet, auteur):
    from .contrats import texte
    d = _ouvrir(dossier)
    if type(version_cible) is not int or version_cible != d['version']: raise ContratInvalide('version_obsolete')
    texte(objet)
    # Keep the complete historical candidate and approvals, then invalidate for the next revision.
    archive = {'version': d['version'], 'pieces': d['pieces'], 'accords': d['accords']}
    d['pieces'] = {'revision': {'objet': objet, 'archive': archive}}
    d['accords'] = {}
    return _fin(d, 'revision_demandee', 'faits_a_valider', auteur)


def modifier_brief(dossier, nouvelle_commande, version_cible, auteur):
    d = _ouvrir(dossier)
    if type(version_cible) is not int or version_cible != d['version']: raise ContratInvalide('version_obsolete')
    control = analyser_commande(nouvelle_commande)
    if not control['valide'] or nouvelle_commande['commande_id'] != d['commande_id']:
        raise ContratInvalide('revision_invalide')
    archive = {k: deepcopy(d[k]) for k in ['version', 'brief', 'registre', 'pieces', 'accords']}
    d['brief'] = control['brief']; d['registre'] = construire_registre(d['brief'])
    d['pieces'] = {'revision': {'archive': archive}}; d['accords'] = {}
    return _fin(d, 'brief_revise', 'faits_a_valider', auteur)
