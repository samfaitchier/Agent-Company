"""Persistent portal and synchronous owner-thread WSGI adapter.

No listener, TLS, deployment, logs or session persistence. The host must run
calls serially on the SQLite owner's thread. Business files and accounts are
separate stores: association failure can leave an orphan business command.
"""
import hmac
import ipaddress
import json
import re
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from .contrats import ContratInvalide, enveloppe, identifiant
from .stockage_comptes import StockageComptes
from .portail import ServicePortail, _refus, _jeton


def _authority(value):
    if type(value) is not str or not value or value != value.strip() or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ContratInvalide('hote_invalide')
    try:
        parsed = urlsplit('//' + value)
        host, port = parsed.hostname, parsed.port
        if not host or parsed.username is not None or parsed.password is not None or parsed.path or parsed.query or parsed.fragment or value.endswith(':'):
            raise ValueError()
        if port is not None and not 1 <= port <= 65535:
            raise ValueError()
        if ':' in host or re.fullmatch('[0-9.]+', host):
            ipaddress.ip_address(host)
        elif len(host) > 253 or any(not re.fullmatch('[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', label) for label in host.split('.')):
            raise ValueError()
    except (ValueError, TypeError):
        raise ContratInvalide('hote_invalide') from None
    return value.lower()


def _pairs(values):
    result = {}
    for key, value in values:
        if key in result:
            raise ValueError('duplicate')
        result[key] = value
    return result


def _constant(value):
    raise ValueError('nonfinite')


def _json(body):
    try:
        value = json.loads(body.decode('utf8'), object_pairs_hook=_pairs, parse_constant=_constant)
        if type(value) is not dict:
            raise ValueError()
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ContratInvalide('json_invalide') from None


class PortailPersistant(ServicePortail):
    def __init__(self, client_local, racine_stockage, horloge=monotonic, ttl_session=900):
        super().__init__(client_local, horloge, ttl_session)
        self._stockage = StockageComptes(racine_stockage)
        self._closed = False
        self._charges = set()

    def _open(self):
        if self._closed:
            _refus()

    def _charger_si_nouveau(self, id):
        self._open()
        identifiant(id)
        try:
            data = self._stockage.charger(id)
        except ContratInvalide as exc:
            if exc.args == ('compte_inconnu',):
                self._comptes.pop(id, None)
                self._charges.discard(id)
                for key, active in list(self._sessions.items()):
                    if active['id'] == id:
                        del self._sessions[key]
                return False
            raise
        record = self._comptes.setdefault(id, {'debut': None, 'echecs': 0})
        record.update(role=data['role'], commandes=set(data['commandes']),
                      sel=data['sel'], empreinte=data['empreinte'])
        self._charges.add(id)
        return True

    def ajouter_compte(self, id, role, secret, commandes=None):
        self._open()
        identifiant(id)
        super().ajouter_compte(id, role, secret, commandes)
        record = self._comptes[id]
        try:
            self._stockage.creer(id, record['role'], list(record['commandes']), record['sel'], record['empreinte'])
        except ContratInvalide:
            del self._comptes[id]
            raise
        self._charges.add(id)

    def authentifier(self, id, secret):
        self._charger_si_nouveau(id)
        # Unknown accounts intentionally reach the parent's dummy KDF and rate pool.
        return super().authentifier(id, secret)

    def _session(self, session):
        self._open()
        key, active = super()._session(session)
        if not self._charger_si_nouveau(active['id']):
            _refus()
        return key, active

    def executer(self, session, csrf, requete):
        _, active = self._session(session)
        actor = active['id']
        before = set(self._comptes[actor]['commandes'])
        result = super().executer(session, csrf, requete)
        account = self._comptes[actor]
        added = account['commandes'] - before
        if account['role'] == 'client' and added:
            try:
                self._stockage.associer(actor, sorted(added))
            except ContratInvalide:
                account['commandes'] = before
                for key, value in list(self._sessions.items()):
                    if value['id'] == actor:
                        del self._sessions[key]
                raise ContratInvalide('association_refusee') from None
        return result

    def fermer(self):
        if not self._closed:
            self._closed = True
            self._sessions.clear()
            self._comptes.clear()
            self._charges.clear()
            self._stockage.fermer()

    def __enter__(self):
        self._open()
        return self

    def __exit__(self, *args):
        self.fermer()
        return False


