"""Final-byte website workflow for a trusted local host, not a durable ledger.

Every operation rebuilds the final PNG/SEO/contact package from accepted source
data. Hashes establish consistency, not authenticity or externally verified facts.
Pure restore never reads a receipt path or repeats a business action. The caller
owns confined persistence and must explicitly verify files when appropriate.
Local delivery may leave partial files on error; no rollback or retry is claimed.
No model, network, publication, environment lookup or implicit filesystem reads.
"""
import base64
from datetime import datetime, timezone
from functools import wraps
import hashlib
import json
import math
from pathlib import Path
import re

from .contrats import ContratInvalide, enveloppe, empreinte, identifiant
from .orchestration import _ouvrir
from .web_complet import construire_site_complet, preparer_paquet_web
from .livraison_binaire import livrer_paquet_web, verifier_livraison_web, _zip


_MAX_SERIALIZED = 224 * 1024 * 1024
_MAX_IMAGE = 5 * 1024 * 1024
_FLUX_KEYS = {'version', 'commande_id', 'dossier_version', 'dossier_sha256',
              'configuration', 'configuration_sha256', 'paquet_manifeste',
              'paquet_sha256', 'etat', 'accord', 'livraison', 'evenements', 'flux_sha256'}
_CONFIG_KEYS = {'theme', 'placements', 'seo', 'contact'}
_PLACEMENT_KEYS = {'page_id', 'media_id', 'contenu_b64', 'texte_alternatif', 'droits'}
_SOURCE_STATES = {'contenus_valides', 'site_controle', 'livrable_local', 'livre_local'}


def _boundary(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ContratInvalide:
            raise
        except (ValueError, TypeError, KeyError, IndexError, AttributeError,
                UnicodeError, OverflowError, RecursionError, OSError):
            raise ContratInvalide('flux_web_invalide') from None
    return call


def _json_tree(value):
    """Reject coercions such as tuple->list, integer keys, subclasses and bytes."""
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for item in value:
            _json_tree(item)
        return
    if type(value) is dict and all(type(key) is str for key in value):
        for item in value.values():
            _json_tree(item)
        return
    raise ContratInvalide('json_invalide')


def _dump(value):
    _json_tree(value)
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True,
                     separators=(',', ':'), allow_nan=False).encode('utf8')
    if len(raw) > _MAX_SERIALIZED:
        raise ContratInvalide('flux_trop_gros')
    return raw


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ContratInvalide('json_duplique')
        result[key] = value
    return result


def _load(raw):
    return json.loads(raw.decode('utf8'), object_pairs_hook=_pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))


def _copy(value):
    return _load(_dump(value))


