"""Local anonymous contact receipts; no mail, network, identity proof or public listing.

Trusted owner/single writer. No ACL/atomicity guarantee: partial writes are kept.
Rate limits live only in memory; a trusted WSGI host must supply REMOTE_ADDR.
"""
from base64 import b64encode
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import stat
import threading
from time import monotonic
from urllib.parse import parse_qsl, urlsplit
import uuid

from .contrats import ContratInvalide, empreinte, identifiant
from .livraison import _inspect
from .portail_http import _authority
from .web_complet import (_construire_formulaire_contact, _erreurs_message_contact,
                          valider_message_contact)


_STYLE_CONTACT = '.erreurs-contact a{display:inline-block;min-height:24px;box-sizing:border-box;padding-block:.25rem}'
_STYLE_CONTACT_SHA256 = b64encode(sha256(_STYLE_CONTACT.encode('ascii')).digest()).decode('ascii')


def _prefere_html(accept):
    preferences = {'text/html': 0, 'application/json': 0}
    for variante in accept.split(','):
        media, *options = (partie.strip().lower() for partie in variante.split(';'))
        if media in preferences:
            qualite = next((opt[2:] for opt in options if opt.startswith('q=')), '1')
            if re.fullmatch(r'(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)', qualite):
                preferences[media] = max(preferences[media], float(qualite))
    return 0 < preferences['text/html'] >= preferences['application/json']


def _page_contact(status, formulaire='', erreurs=None):
    if erreurs:
        titre = 'Vérifiez le formulaire'
        details = ''.join(f'<li><a href="#{champ}">{escape(message)}</a></li>'
                          for champ, message in erreurs.items())
        contenu = f'<ul class="erreurs-contact">{details}</ul>{formulaire}'
    elif status == 200:
        titre = 'Message reçu'
        contenu = '<p>Votre message a été enregistré localement.</p>'
    else:
        titre = 'Message non enregistré'
        contenu = ('<p>Veuillez réessayer plus tard.</p>' if status == 429 or status >= 500
                   else '<p>Revenez au formulaire pour vérifier votre saisie et réessayer.</p>')
    return ('<!doctype html><html lang="fr"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{titre}</title><style>{_STYLE_CONTACT}</style></head><body><main><h1>{titre}</h1>{contenu}'
            '</main></body></html>').encode('utf8')


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContratInvalide('json_invalide')
        result[key] = value
    return result


class BoiteContacts:
    def __init__(self, racine):
        if type(racine) is not str and not isinstance(racine, Path):
            raise ContratInvalide('racine_invalide')
        try:
            if not str(racine).strip() or str(racine).startswith(('\\\\', '//')):
                raise ContratInvalide('racine_invalide')
            raw = Path(racine)
            if '..' in raw.parts:
                raise ContratInvalide('racine_invalide')
            self._racine = _inspect(Path(os.path.abspath(raw))).resolve(strict=True)
        except (OSError, ValueError):
            raise ContratInvalide('racine_invalide') from None
        self._owner = threading.get_ident()

    def _records(self):
        if threading.get_ident() != self._owner:
            raise ContratInvalide('thread_invalide')
        try:
            _inspect(self._racine)
            entries = sorted(self._racine.iterdir(), key=lambda p: p.name)
            if len(entries) > 256:
                raise ContratInvalide('file_attente_invalide')
            result = []
            for path in entries:
                info = path.lstat()
                match = re.fullmatch(r'contact-([0-9a-f]{32})\.json', path.name)
                if (not match or not stat.S_ISREG(info.st_mode)
                        or getattr(info, 'st_file_attributes', 0) & 0x400
                        or not 0 < info.st_size <= 98304):
                    raise ContratInvalide('enregistrement_invalide')
                with path.open('rb') as stream:
                    raw = stream.read(98305)
                if len(raw) != info.st_size:
                    raise ContratInvalide('enregistrement_invalide')
                record = json.loads(raw.decode('utf8'), object_pairs_hook=_pairs,
                                    parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                if type(record) is not dict or set(record) != {'version', 'id', 'site_id', 'donnees', 'recu_utc', 'sha256'}:
                    raise ContratInvalide('enregistrement_invalide')
                if type(record['version']) is not int or record['version'] != 1 or record['id'] != match[1]:
                    raise ContratInvalide('enregistrement_invalide')
                identifiant(record['site_id'])
                valider_message_contact(record['donnees'])
                stamp = record['recu_utc']
                if type(stamp) is not str or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)', stamp):
                    raise ContratInvalide('timestamp_invalide')
                parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
                if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
                    raise ContratInvalide('timestamp_invalide')
                if type(record['sha256']) is not str or record['sha256'] != empreinte({k: v for k, v in record.items() if k != 'sha256'}):
                    raise ContratInvalide('empreinte_invalide')
                result.append(record)
            return result
        except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
            raise ContratInvalide('lecture_refusee') from None

    def enregistrer(self, site_id, payload):
        identifiant(site_id)
        data = valider_message_contact(payload)
        records = self._records()  # Validate ALL files before returning any existing entry.
        for record in records:
            if record['site_id'] == site_id and record['donnees'] == data:
                return deepcopy(record)
        if len(records) == 256:
            raise ContratInvalide('file_attente_pleine')
        record = {'version': 1, 'id': uuid.uuid4().hex, 'site_id': site_id,
                  'donnees': data, 'recu_utc': datetime.now(timezone.utc).isoformat()}
        record['sha256'] = empreinte(record)
        raw = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf8')
        try:
            _inspect(self._racine)
            with (self._racine / ('contact-' + record['id'] + '.json')).open('xb') as stream:
                if stream.write(raw) != len(raw):
                    raise OSError('short_write')
            # Re-read exact bytes via the same validation path before reporting success.
            saved = self._records()
            if not any(item == record for item in saved):
                raise ContratInvalide('ecriture_refusee')
        except (OSError, ValueError):
            raise ContratInvalide('ecriture_refusee') from None
        return deepcopy(record)

    def lister(self, site_id):
        identifiant(site_id)
        return deepcopy([record for record in self._records() if record['site_id'] == site_id])


