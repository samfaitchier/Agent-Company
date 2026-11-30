# portail_flux.py
"""Protected HTTP flow integration for trusted local cooperative deployment.

Local trusted cooperative deployment, serialized owner thread, declared human
author not public identity certificate, no TLS/listener/publication, and
non-atomic delivery/persistence gap.
"""
from copy import deepcopy
import hashlib
import hmac
import json
import math
import re
import sqlite3
import threading
from urllib.parse import urlsplit

from .contrats import ContratInvalide, identifiant, enveloppe, texte
from .design import THEME_PAR_DEFAUT, controler_palette
from .web_complet import _valider_seo, _valider_contact
from .portail import _jeton
from .portail_http import _authority, _json, _pairs, _constant
from .depot_flux_web import ClientFluxWebLocal
from .portail_http import PortailPersistant


_MAX_COMMANDES = 128
_MAX_PLACEMENTS = 32
_MAX_CONFIG_BYTES = 5 * 1024 * 1024
_MAX_TOTAL_BYTES = 200 * 1024 * 1024
_MAX_DEPTH = 16
_KNOWN_CONFIG_KEYS = frozenset({'theme', 'placements', 'seo', 'contact'})
_ACTIONS_INCIDENTS = frozenset({'charger_incidents_zip', 'signaler_incident_zip', 'resoudre_incident_zip'})
_ACTIONS = frozenset({'charger', 'preparer', 'decider', 'livrer', 'telecharger', 'apercu_zip'}) | _ACTIONS_INCIDENTS


def _validate_config_value(value, depth=0):
    if depth > _MAX_DEPTH:
        raise ContratInvalide('profondeur_exces')
    if type(value) in (str, int, float, bool, bytes) or value is None:
        if type(value) is float and not math.isfinite(value):
            raise ContratInvalide('config_invalide')
        if type(value) in (str, bytes):
            try:
                size = len(value.encode('utf8')) if type(value) is str else len(value)
            except UnicodeError:
                raise ContratInvalide('config_invalide') from None
            if size > _MAX_CONFIG_BYTES:
                raise ContratInvalide('config_trop_grosse')
            return size
        return 8
    if type(value) is list:
        if len(value) > 1024:
            raise ContratInvalide('liste_trop_longue')
        return sum(_validate_config_value(item, depth + 1) for item in value)
    if type(value) is dict:
        if len(value) > 1024:
            raise ContratInvalide('dict_trop_gros')
        size = 0
        for k, v in value.items():
            if type(k) is not str:
                raise ContratInvalide('cle_non_chaine')
            size += _validate_config_value(k, depth + 1) + _validate_config_value(v, depth + 1)
        return size
    raise ContratInvalide('type_invalide')


def _validate_configuration(config):
    if type(config) is not dict:
        raise ContratInvalide('config_invalide')
    if set(config) != _KNOWN_CONFIG_KEYS:
        raise ContratInvalide('cle_inconnue')
    if type(config['theme']) is not dict:
        raise ContratInvalide('theme_invalide')
    if type(config['placements']) is not list or len(config['placements']) > _MAX_PLACEMENTS:
        raise ContratInvalide('placements_invalides')
    if type(config['seo']) is not dict or (config['contact'] is not None and type(config['contact']) is not dict):
        raise ContratInvalide('config_invalide')
    # Check every container before copying: no user-defined deepcopy/iteration hooks.
    # SDK remains responsible for business schema and PNG rights on fresh source.
    size = _validate_config_value(config)
    controler_palette(config['theme'])
    for page_id in config['seo']:
        identifiant(page_id)
    _valider_seo(config['seo'], list(config['seo']))
    _valider_contact(config['contact'], list(config['seo']))
    for placement in config['placements']:
        enveloppe(placement, {'page_id', 'media_id', 'contenu', 'texte_alternatif', 'droits'})
        identifiant(placement['page_id']); identifiant(placement['media_id'])
        if type(placement['contenu']) is not bytes:
            raise ContratInvalide('config_invalide')
        texte(placement['texte_alternatif'], 500)
        rights = placement['droits']
        enveloppe(rights, {'titulaire', 'licence', 'source', 'autorisation'})
        for key in ('titulaire', 'licence', 'source'):
            texte(rights[key], 2000)
        if type(rights['autorisation']) is not bool:
            raise ContratInvalide('config_invalide')
    return size