def _sha(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ContratInvalide('empreinte_invalide')
    return value


def _same(left, right):
    # Canonical bytes distinguish bool/int/float, unlike Python dict equality.
    return _dump(left) == _dump(right)


def _source(dossier):
    d = _ouvrir(dossier)
    if d['etat'] not in _SOURCE_STATES:
        raise ContratInvalide('source_non_validee')
    return d


def _configuration(encoded):
    enveloppe(encoded, _CONFIG_KEYS, {'version_rendu'})
    version_rendu = encoded.get('version_rendu', 1)
    if type(version_rendu) is not int or version_rendu not in (1, 2, 3):
        raise ContratInvalide('version_rendu_invalide')
    if type(encoded['placements']) is not list or len(encoded['placements']) > 32:
        raise ContratInvalide('placements_invalides')
    decoded = _copy(encoded)
    placements = []
    for item in encoded['placements']:
        enveloppe(item, _PLACEMENT_KEYS)
        text = item['contenu_b64']
        if type(text) is not str or len(text) > 4 * ((_MAX_IMAGE + 2) // 3):
            raise ContratInvalide('image_invalide')
        raw = base64.b64decode(text.encode('ascii'), validate=True)
        if len(raw) > _MAX_IMAGE or base64.b64encode(raw).decode('ascii') != text:
            raise ContratInvalide('image_invalide')
        place = {key: _copy(value) for key, value in item.items() if key != 'contenu_b64'}
        place['contenu'] = raw
        placements.append(place)
    decoded['placements'] = placements
    decoded['version_rendu'] = version_rendu
    return decoded


def _package(dossier, encoded):
    config = _configuration(encoded)
    return preparer_paquet_web(construire_site_complet(
        dossier['brief'], dossier['pieces']['pages'], **config))


def _timestamp(value):
    if type(value) is not str or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)', value):
        raise ContratInvalide('timestamp_invalide')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise ContratInvalide('timestamp_invalide')
    return parsed


def _event(action, author, state, sequence, previous=None):
    stamp = datetime.now(timezone.utc).isoformat()
    if previous is not None and _timestamp(stamp) < _timestamp(previous):
        raise ContratInvalide('horloge_incoherente')
    return {'sequence': sequence, 'action': action, 'auteur': author,
            'etat': state, 'timestamp': stamp}


def _origine_livraison(flux, archive):
    return empreinte([flux['commande_id'], flux['dossier_sha256'], flux['configuration_sha256'],
                      flux['paquet_sha256'], flux['accord'], flux['evenements'][:2], archive])


def _receipt(receipt, package, flux):
    """Pure producer-format validation; never inspect or open the claimed path."""
    enveloppe(receipt, {'livraison', 'archive', 'manifeste_sha256'})
    base = receipt['livraison']
    enveloppe(base, {'livraison_id', 'repertoire', 'fichiers', 'publication_effectuee'},
              {'origine_flux_sha256'})
    if ('origine_flux_sha256' in base
            and base['origine_flux_sha256'] != _origine_livraison(flux, receipt['archive'] is not None)):
        raise ContratInvalide('livraison_incoherente')
    delivery_id = identifiant(base['livraison_id'])
    location = base['repertoire']
    if (type(location) is not str or not location or location.startswith(('\\\\', '//'))
            or any(ord(character) < 32 for character in location)
            or not Path(location).is_absolute() or '..' in Path(location).parts
            or str(Path(location)) != location or Path(location).name != delivery_id
            or base['publication_effectuee'] is not False
            or not _same(base['fichiers'], package['manifeste'])):
        raise ContratInvalide('livraison_incoherente')
    manifest = json.dumps(base, ensure_ascii=False, sort_keys=True, indent=2,
                          allow_nan=False).encode('utf8')
    if _sha(receipt['manifeste_sha256']) != hashlib.sha256(manifest).hexdigest():
        raise ContratInvalide('manifeste_altere')
    archive = receipt['archive']
    if archive is not None:
        enveloppe(archive, {'chemin', 'sha256', 'taille'})
        if (type(archive['chemin']) is not str
                or archive['chemin'] != str(Path(location) / 'site.zip')
                or type(archive['taille']) is not int
                or not 0 <= archive['taille'] <= 201 * 1024 * 1024):
            raise ContratInvalide('archive_invalide')
        raw = _zip(package['fichiers'])  # Accepted deterministic in-memory writer.
        if archive['taille'] != len(raw) or _sha(archive['sha256']) != hashlib.sha256(raw).hexdigest():
            raise ContratInvalide('archive_incoherente')


def _validate(flux, dossier):
    """Reconstruct and validate the entire finite lifecycle on every operation."""
    d = _source(dossier)
    enveloppe(flux, _FLUX_KEYS)
    f = _copy(flux)
    if (type(f['version']) is not int or f['version'] not in (1, 2, 3)
            or type(f['dossier_version']) is not int
            or f['dossier_version'] != d['version']
            or f['commande_id'] != d['commande_id']
            or _sha(f['dossier_sha256']) != d['dossier_sha256']):
        raise ContratInvalide('dossier_obsolete')
    if _sha(f['configuration_sha256']) != empreinte(f['configuration']):
        raise ContratInvalide('configuration_alteree')
    package = _package(d, f['configuration'])
    if (not _same(f['paquet_manifeste'], package['manifeste'])
            or _sha(f['paquet_sha256']) != empreinte(package['manifeste'])):
        raise ContratInvalide('paquet_altere')
    if type(f['etat']) is not str:
        raise ContratInvalide('etat_invalide')
    accord = f['accord']
    if f['version'] == 1:
        if f['etat'] != 'a_controler' or accord is not None or f['livraison'] is not None:
            raise ContratInvalide('transition_invalide')
    else:
        enveloppe(accord, {'auteur', 'paquet_sha256', 'avis_visuel', 'acceptee', 'publication_autorisee'})
        identifiant(accord['auteur'])
        if (type(accord['avis_visuel']) is not bool or type(accord['acceptee']) is not bool
                or accord['publication_autorisee'] is not False
                or _sha(accord['paquet_sha256']) != f['paquet_sha256']
                or accord['acceptee'] and not accord['avis_visuel']):
            raise ContratInvalide('accord_invalide')
        if f['version'] == 2:
            expected = 'pret_a_livrer' if accord['acceptee'] else 'refuse'
            if f['etat'] != expected or f['livraison'] is not None:
                raise ContratInvalide('transition_invalide')
        elif f['etat'] != 'livre_local' or accord['acceptee'] is not True:
            raise ContratInvalide('transition_invalide')
        else:
            _receipt(f['livraison'], package, f)
    events = f['evenements']
    if type(events) is not list or not 1 <= len(events) <= 2048 or len(events) != f['version']:
        raise ContratInvalide('historique_invalide')
    expected_events = [('preparer_flux_web', 'systeme', 'a_controler')]
    if f['version'] >= 2:
        expected_events.append(('valider_flux_web', accord['auteur'],
                                'pret_a_livrer' if accord['acceptee'] else 'refuse'))
    if f['version'] == 3:
        expected_events.append(('livrer_flux_web', 'systeme', 'livre_local'))
    previous_time = None
    for sequence, (event, expected) in enumerate(zip(events, expected_events), 1):
        enveloppe(event, {'sequence', 'action', 'auteur', 'etat', 'timestamp'})
        if (type(event['sequence']) is not int or event['sequence'] != sequence
                or (event['action'], event['auteur'], event['etat']) != expected):
            raise ContratInvalide('historique_invalide')
        current_time = _timestamp(event['timestamp'])
        if previous_time is not None and current_time < previous_time:
            raise ContratInvalide('historique_invalide')
        previous_time = current_time
    if _sha(f['flux_sha256']) != empreinte({k: v for k, v in f.items() if k != 'flux_sha256'}):
        raise ContratInvalide('flux_altere')
    return f, package


def _finish(flux):
    flux['flux_sha256'] = empreinte({key: value for key, value in flux.items() if key != 'flux_sha256'})
    _dump(flux)
    return flux


@_boundary
def preparer_flux_web(dossier, theme, placements, seo, contact=None):
    d = _source(dossier)
    if type(placements) is not list or len(placements) > 32:
        raise ContratInvalide('placements_invalides')
    encoded = []
    for item in placements:
        enveloppe(item, {'page_id', 'media_id', 'contenu', 'texte_alternatif', 'droits'})
        raw = item['contenu']
        if type(raw) is not bytes or len(raw) > _MAX_IMAGE:
            raise ContratInvalide('image_invalide')
        value = {key: _copy(other) for key, other in item.items() if key != 'contenu'}
        value['contenu_b64'] = base64.b64encode(raw).decode('ascii')
        encoded.append(value)
    config = {'theme': _copy(theme), 'placements': encoded, 'version_rendu': 3,
              'seo': _copy(seo), 'contact': _copy(contact)}
    package = _package(d, config)
    flux = {'version': 1, 'commande_id': d['commande_id'], 'dossier_version': d['version'],
            'dossier_sha256': d['dossier_sha256'], 'configuration': config,
            'configuration_sha256': empreinte(config), 'paquet_manifeste': package['manifeste'],
            'paquet_sha256': empreinte(package['manifeste']), 'etat': 'a_controler',
            'accord': None, 'livraison': None,
            'evenements': [_event('preparer_flux_web', 'systeme', 'a_controler', 1)]}
    return _validate(_finish(flux), d)[0]


@_boundary
def valider_flux_web(flux, dossier, auteur, paquet_sha256, avis_visuel, acceptee):
    f, _ = _validate(flux, dossier)
    auteur = identifiant(auteur)
    if f['etat'] != 'a_controler':
        raise ContratInvalide('transition_interdite')
    if (type(avis_visuel) is not bool or type(acceptee) is not bool
            or _sha(paquet_sha256) != f['paquet_sha256'] or acceptee and not avis_visuel):
        raise ContratInvalide('accord_invalide')
    f['accord'] = {'auteur': auteur, 'paquet_sha256': paquet_sha256,
                   'avis_visuel': avis_visuel, 'acceptee': acceptee, 'publication_autorisee': False}
    f['etat'] = 'pret_a_livrer' if acceptee else 'refuse'
    f['version'] = 2
    f['evenements'].append(_event('valider_flux_web', auteur, f['etat'], 2,
                                  f['evenements'][-1]['timestamp']))
    return _validate(_finish(f), dossier)[0]


@_boundary
def livrer_flux_web(flux, dossier, racine_autorisee, livraison_id, archive=False):
    return _livrer_flux_web(flux, dossier, racine_autorisee, livraison_id, archive)


def _livrer_flux_web(flux, dossier, racine_autorisee, livraison_id, archive, *, horodatage=None):
    f, package = _validate(flux, dossier)
    if f['etat'] != 'pret_a_livrer':
        raise ContratInvalide('transition_interdite')
    if type(archive) is not bool:
        raise ContratInvalide('archive_invalide')
    identifiant(livraison_id)
    precedent = f['evenements'][-1]['timestamp']
    if horodatage is None:
        event = _event('livrer_flux_web', 'systeme', 'livre_local', 3, precedent)
    else:
        if _timestamp(horodatage) < _timestamp(precedent):
            raise ContratInvalide('horloge_incoherente')
        event = {'sequence': 3, 'action': 'livrer_flux_web', 'auteur': 'systeme',
                 'etat': 'livre_local', 'timestamp': horodatage}
    receipt = livrer_paquet_web(package, racine_autorisee, livraison_id, archive=archive,
                                origine_flux_sha256=_origine_livraison(f, archive))
    verifier_livraison_web(receipt, racine_autorisee)
    _receipt(receipt, package, f)
    f['livraison'] = _copy(receipt)
    f['etat'], f['version'] = 'livre_local', 3
    f['evenements'].append(event)
    return _validate(_finish(f), dossier)[0]


@_boundary
def exporter_zip_controle(flux, dossier):
    f, package = _validate(flux, dossier)
    if f['etat'] != 'a_controler':
        raise ContratInvalide('controle_indisponible')
    return _zip(package['fichiers'])


@_boundary
def serialiser_flux_web(flux, dossier):
    f, _ = _validate(flux, dossier)
    return _dump(f)


@_boundary
def charger_flux_web(raw, dossier):
    if type(raw) is not bytes or len(raw) > _MAX_SERIALIZED:
        raise ContratInvalide('json_invalide')
    return _validate(_load(raw), dossier)[0]