class ApplicationPortail:
    def __init__(self, portail, hote_autorise):
        if type(portail) is not PortailPersistant:
            raise ContratInvalide('portail_invalide')
        self._portail, self._hote = portail, _authority(hote_autorise)

    @staticmethod
    def _response(start, status, value):
        reasons = {200: 'OK', 400: 'Bad Request', 401: 'Unauthorized', 403: 'Forbidden',
                   404: 'Not Found', 405: 'Method Not Allowed', 413: 'Payload Too Large',
                   415: 'Unsupported Media Type', 500: 'Internal Server Error'}
        payload = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii')
        headers = [('Content-Type', 'application/json; charset=utf-8'), ('Cache-Control', 'no-store'),
                   ('X-Content-Type-Options', 'nosniff'), ('Content-Length', str(len(payload)))]
        if status == 405:
            headers.append(('Allow', 'POST'))
        start(str(status) + ' ' + reasons[status], headers)
        return [payload]

    def __call__(self, environ, start_response):
        respond = lambda code, value: self._response(start_response, code, value)
        try:
            if _authority(environ.get('HTTP_HOST')) != self._hote:
                return respond(400, {'erreur': 'hote_interdit'})
            if environ.get('REQUEST_METHOD') != 'POST':
                return respond(405, {'erreur': 'methode_interdite'})
            path = environ.get('PATH_INFO')
            if path not in ('/api/connexion', '/api/executer', '/api/deconnexion', '/api/commandes'):
                return respond(404, {'erreur': 'route_inconnue'})
            origin = environ.get('HTTP_ORIGIN')
            if (type(origin) is not str or any(ord(c) < 33 or ord(c) > 126 for c in origin)
                    or not re.fullmatch(r'https?://[^/?#]+', origin)):
                return respond(403, {'erreur': 'origine_interdite'})
            parsed = urlsplit(origin)
            scheme = environ.get('wsgi.url_scheme')
            if (scheme not in ('http', 'https') or parsed.scheme != scheme or parsed.path or parsed.query
                    or parsed.fragment or _authority(parsed.netloc) != self._hote):
                return respond(403, {'erreur': 'origine_interdite'})
            content_type = environ.get('CONTENT_TYPE')
            if type(content_type) is not str or content_type.split(';', 1)[0].strip().lower() != 'application/json':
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
            if path == '/api/connexion':
                if set(data) != {'id', 'secret'}:
                    return respond(400, {'erreur': 'schema_invalide'})
                try:
                    result = self._portail.authentifier(data['id'], data['secret'])
                except ContratInvalide:
                    return respond(401, {'erreur': 'auth_refusee'})
                return respond(200, result)
            auth, csrf = environ.get('HTTP_AUTHORIZATION'), environ.get('HTTP_X_CSRF_TOKEN')
            if type(auth) is not str or not auth.startswith('Bearer '):
                return respond(401, {'erreur': 'auth_refusee'})
            session = auth[7:]
            try:
                if path == '/api/deconnexion':
                    _, active = self._portail._session(session)
                    if not hmac.compare_digest(_jeton(csrf), active['csrf_sha']):
                        _refus()
                    self._portail.revoquer(session)
                    result = {'ok': True}
                elif path == '/api/commandes':
                    enveloppe(data, set())
                    result = {'commandes': self._portail.lister_commandes(session, csrf)}
                else:
                    result = self._portail.executer(session, csrf, data)
            except ContratInvalide as exc:
                if exc.args == ('auth_refusee',):
                    return respond(401, {'erreur': 'auth_refusee'})
                return respond(400, {'erreur': 'operation_refusee'})
            return respond(200, result)
        except (ContratInvalide, ValueError, UnicodeError, TypeError, KeyError, AttributeError, OSError):
            return respond(400, {'erreur': 'requete_invalide'})
        except Exception:
            return respond(500, {'erreur': 'erreur_interne'})