class ApplicationContacts:
    def __init__(self, boite, site_id, hote_autorise, horloge=monotonic):
        if type(boite) is not BoiteContacts or not callable(horloge):
            raise ContratInvalide('configuration_invalide')
        self._boite, self._site = boite, identifiant(site_id)
        self._hote, self._clock = _authority(hote_autorise), horloge
        self._owner = threading.get_ident()
        self._last = None
        self._buckets = {}
        self._now()

    def _now(self):
        try:
            now = self._clock()
            if type(now) not in (int, float) or not math.isfinite(now) or (self._last is not None and now < self._last):
                raise ValueError()
        except Exception:
            raise ContratInvalide('horloge_invalide') from None
        self._last = now
        return now

    def _rate(self, address):
        if type(address) is not str:
            raise ContratInvalide('ip_invalide')
        try:
            address = str(ipaddress.ip_address(address))
        except ValueError:
            raise ContratInvalide('ip_invalide') from None
        now = self._now()
        self._buckets = {key: val for key, val in self._buckets.items() if now - val[0] < 60}
        if address not in self._buckets:
            if len(self._buckets) >= 128:
                return False
            self._buckets[address] = [now, 0]
        bucket = self._buckets[address]
        if bucket[1] >= 5:
            return False
        bucket[1] += 1
        return True

    @staticmethod
    def _response(start, status, data, html=None):
        reasons = {200: 'OK', 400: 'Bad Request', 403: 'Forbidden', 404: 'Not Found',
                   405: 'Method Not Allowed', 413: 'Payload Too Large', 415: 'Unsupported Media Type',
                   429: 'Too Many Requests', 500: 'Internal Server Error'}
        raw = (html if html is not None else
               json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode('ascii'))
        media = 'text/html' if html is not None else 'application/json'
        headers = [('Content-Type', media + '; charset=utf-8'), ('Cache-Control', 'no-store'), ('Vary', 'Accept'),
                   ('X-Content-Type-Options', 'nosniff'), ('Content-Length', str(len(raw)))]
        if html is not None:
            headers.append(('Content-Security-Policy',
                            "default-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
                            f"style-src 'sha256-{_STYLE_CONTACT_SHA256}'"))
        if status == 405:
            headers.append(('Allow', 'POST'))
        start(str(status) + ' ' + reasons[status], headers)
        return [raw]

    def __call__(self, environ, start_response):
        accept = environ.get('HTTP_ACCEPT', '')
        navigateur = isinstance(accept, str) and _prefere_html(accept)

        def respond(status, data, html=None):
            if navigateur and html is None:
                html = _page_contact(status)
            return self._response(start_response, status, data, html)

        try:
            if threading.get_ident() != self._owner:
                raise ContratInvalide('thread_invalide')
            if environ.get('PATH_INFO') != '/contact':
                return respond(404, {'erreur': 'route_inconnue'})
            if environ.get('REQUEST_METHOD') != 'POST':
                return respond(405, {'erreur': 'methode_interdite'})
            if _authority(environ.get('HTTP_HOST')) != self._hote:
                return respond(400, {'erreur': 'hote_interdit'})
            origin = environ.get('HTTP_ORIGIN')
            if (type(origin) is not str or any(ord(c) < 33 or ord(c) > 126 for c in origin)
                    or not re.fullmatch(r'https?://[^/?#]+', origin)):
                return respond(403, {'erreur': 'origine_interdite'})
            parsed = urlsplit(origin)
            if (parsed.scheme != environ.get('wsgi.url_scheme') or parsed.username is not None
                    or parsed.password is not None or _authority(parsed.netloc) != self._hote):
                return respond(403, {'erreur': 'origine_interdite'})
            if not self._rate(environ.get('REMOTE_ADDR')):
                return respond(429, {'erreur': 'trop_de_tentatives'})
            content_type = environ.get('CONTENT_TYPE')
            if type(content_type) is not str or not re.fullmatch(r'application/x-www-form-urlencoded(?:;\s*charset=(?:utf-8|UTF-8))?', content_type):
                return respond(415, {'erreur': 'type_contenu_invalide'})
            if 'HTTP_TRANSFER_ENCODING' in environ:
                return respond(400, {'erreur': 'transfer_encoding_interdit'})
            length = environ.get('CONTENT_LENGTH')
            if type(length) is not str or not re.fullmatch(r'[0-9]{1,10}', length):
                return respond(400, {'erreur': 'longueur_invalide'})
            length = int(length)
            if length > 65536:
                return respond(413, {'erreur': 'corps_trop_gros'})
            raw = environ['wsgi.input'].read(length)
            if type(raw) is not bytes or len(raw) != length:
                return respond(400, {'erreur': 'longueur_invalide'})
            text = raw.decode('utf8')
            if re.search(r'%(?![0-9a-fA-F]{2})', text):
                raise ContratInvalide('formulaire_invalide')
            pairs = parse_qsl(text, keep_blank_values=True, strict_parsing=True,
                              encoding='utf8', errors='strict', max_num_fields=3)
            if len(pairs) != 3 or {k for k, _ in pairs} != {'nom', 'email', 'message'}:
                raise ContratInvalide('formulaire_invalide')
            valeurs = dict(pairs)
            if navigateur:
                # Native HTML forms encode textarea line endings as CRLF.
                valeurs['message'] = valeurs['message'].replace('\r\n', '\n')
                erreurs = _erreurs_message_contact(valeurs)
                if erreurs:
                    retenues = {champ: valeur for champ, valeur in valeurs.items() if champ not in erreurs}
                    formulaire = _construire_formulaire_contact(retenues, erreurs)
                    return respond(400, None, _page_contact(400, formulaire, erreurs))
            record = self._boite.enregistrer(self._site, valeurs)
            return respond(200, {'id': record['id'], 'sha256': record['sha256'],
                                 'statut': 'recu_localement', 'envoi_externe_effectue': False})
        except ContratInvalide as exc:
            if exc.args == ('file_attente_pleine',):
                return respond(429, {'erreur': 'file_attente_pleine'})
            return respond(400, {'erreur': 'requete_invalide'})
        except (ValueError, UnicodeError, TypeError, KeyError, AttributeError, OSError):
            return respond(400, {'erreur': 'requete_invalide'})
        except Exception:
            return respond(500, {'erreur': 'erreur_interne'})


def router_applications(api, contacts):
    if not callable(api) or not callable(contacts):
        raise ContratInvalide('application_invalide')
    owner = threading.get_ident()
    def application(environ, start):
        if threading.get_ident() != owner:
            raise ContratInvalide('thread_invalide')
        return (contacts if environ.get('PATH_INFO') == '/contact' else api)(environ, start)
    return application