def _sha256_valid(value):
    return type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _strict_positive_int(value):
    return type(value) is int and value > 0


def _exact_zero(value):
    return type(value) is int and value == 0


class ServiceFluxPortail:
    def __init__(self, portail, client_flux, configurations):
        if type(portail) is not PortailPersistant:
            raise ContratInvalide('portail_invalide')
        if type(client_flux) is not ClientFluxWebLocal:
            raise ContratInvalide('client_flux_invalide')
        if client_flux._sources is not portail._client._depot:
            raise ContratInvalide('depot_different')
        client_flux._owner_only()
        client_flux._flux._owner_only()
        portail._stockage._check_open()
        try:
            portail._stockage._conn.execute('SELECT 1').fetchone()
        except sqlite3.Error:
            raise ContratInvalide('thread_invalide') from None
        self._owner = threading.get_ident()
        if type(configurations) is not dict:
            raise ContratInvalide('configurations_invalide')
        if len(configurations) > _MAX_COMMANDES:
            raise ContratInvalide('trop_de_commandes')
        total = 0
        self._configs = {}
        for cmd_id, config in configurations.items():
            identifiant(cmd_id)
            total += _validate_configuration(config)
            if total > _MAX_TOTAL_BYTES:
                raise ContratInvalide('catalogue_trop_gros')
            self._configs[cmd_id] = deepcopy(config)
        self._portail = portail
        self._client = client_flux

    def executer(self, session, csrf, requete):
        self._owner_only()
        _, active = self._portail._session(session)
        if not hmac.compare_digest(_jeton(csrf), active['csrf_sha']):
            raise ContratInvalide('auth_refusee')
        actor_id = active['id']
        account = self._portail._comptes[actor_id]
        role = account['role']
        commandes_assoc = account['commandes']

        enveloppe(requete, {'action', 'commande_id', 'version_dossier', 'version_flux', 'donnees'})
        action = requete['action']
        if type(action) is not str or action not in _ACTIONS:
            raise ContratInvalide('action_inconnue')
        commande_id = requete['commande_id']
        identifiant(commande_id)

        if role == 'client':
            if action not in ('charger', 'telecharger', 'charger_incidents_zip'):
                raise ContratInvalide('action_interdite')
            if commande_id not in commandes_assoc:
                raise ContratInvalide('commande_inconnue')
        elif role not in ('proprietaire', 'operateur'):
            raise ContratInvalide('role_inconnu')

        version_dossier = requete.get('version_dossier')
        version_flux = requete.get('version_flux')
        donnees = requete.get('donnees', {})
        if type(donnees) is not dict:
            raise ContratInvalide('donnees_invalides')

        if action == 'charger_incidents_zip':
            enveloppe(donnees, set())
            return self._client.charger_incidents(commande_id, version_dossier, version_flux)
        if action == 'signaler_incident_zip':
            enveloppe(donnees, {'revision_attendue', 'incident_id', 'categorie', 'resume'})
            return self._client.signaler_incident(commande_id, version_dossier, version_flux,
                                                 auteur=actor_id, **donnees)
        if action == 'resoudre_incident_zip':
            enveloppe(donnees, {'revision_attendue', 'incident_id', 'preuve_sha256'})
            return self._client.resoudre_incident(commande_id, version_dossier, version_flux,
                                                 auteur=actor_id, **donnees)

        if action == 'telecharger':
            if donnees != {}:
                raise ContratInvalide('donnees_invalides')
            return self._client.telecharger(commande_id, version_dossier, version_flux)

        if action == 'apercu_zip':
            enveloppe(donnees, set())
            return self._client.apercu_zip(commande_id, version_dossier, version_flux)

        if action == 'charger':
            if (not set(donnees) <= {'inclure_preparation', 'inclure_controle', 'inclure_suivi'}
                    or any(option is not True for option in donnees.values())):
                raise ContratInvalide('donnees_invalides')
            inclure_preparation = donnees.get('inclure_preparation', False)
            if version_dossier is not None and not _strict_positive_int(version_dossier):
                raise ContratInvalide('version_dossier_invalide')
            if version_flux is not None and not _strict_positive_int(version_flux):
                raise ContratInvalide('version_flux_invalide')
            # Latest one-argument source read, only after association/authentication.
            dossier = self._client._sources.charger(commande_id)
            self._client._fresh(commande_id, dossier['version'])
            if version_dossier is not None and dossier['version'] != version_dossier:
                raise ContratInvalide('version_obsolete')
            try:
                flux = self._client._flux.charger(dossier)
            except ContratInvalide as exc:
                if (exc.args != ('flux_absent',) or not inclure_preparation
                        or role == 'client' or version_flux is not None):
                    raise
                config = self._configs.get(commande_id)
                return {
                    'mode_preparation': 'specifique' if config is not None else 'standard',
                    'formulaire_contact': config is not None and config['contact'] is not None,
                }
            if version_flux is not None and flux['version'] != version_flux:
                raise ContratInvalide('version_obsolete')
            resultat = self._metadata(commande_id, dossier['version'], flux['version'], flux['etat'],
                                  flux['flux_sha256'], flux['paquet_sha256'], len(flux['paquet_manifeste']),
                                  archive=flux['etat'] == 'livre_local' and flux['livraison']['archive'] is not None)
            if donnees.get('inclure_controle') and role != 'client':
                resultat['controle_final'] = flux['accord']
                if flux['etat'] == 'a_controler':
                    resultat['medias_a_controler'] = self._medias_a_controler(flux)
            if donnees.get('inclure_suivi') and self._client._incidents is not None and resultat.get('archive_disponible'):
                resultat['suivi_zip_disponible'] = True
            return resultat

        elif action == 'preparer':
            if not _strict_positive_int(version_dossier):
                raise ContratInvalide('version_dossier_invalide')
            if not _exact_zero(version_flux):
                raise ContratInvalide('version_flux_invalide')
            par_defaut = set(donnees) == {'configuration_par_defaut'} and donnees['configuration_par_defaut'] is True
            if donnees and not par_defaut:
                raise ContratInvalide('donnees_invalides')
            config = self._configs.get(commande_id)
            if config is None and not par_defaut:
                raise ContratInvalide('configuration_absente')
            if config is not None and par_defaut:
                raise ContratInvalide('configuration_specifique_presente')
            dossier = self._client._fresh(commande_id, version_dossier)
            if config is None:
                nom = ' '.join(dossier['brief']['commerce']['nom'].split())
                seo = {}
                for page in dossier['pieces']['pages']:
                    titre = ' '.join(page['titre'].split())
                    seo[page['id']] = {'description': f'{nom} — {titre}'[:300]}
                config = {'theme': THEME_PAR_DEFAUT, 'placements': [], 'seo': seo, 'contact': None}
            flux = self._client.preparer(commande_id, version_dossier,
                                         config['theme'], config['placements'],
                                         config['seo'], config.get('contact'))
            return self._metadata(commande_id, dossier['version'], flux['version'], flux['etat'],
                                  flux['flux_sha256'], flux['paquet_sha256'], len(flux['paquet_manifeste']))

        elif action == 'decider':
            if not _strict_positive_int(version_dossier) or not _strict_positive_int(version_flux):
                raise ContratInvalide('version_invalide')
            if type(donnees) is not dict:
                raise ContratInvalide('donnees_invalides')
            if set(donnees) != {'paquet_sha256', 'avis_visuel', 'acceptee'}:
                raise ContratInvalide('donnees_invalides')
            paquet_sha256 = donnees['paquet_sha256']
            avis_visuel = donnees['avis_visuel']
            acceptee = donnees['acceptee']
            if not _sha256_valid(paquet_sha256):
                raise ContratInvalide('paquet_sha256_invalide')
            if type(avis_visuel) is not bool or type(acceptee) is not bool:
                raise ContratInvalide('booleen_invalide')
            dossier, flux = self._client._current(commande_id, version_dossier, version_flux)
            if flux['version'] != version_flux:
                raise ContratInvalide('version_obsolete')
            updated = self._client.decider(commande_id, version_dossier, version_flux,
                                           actor_id, paquet_sha256, avis_visuel, acceptee)
            return self._metadata(commande_id, dossier['version'], updated['version'], updated['etat'],
                                  updated['flux_sha256'], updated['paquet_sha256'], len(updated['paquet_manifeste']))

        elif action == 'livrer':
            if not _strict_positive_int(version_dossier) or not _strict_positive_int(version_flux):
                raise ContratInvalide('version_invalide')
            if type(donnees) is not dict:
                raise ContratInvalide('donnees_invalides')
            if set(donnees) != {'livraison_id', 'archive'}:
                raise ContratInvalide('donnees_invalides')
            livraison_id = donnees['livraison_id']
            archive = donnees['archive']
            identifiant(livraison_id)
            if type(archive) is not bool:
                raise ContratInvalide('archive_invalide')
            dossier, flux = self._client._current(commande_id, version_dossier, version_flux)
            if flux['version'] != version_flux:
                raise ContratInvalide('version_obsolete')
            try:
                updated = self._client.livrer(commande_id, version_dossier, version_flux,
                                              livraison_id, archive=archive)
                resultat = self._metadata(commande_id, dossier['version'], updated['version'], updated['etat'],
                                      updated['flux_sha256'], updated['paquet_sha256'], len(updated['paquet_manifeste']),
                                      archive=updated['livraison']['archive'] is not None)
                if self._client._incidents is not None and resultat.get('archive_disponible'):
                    resultat['suivi_zip_disponible'] = True
                return resultat
            except ContratInvalide as exc:
                if exc.args == ('livraison_effectuee_persistance_refusee',):
                    raise
                raise

    def _owner_only(self):
        if threading.get_ident() != self._owner:
            raise ContratInvalide('thread_invalide')

    @staticmethod
    def _medias_a_controler(flux):
        return [
            {'page_id': media['page_id'], 'media_id': media['media_id'],
             'droits': {cle: media['droits'][cle] for cle in ('titulaire', 'licence', 'source')}}
            for media in flux['configuration']['placements']
        ]

    @staticmethod
    def _metadata(commande_id, version_dossier, version_flux, etat, flux_sha256, paquet_sha256, nb_fichiers, *, archive=False):
        metadata = {'commande_id': commande_id, 'version_dossier': version_dossier,
                'version_flux': version_flux, 'etat': etat, 'flux_sha256': flux_sha256,
                'paquet_sha256': paquet_sha256, 'nb_fichiers': nb_fichiers,
                'publication_effectuee': False}
        if archive:
            metadata['archive_disponible'] = True
        return metadata


