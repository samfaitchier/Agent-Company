"""Volatile local access controls for a trusted single-writer owner program.

No server, TLS, public authentication certification or restart continuity.
Provisioning/association by ajouter_compte is a trusted administrative method.
PBKDF2-HMAC-SHA256, 600000 iterations, 32 random salt bytes (OWASP Password
Storage Cheat Sheet, consulted 2026-11-15); this is not a FIPS certification.
TTL 1..3600 seconds; five failures per 60-second fixed account window; maximum
128 accounts, 1024 active sessions and 128 associated commands per account.
CSRF is required for reads too. The host must serialize operations.
"""
from copy import deepcopy
import hashlib
import hmac
import math
import re
import secrets
from time import monotonic

from .api_locale import ClientAgenceLocal
from .contrats import ContratInvalide, enveloppe, identifiant


_ACTIONS = frozenset({'ouvrir', 'charger', 'valider_faits', 'soumettre_contenus',
    'soumettre_plans_factuels', 'exporter_contexte_redaction',
    'valider_contenus', 'produire_site', 'autoriser_livraison_locale',
    'modifier_brief', 'livrer_local', 'signaler_incident', 'resoudre_incident'})
_CLIENT = frozenset({'ouvrir', 'charger', 'valider_faits', 'soumettre_contenus',
                     'valider_contenus', 'modifier_brief'})
_AUTEUR = frozenset({'valider_faits', 'valider_contenus', 'modifier_brief',
                    'autoriser_livraison_locale', 'signaler_incident', 'resoudre_incident'})


def _refus():
    raise ContratInvalide('auth_refusee')


def _secret(secret):
    if type(secret) is not str or not 16 <= len(secret) <= 128:
        _refus()
    try:
        return secret.encode('utf8')
    except UnicodeError:
        _refus()


def _kdf(secret, sel):
    return hashlib.pbkdf2_hmac('sha256', secret, sel, 600000, dklen=32)


def _jeton(jeton):
    if type(jeton) is not str or re.fullmatch(r'[A-Za-z0-9_-]{43}', jeton) is None:
        _refus()
    return hashlib.sha256(jeton.encode('ascii')).digest()


class ServicePortail:
    def __init__(self, client_local, horloge=monotonic, ttl_session=900):
        if (type(client_local) is not ClientAgenceLocal or not callable(horloge)
                or type(ttl_session) is not int or not 1 <= ttl_session <= 3600):
            _refus()
        self._client = client_local
        self._horloge = horloge
        self._ttl = ttl_session
        self._dernier_instant = None
        self._comptes = {}
        self._sessions = {}
        self._inconnu = {'debut': None, 'echecs': 0}
        self._sel_factice = secrets.token_bytes(32)
        self._hash_factice = secrets.token_bytes(32)

    def _maintenant(self):
        try:
            instant = self._horloge()
        except Exception:
            _refus()
        if (type(instant) not in (int, float) or not 0 <= instant <= 1e15 or not math.isfinite(instant)
                or instant < 0 or (self._dernier_instant is not None
                                  and instant < self._dernier_instant)):
            _refus()
        self._dernier_instant = instant
        for cle in list(self._sessions):
            if instant >= self._sessions[cle]['expire_a']:
                del self._sessions[cle]
        return instant

    def ajouter_compte(self, id, role, secret, commandes=None):
        """Trusted local provisioning only; existing accounts cannot be replaced."""
        try:
            identifiant(id)
            if type(role) is not str or role not in ('proprietaire', 'operateur', 'client'):
                _refus()
            commandes = [] if commandes is None else commandes
            if type(commandes) is not list or len(commandes) > 128:
                _refus()
            for commande in commandes:
                identifiant(commande)
            if len(set(commandes)) != len(commandes) or id in self._comptes or len(self._comptes) >= 128:
                _refus()
            raw = _secret(secret)
            sel = secrets.token_bytes(32)
            digest = _kdf(raw, sel)
            self._comptes[id] = {'role': role, 'commandes': set(commandes),
                                  'sel': sel, 'empreinte': digest, 'debut': None, 'echecs': 0}
        except ContratInvalide:
            _refus()

    def authentifier(self, id, secret):
        try:
            instant = self._maintenant()
            identifiant(id)
            raw = _secret(secret)
            compte = self._comptes.get(id)
            limite = compte if compte is not None else self._inconnu
            if limite['debut'] is None or instant >= limite['debut'] + 60:
                limite.update(debut=instant, echecs=0)
            if limite['echecs'] >= 5:
                _refus()
            digest = _kdf(raw, compte['sel'] if compte else self._sel_factice)
            correct = hmac.compare_digest(digest, compte['empreinte'] if compte else self._hash_factice)
            if not correct or compte is None:
                limite['echecs'] += 1
                _refus()
            if len(self._sessions) >= 1024:
                _refus()
            session = secrets.token_urlsafe(32)
            csrf = secrets.token_urlsafe(32)
            cle = _jeton(session)
            if cle in self._sessions:
                _refus()
            expiration = instant + self._ttl
            self._sessions[cle] = {'id': id, 'session_sha': cle, 'csrf_sha': _jeton(csrf),
                                    'expire_a': expiration}
            return {'session': session, 'csrf': csrf, 'expire_a': expiration}
        except ContratInvalide:
            _refus()

    def _session(self, session):
        self._maintenant()
        cle = _jeton(session)
        active = self._sessions.get(cle)
        attendu = active['session_sha'] if active else bytes(32)
        if not hmac.compare_digest(cle, attendu) or active is None:
            _refus()
        return cle, active

    def revoquer(self, session):
        cle, _ = self._session(session)
        del self._sessions[cle]

    def lister_commandes(self, session, csrf):
        _, active = self._session(session)
        if not hmac.compare_digest(_jeton(csrf), active['csrf_sha']):
            _refus()
        compte = self._comptes[active['id']]
        return sorted(compte['commandes']) if compte['role'] == 'client' else None

    def executer(self, session, csrf, requete):
        _, active = self._session(session)
        if not hmac.compare_digest(_jeton(csrf), active['csrf_sha']):
            _refus()
        enveloppe(requete, {'action', 'commande_id', 'version_attendue', 'donnees'})
        action = requete['action']
        if type(action) is not str or action not in _ACTIONS:
            _refus()
        identifiant(requete['commande_id'])
        compte = self._comptes[active['id']]
        if compte['role'] == 'client':
            if action not in _CLIENT:
                _refus()
            if action != 'ouvrir' and requete['commande_id'] not in compte['commandes']:
                _refus()
            if action == 'ouvrir' and len(compte['commandes']) >= 128:
                _refus()
        if type(requete['donnees']) is not dict:
            raise ContratInvalide('schema_invalide')
        try:
            copie = deepcopy(requete)
        except (TypeError, ValueError, RecursionError):
            raise ContratInvalide('schema_invalide') from None
        if action in _AUTEUR:
            auteur = copie['donnees'].get('auteur', active['id'])
            if type(auteur) is not str or auteur != active['id']:
                _refus()
            copie['donnees']['auteur'] = active['id']
        resultat = self._client.executer(copie)
        if action == 'ouvrir' and compte['role'] == 'client':
            compte['commandes'].add(resultat['commande_id'])
        return resultat
