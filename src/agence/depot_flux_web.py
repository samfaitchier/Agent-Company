"""Confined append-only final-web snapshots and a trusted local owner-thread SDK.

Hashes check consistency, not authentication of declared authors. Existing roots
must be trusted and used by one cooperative writer. lstat/xb guards cannot stop
hostile concurrent directory replacement. Historical branches retain opaque JSON
content, while every branch path/type/leaf bound is inspected before selection.
Partial files are never removed; invalid selected snapshots block further writes.
There is no global lock, filesystem transaction, rollback, publication or service.

Delivery and snapshot persistence are separate. A completed delivery followed by
failed persistence raises a fixed diagnostic carrying an independent receipt.
The same approved delivery can finish its staged files and staged v3 snapshot
on replay. Conflicting output requires reconciliation before further delivery.
No account/authentication data is serialized. Portal/transport integration remains
separate work, and this module does not imply completion of the whole agency.
"""
from copy import deepcopy
from functools import wraps
import json
import os
from pathlib import Path
import re
import stat
import threading

from .contrats import ContratInvalide, enveloppe, empreinte, identifiant
from .livraison import _inspect
from .livraison_binaire import lire_archive_livraison_web, verifier_livraison_web
from .incidents_zip import DepotIncidentsZip
from .maintenance import _ajouter_incident, _resoudre_incident
from .orchestration import _ouvrir
from .orchestration_web import (serialiser_flux_web, charger_flux_web,
    preparer_flux_web, valider_flux_web, livrer_flux_web, _livrer_flux_web, exporter_zip_controle)
from .suivi import DepotDossiers


_MAX_FLUX = 224 * 1024 * 1024
_MAX_SNAPSHOT = _MAX_FLUX + 4096
_WRAPPER_KEYS = {'version_flux', 'predecesseur_sha256', 'flux_sha256',
                 'flux', 'enregistrement_sha256'}
_PREPARATION_V3 = re.compile(r'\.flux-3-([0-9a-f]{64})-((?:[0-9a-f]{2}){20,32})-([0-9a-f]{64})\.tmp')
_IMMUTABLE_FIELDS = ('commande_id', 'dossier_version', 'dossier_sha256',
    'configuration', 'configuration_sha256', 'paquet_manifeste', 'paquet_sha256')