class ApplicationFluxWeb:
    def __init__(self, service, hote_autorise):
        if type(service) is not ServiceFluxPortail:
            raise ContratInvalide('service_invalide')
        service._owner_only()
        self._service, self._hote = service, _authority(hote_autorise)
        self._owner = threading.get_ident()

    @staticmethod
    def _response(start, status, value, *, suivi=False):
        reasons = {200: 'OK', 400: 'Bad Request', 401: 'Unauthorized', 403: 'Forbidden',
                   404: 'Not Found', 405: 'Method Not Allowed', 409: 'Conflict',
                   413: 'Payload Too Large', 415: 'Unsupported Media Type', 500: 'Internal Server Error'}
        payload = json.dumps(value, ensure_ascii=not suivi, allow_nan=False, separators=(',', ':')).encode('utf-8')
        if len(payload) > (1024 * 1024 if suivi else 4096):
            status = 500
            payload = b'{"erreur":"reponse_trop_grosse"}'
        headers = [('Content-Type', 'application/json; charset=utf-8'), ('Cache-Control', 'no-store'),
                   ('X-Content-Type-Options', 'nosniff'), ('Content-Length', str(len(payload)))]
        if status == 405:
            headers.append(('Allow', 'POST'))
        start(str(status) + ' ' + reasons[status], headers)
        return [payload]

    def __call__(self, environ, start_response):
        respond = lambda code, value: self._response(start_response, code, value)
        try:
            self._service._owner_only()
            if _authority(environ.get('HTTP_HOST')) != self._hote:
                return respond(400, {'erreur': 'hote_interdit'})
            if environ.get('REQUEST_METHOD') != 'POST':
                return respond(405, {'erreur': 'methode_interdite'})
            path = environ.get('PATH_INFO')
            if path != '/api/flux':
                return respond(404, {'erreur': 'route_inconnue'})
            origin = environ.get('HTTP_ORIGIN')
            if (type(origin) is not str or any(ord(c) < 33 or ord(c) > 126 for c in origin)
                    or not re.fullmatch(r'https?://[^/?#]+', origin)):
                return respond(400, {'erreur': 'origine_interdite'})
            try:
                parsed = urlsplit(origin)
            except ValueError:
                raise ContratInvalide('origine_invalide') from None
            scheme = environ.get('wsgi.url_scheme')
            if (scheme not in ('http', 'https') or parsed.scheme != scheme or parsed.path or parsed.query
                    or parsed.fragment or _authority(parsed.netloc) != self._hote):
                return respond(400, {'erreur': 'origine_interdite'})
            content_type = environ.get('CONTENT_TYPE')
            if type(content_type) is not str or not re.fullmatch(r'application/json(?:\s*;\s*charset\s*=\s*(?:utf-8|utf8))?', content_type, re.I):
                return respond(415, {'erreur': 'type_contenu_invalide'})
            if 'HTTP_TRANSFER_ENCODING' in environ:
                return respond(400, {'erreur': 'transfer_encoding_interdit'})
            length = environ.get('CONTENT_LENGTH')
            if type(length) is not str or not re.fullmatch('[0-9]{1,10}', length):
                return respond(400, {'erreur': 'longueur_invalide'})
            length = int(length)
            if length > 65536:
                return respond(413, {'erreur': 'corps_trop_gros'})
            body = environ['wsgi.input'].read(length)
            if type(body) is not bytes or len(body) != length:
                return respond(400, {'erreur': 'longueur_invalide'})
            data = _json(body)
            auth = environ.get('HTTP_AUTHORIZATION')
            csrf = environ.get('HTTP_X_CSRF_TOKEN')
            if type(auth) is not str or not auth.startswith('Bearer '):
                return respond(401, {'erreur': 'auth_refusee'})
            session = auth[7:]
            try:
                result = self._service.executer(session, csrf, data)
            except ContratInvalide as exc:
                if exc.args == ('auth_refusee',):
                    return respond(401, {'erreur': 'auth_refusee'})
                if exc.args == ('conflit_incidents',):
                    return respond(409, {'erreur': 'conflit_incidents'})
                if exc.args in (('version_obsolete',), ('conflit_version',),
                                ('rapprochement_livraison_requis',)):
                    return respond(409, {'erreur': 'conflit_version'})
                if exc.args == ('livraison_effectuee_persistance_refusee',):
                    return respond(409, {'erreur': 'livraison_effectuee_persistance_refusee',
                                         'verification_humaine_requise': True})
                return respond(400, {'erreur': 'operation_refusee'})
            if type(result) is bytes:
                nom = 'vitrine-a-controler.zip' if data['action'] == 'apercu_zip' else 'site.zip'
                start_response('200 OK', [('Content-Type', 'application/zip'),
                    ('Content-Disposition', f'attachment; filename="{nom}"'), ('Cache-Control', 'no-store'),
                    ('X-Content-Type-Options', 'nosniff'), ('Content-Length', str(len(result)))])
                return [result]
            return self._response(start_response, 200, result, suivi=data['action'] in _ACTIONS_INCIDENTS)
        except ContratInvalide:
            return respond(400, {'erreur': 'requete_invalide'})
        except Exception:
            return respond(500, {'erreur': 'erreur_interne'})


def router_flux(application_existante, application_flux):
    if not callable(application_existante):
        raise ContratInvalide('application_existante_invalide')
    if not callable(application_flux):
        raise ContratInvalide('application_flux_invalide')
    owner = threading.get_ident()
    def composed(environ, start_response):
        if threading.get_ident() != owner:
            raise ContratInvalide('thread_invalide')
        path = environ.get('PATH_INFO', '')
        if path == '/api/flux':
            return application_flux(environ, start_response)
        return application_existante(environ, start_response)
    return composed