def _boundary(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ContratInvalide:
            raise
        except (OSError, ValueError, TypeError, KeyError, IndexError,
                AttributeError, UnicodeError, OverflowError, RecursionError):
            raise ContratInvalide('stockage_flux_refuse') from None
    return call


def _sha(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ContratInvalide('empreinte_invalide')
    return value


def _positive(value):
    if type(value) is not int or value < 1:
        raise ContratInvalide('version_invalide')
    return value


def _raw_root(value):
    if type(value) is not str and not isinstance(value, Path):
        raise ContratInvalide('racine_invalide')
    text = str(value)
    if (not text.strip() or text.startswith(('\\\\', '//'))
            or any(ord(character) < 32 for character in text)):
        raise ContratInvalide('racine_invalide')
    path = Path(value)
    if '..' in path.parts:
        raise ContratInvalide('racine_invalide')
    return Path(os.path.abspath(path))


def _root(value):
    raw = _raw_root(value)
    return raw, _inspect(raw).resolve(strict=True)


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ContratInvalide('json_duplique')
        result[key] = value
    return result


def _parse(raw):
    return json.loads(raw.decode('utf8'), object_pairs_hook=_pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf8')


def _same(left, right):
    return _dump(left) == _dump(right)


def _demande_livraison_sha256(flux, livraison_id, archive):
    return empreinte([flux['flux_sha256'], livraison_id, archive])


def _source(dossier):
    source = _ouvrir(dossier)
    identifiant(source['commande_id'])
    _sha(source['dossier_sha256'])
    if source['etat'] not in {'contenus_valides', 'site_controle', 'livrable_local', 'livre_local'}:
        raise ContratInvalide('source_non_validee')
    return source


def _bounded_entries(folder, maximum):
    _inspect(folder)
    entries = []
    for entry in folder.iterdir():
        entries.append(entry)
        if len(entries) > maximum:
            raise ContratInvalide('stockage_plein_ou_invalide')
    return sorted(entries, key=lambda entry: entry.name)


def _kind(path, directory, *, accept_empty=False):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ContratInvalide('lien_interdit')
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise ContratInvalide('repertoire_invalide')
    else:
        minimum = 0 if accept_empty else 1
        if not stat.S_ISREG(info.st_mode) or not minimum <= info.st_size <= _MAX_SNAPSHOT:
            raise ContratInvalide('snapshot_invalide')
    return info


def _continuous(previous, current):
    if current['version'] != previous['version'] + 1:
        raise ContratInvalide('historique_divergent')
    for name in _IMMUTABLE_FIELDS:
        if not _same(previous[name], current[name]):
            raise ContratInvalide('historique_divergent')
    if not _same(previous['evenements'], current['evenements'][:-1]):
        raise ContratInvalide('historique_divergent')
    if previous['version'] == 1:
        if previous['etat'] != 'a_controler' or current['etat'] not in {'pret_a_livrer', 'refuse'}:
            raise ContratInvalide('transition_interdite')
    elif (previous['version'] != 2 or previous['etat'] != 'pret_a_livrer'
            or current['etat'] != 'livre_local'
            or not _same(previous['accord'], current['accord'])):
        raise ContratInvalide('transition_interdite')


class DepotFluxWeb:
    @_boundary
    def __init__(self, racine):
        self._owner = threading.get_ident()
        self._raw, self.racine = _root(racine)
        # Use the extended namespace only after resolving the guarded local root.
        # A full dossier hash can push even an ordinary root past MAX_PATH.
        self._stockage = Path('\\\\?\\' + str(self.racine)) if os.name == 'nt' else self.racine
        self._scan()

    def _owner_only(self):
        if threading.get_ident() != self._owner:
            raise ContratInvalide('thread_invalide')

    def _guard_root(self):
        self._owner_only()
        # Retain the original raw ancestor chain rather than only its resolution.
        if _inspect(self._raw).resolve(strict=True) != self.racine:
            raise ContratInvalide('racine_modifiee')
        _inspect(self.racine)

    def _scan(self):
        """Inspect ALL bounded paths and leaves before reading any snapshot JSON."""
        self._guard_root()
        tree = {}
        for command in _bounded_entries(self._stockage, 256):
            _kind(command, True)
            identifiant(command.name)  # Lowercase exact spelling prevents case aliases.
            branches = {}
            for branch in _bounded_entries(command, 128):
                _kind(branch, True)
                _sha(branch.name)
                versions = {}
                preparation = None
                for snapshot in _bounded_entries(branch, 3):
                    if _PREPARATION_V3.fullmatch(snapshot.name):
                        info = _kind(snapshot, False, accept_empty=True)
                        if preparation is not None or info.st_nlink != 1:
                            raise ContratInvalide('snapshot_incoherent')
                        preparation = snapshot
                        continue
                    _kind(snapshot, False)
                    match = re.fullmatch(r'flux-([123])\.json', snapshot.name)
                    if match is None:
                        raise ContratInvalide('nom_snapshot_invalide')
                    number = int(match[1])
                    if number in versions:
                        raise ContratInvalide('snapshot_duplique')
                    versions[number] = snapshot
                if preparation is not None and set(versions) != {1, 2}:
                    raise ContratInvalide('historique_incomplet')
                branches[branch.name] = versions
            tree[command.name] = branches
        return tree

    def _read(self, path, *, accept_empty=False):
        self._guard_root()
        _inspect(path.parent)
        info = _kind(path, False, accept_empty=accept_empty)
        with path.open('rb') as stream:
            raw = stream.read(_MAX_SNAPSHOT + 1)
        if len(raw) != info.st_size or len(raw) > _MAX_SNAPSHOT:
            raise ContratInvalide('lecture_incomplete')
        return raw

    def _chain(self, source, tree):
        paths = tree.get(source['commande_id'], {}).get(source['dossier_sha256'], {})
        versions = sorted(paths)
        if versions != list(range(1, len(versions) + 1)):
            raise ContratInvalide('historique_incomplet')
        records = []
        previous = None
        for number in versions:
            wrapper = _parse(self._read(paths[number]))
            enveloppe(wrapper, _WRAPPER_KEYS)
            if type(wrapper['version_flux']) is not int or wrapper['version_flux'] != number:
                raise ContratInvalide('version_invalide')
            predecessor = wrapper['predecesseur_sha256']
            if predecessor is not None:
                _sha(predecessor)
            if predecessor != (None if previous is None else previous['enregistrement_sha256']):
                raise ContratInvalide('historique_divergent')
            if _sha(wrapper['enregistrement_sha256']) != empreinte({
                    key: value for key, value in wrapper.items() if key != 'enregistrement_sha256'}):
                raise ContratInvalide('enregistrement_altere')
            flux_raw = _dump(wrapper['flux'])
            if len(flux_raw) > _MAX_FLUX:
                raise ContratInvalide('flux_trop_gros')
            flux = charger_flux_web(flux_raw, source)
            if (flux['version'] != number or flux['commande_id'] != source['commande_id']
                    or flux['dossier_sha256'] != source['dossier_sha256']
                    or _sha(wrapper['flux_sha256']) != flux['flux_sha256']):
                raise ContratInvalide('snapshot_incoherent')
            if previous is not None:
                _continuous(previous['flux'], flux)
            wrapper['flux'] = flux
            records.append(wrapper)
            previous = wrapper
        return records

    def _preparation_livraison(self, branch):
        self._guard_root()
        _inspect(branch)
        return next((path for path in _bounded_entries(branch, 3)
                     if _PREPARATION_V3.fullmatch(path.name)), None)

    def _horodatage_reprise(self, source, demande_sha256):
        branch = self._stockage / source['commande_id'] / source['dossier_sha256']
        stage = self._preparation_livraison(branch)
        if stage is None:
            return None
        demande, horodatage, _ = _PREPARATION_V3.fullmatch(stage.name).groups()
        if demande != demande_sha256:
            raise ContratInvalide('rapprochement_livraison_requis')
        return bytes.fromhex(horodatage).decode('ascii')

    def _publier_livraison(self, target, raw, wrapper, predecessor):
        flux = wrapper['flux']
        receipt = flux['livraison']
        demande = _demande_livraison_sha256(predecessor, receipt['livraison']['livraison_id'],
                                            receipt['archive'] is not None)
        horodatage = flux['evenements'][-1]['timestamp'].encode('ascii').hex()
        stage = target.with_name(f'.flux-3-{demande}-{horodatage}-{wrapper["enregistrement_sha256"]}.tmp')
        existing = self._preparation_livraison(target.parent)
        if existing is not None:
            if existing != stage:
                raise ContratInvalide('snapshot_incoherent')
            partial = self._read(stage, accept_empty=True)
            if not raw.startswith(partial):
                raise ContratInvalide('snapshot_incoherent')
            remaining = raw[len(partial):]
            if remaining:
                with stage.open('ab') as stream:
                    if stream.write(remaining) != len(remaining):
                        raise OSError('short_write')
        else:
            with stage.open('xb') as stream:
                if stream.write(raw) != len(raw):
                    raise OSError('short_write')
        if self._read(stage) != raw or os.path.lexists(target):
            raise ContratInvalide('verification_ecriture_refusee')
        stage.rename(target)

    @_boundary
    def enregistrer(self, flux, dossier, version_attendue):
        self._owner_only()
        if type(version_attendue) is not int or not 0 <= version_attendue <= 2:
            raise ContratInvalide('version_invalide')
        source = _source(dossier)  # No unvalidated source field enters a path.
        incoming_raw = serialiser_flux_web(flux, source)
        incoming = charger_flux_web(incoming_raw, source)
        if incoming['version'] != version_attendue + 1:
            raise ContratInvalide('conflit_version')
        tree = self._scan()
        records = self._chain(source, tree)
        if len(records) != version_attendue:
            raise ContratInvalide('conflit_version')
        if records:
            _continuous(records[-1]['flux'], incoming)
        command_id, source_hash = source['commande_id'], source['dossier_sha256']
        command_exists = command_id in tree
        branch_exists = source_hash in tree.get(command_id, {})
        if not command_exists and len(tree) >= 256:
            raise ContratInvalide('stockage_plein_ou_invalide')
        if not branch_exists and len(tree.get(command_id, {})) >= 128:
            raise ContratInvalide('stockage_plein_ou_invalide')
        wrapper = {'version_flux': incoming['version'],
                   'predecesseur_sha256': records[-1]['enregistrement_sha256'] if records else None,
                   'flux_sha256': incoming['flux_sha256'], 'flux': incoming}
        wrapper['enregistrement_sha256'] = empreinte(wrapper)
        raw = _dump(wrapper)
        if len(raw) > _MAX_SNAPSHOT:
            raise ContratInvalide('snapshot_trop_gros')
        # All semantic/tree/chain/capacity checks precede the first mkdir/write.
        self._guard_root()
        command = self._stockage / command_id
        if not command_exists:
            command.mkdir(exist_ok=False)
        _inspect(command)
        branch = command / source_hash
        if not branch_exists:
            branch.mkdir(exist_ok=False)
        _inspect(branch)
        target = branch / ('flux-' + str(incoming['version']) + '.json')
        if incoming['version'] == 3:
            self._publier_livraison(target, raw, wrapper, records[-1]['flux'])
        else:
            with target.open('xb') as stream:
                if stream.write(raw) != len(raw):
                    raise OSError('short_write')
        # Failed reread or verification retains every output, including partials.
        if self._read(target) != raw:
            raise ContratInvalide('verification_ecriture_refusee')
        verified = self._chain(source, self._scan())
        if len(verified) != incoming['version'] or not _same(verified[-1]['flux'], incoming):
            raise ContratInvalide('verification_ecriture_refusee')
        return deepcopy(verified[-1]['flux'])

    @_boundary
    def charger(self, dossier):
        self._owner_only()
        source = _source(dossier)
        records = self._chain(source, self._scan())
        if not records:
            raise ContratInvalide('flux_absent')
        return deepcopy(records[-1]['flux'])

    @_boundary
    def lister_versions(self, dossier):
        self._owner_only()
        source = _source(dossier)
        records = self._chain(source, self._scan())
        if not records:
            raise ContratInvalide('flux_absent')
        return [{'version_flux': item['version_flux'], 'flux_sha256': item['flux_sha256'],
                 'enregistrement_sha256': item['enregistrement_sha256']} for item in records]


class ClientFluxWebLocal:
    @_boundary
    def __init__(self, depot_dossiers, depot_flux, racine_livraisons, *, racine_incidents=None):
        self._owner = threading.get_ident()
        if type(depot_dossiers) is not DepotDossiers or type(depot_flux) is not DepotFluxWeb:
            raise ContratInvalide('depot_invalide')
        depot_flux._owner_only()
        self._sources, self._flux = depot_dossiers, depot_flux
        self._raw_delivery, self._delivery = _root(racine_livraisons)
        self._delivery_pending = None
        self._incidents = None
        if racine_incidents is not None:
            _, incidents = _root(racine_incidents)
            for reservee in (self._sources.racine, self._flux.racine, self._delivery):
                if incidents == reservee or incidents.is_relative_to(reservee):
                    raise ContratInvalide('racine_incidents_invalide')
            self._incidents = DepotIncidentsZip(incidents)

    def _owner_only(self):
        if threading.get_ident() != self._owner:
            raise ContratInvalide('thread_invalide')

    def _fresh(self, commande_id, version_dossier):
        self._owner_only()
        identifiant(commande_id)
        _positive(version_dossier)
        self._guard_delivery()
        # One-argument call loads LATEST, never an explicitly historical snapshot.
        dossier = self._sources.charger(commande_id)
        if dossier['version'] != version_dossier:
            raise ContratInvalide('version_obsolete')
        return _source(dossier)

    def _current(self, commande_id, version_dossier, version_flux):
        self._owner_only()
        _positive(version_flux)
        if version_flux > 3:
            raise ContratInvalide('version_invalide')
        dossier = self._fresh(commande_id, version_dossier)
        flux = self._flux.charger(dossier)
        if flux['version'] != version_flux:
            raise ContratInvalide('version_obsolete')
        return dossier, flux

    def _guard_delivery(self):
        self._owner_only()
        if _inspect(self._raw_delivery).resolve(strict=True) != self._delivery:
            raise ContratInvalide('racine_modifiee')
        _inspect(self._delivery)

    @_boundary
    def telecharger(self, commande_id, version_dossier, version_flux):
        _, flux = self._current(commande_id, version_dossier, version_flux)
        if flux['etat'] != 'livre_local':
            raise ContratInvalide('livraison_indisponible')
        return lire_archive_livraison_web(flux['livraison'], self._delivery)

    @_boundary
    def apercu_zip(self, commande_id, version_dossier, version_flux):
        dossier, flux = self._current(commande_id, version_dossier, version_flux)
        return exporter_zip_controle(flux, dossier)

    def _cle_incidents(self, commande_id, version_dossier, version_flux):
        if self._incidents is None:
            raise ContratInvalide('incidents_non_configures')
        dossier, flux = self._current(commande_id, version_dossier, version_flux)
        if flux['etat'] != 'livre_local':
            raise ContratInvalide('livraison_indisponible')
        lire_archive_livraison_web(flux['livraison'], self._delivery)
        return empreinte([commande_id, dossier['dossier_sha256'], flux['livraison']['archive']['sha256']])

    @_boundary
    def charger_incidents(self, commande_id, version_dossier, version_flux):
        cle = self._cle_incidents(commande_id, version_dossier, version_flux)
        return self._incidents.charger(cle)

    @_boundary
    def signaler_incident(self, commande_id, version_dossier, version_flux, revision_attendue,
                         incident_id, categorie, resume, auteur):
        cle = self._cle_incidents(commande_id, version_dossier, version_flux)
        return self._incidents.modifier(cle, revision_attendue,
            lambda incidents: _ajouter_incident(incidents, incident_id, categorie, resume, auteur))

    @_boundary
    def resoudre_incident(self, commande_id, version_dossier, version_flux, revision_attendue,
                         incident_id, preuve_sha256, auteur):
        cle = self._cle_incidents(commande_id, version_dossier, version_flux)
        return self._incidents.modifier(cle, revision_attendue,
            lambda incidents: _resoudre_incident(incidents, incident_id, preuve_sha256, auteur))

    @_boundary
    def preparer(self, commande_id, version_dossier, theme, placements, seo, contact=None):
        dossier = self._fresh(commande_id, version_dossier)
        flux = preparer_flux_web(dossier, theme, placements, seo, contact)
        return self._flux.enregistrer(flux, dossier, 0)

    @_boundary
    def decider(self, commande_id, version_dossier, version_flux, auteur,
                paquet_sha256, avis_visuel, acceptee):
        dossier, flux = self._current(commande_id, version_dossier, version_flux)
        updated = valider_flux_web(flux, dossier, auteur, paquet_sha256, avis_visuel, acceptee)
        return self._flux.enregistrer(updated, dossier, version_flux)

    @_boundary
    def livrer(self, commande_id, version_dossier, version_flux, livraison_id, archive=False):
        self._owner_only()
        if type(archive) is not bool:
            raise ContratInvalide('archive_invalide')
        identifiant(livraison_id)
        _positive(version_flux)
        if version_flux > 3:
            raise ContratInvalide('version_invalide')
        dossier = self._fresh(commande_id, version_dossier)
        request = (commande_id, version_dossier, version_flux, livraison_id, archive)
        if self._delivery_pending is not None and request != self._delivery_pending:
            raise ContratInvalide('rapprochement_livraison_requis')
        flux = self._flux.charger(dossier)
        if version_flux == 2 and flux['etat'] == 'livre_local':
            receipt = flux['livraison']
            if (receipt['livraison']['livraison_id'] != livraison_id
                    or (receipt['archive'] is not None) != archive):
                raise ContratInvalide('version_obsolete')
            verifier_livraison_web(receipt, self._delivery)
            self._delivery_pending = None
            return deepcopy(flux)
        if flux['version'] != version_flux:
            raise ContratInvalide('version_obsolete')
        if flux['etat'] != 'pret_a_livrer':
            raise ContratInvalide('transition_interdite')
        self._guard_delivery()
        # The accepted transition performs physical delivery AND receipt verification.
        demande = _demande_livraison_sha256(flux, livraison_id, archive)
        horodatage = self._flux._horodatage_reprise(dossier, demande)
        if horodatage is None:
            updated = livrer_flux_web(flux, dossier, self._delivery, livraison_id, archive=archive)
        else:
            updated = _livrer_flux_web(flux, dossier, self._delivery, livraison_id, archive,
                                       horodatage=horodatage)
        try:
            saved = self._flux.enregistrer(updated, dossier, version_flux)
            if not _same(saved, updated):
                raise ContratInvalide('snapshot_incoherent')
            self._delivery_pending = None
            return deepcopy(saved)
        except Exception as cause:
            self._delivery_pending = request
            error = ContratInvalide('livraison_effectuee_persistance_refusee')
            error.livraison = deepcopy(updated['livraison'])
            # The trusted caller can inspect the original failure; nothing is logged
            # or serialized, and the outward diagnostic/receipt stay fixed and safe.
            raise error from cause
