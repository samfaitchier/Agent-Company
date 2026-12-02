"""Confined local binary deliveries, never publication.

Existing trusted root and single writer required. lstat guards do not defeat a
hostile concurrent directory replacement. An approved flux stages writes in a
private directory bound to its receipt, then publishes the directory locally.
"""
from copy import deepcopy
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import zipfile

from .contrats import ContratInvalide, enveloppe, identifiant, empreinte
from .livraison import _component, _inspect
from .publication import verifier_charge

LIMIT = 200 * 1024 * 1024


def _root(value):
    if type(value) is not str and not isinstance(value, Path):
        raise ContratInvalide('racine_invalide')
    if not str(value).strip() or str(value).startswith(('\\\\', '//')) or '..' in Path(value).parts:
        raise ContratInvalide('racine_invalide')
    return _inspect(Path(os.path.abspath(value))).resolve(strict=True)


def _regular(path, maximum):
    _inspect(path.parent)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
            or info.st_size > maximum):
        raise ContratInvalide('fichier_invalide')
    with path.open('rb') as stream:
        raw = stream.read(maximum + 1)
    if len(raw) != info.st_size:
        raise ContratInvalide('lecture_incomplete')
    return raw


def _validate(files, inventory, archive):
    if type(files) is not dict or any(type(raw) is not bytes for raw in files.values()):
        raise ContratInvalide('charge_invalide')
    verifier_charge({'livraison_id': 'paquet-web', 'repertoire': 'local-non-publie',
                     'fichiers': inventory, 'publication_effectuee': False}, files)
    if sum(len(raw) for raw in files.values()) > LIMIT:
        raise ContratInvalide('charge_trop_grosse')
    for path in files:
        top = path.split('/')[0].casefold()
        if top == 'manifeste.json' or archive and top == 'site.zip':
            raise ContratInvalide('collision_metadonnees')


def _inventory(output):
    """No recursion through any raw reparse component, including directories."""
    files, directories = set(), set()
    pending = [output]
    while pending:
        parent = pending.pop()
        _inspect(parent)
        for path in parent.iterdir():
            info = path.lstat()
            if getattr(info, 'st_file_attributes', 0) & 0x400 or stat.S_ISLNK(info.st_mode):
                raise ContratInvalide('lien_interdit')
            name = path.relative_to(output).as_posix()
            if stat.S_ISDIR(info.st_mode):
                directories.add(name)
                pending.append(path)
            elif stat.S_ISREG(info.st_mode):
                files.add(name)
            else:
                raise ContratInvalide('fichier_invalide')
    return files, directories


def _zip(files):
    stream = BytesIO()
    with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_STORED) as archive:
        for name, raw in sorted(files.items()):
            item = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            item.create_system = 0
            item.external_attr = 0x20
            archive.writestr(item, raw)
    return stream.getvalue()


def _json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ContratInvalide('json_invalide')
            result[key] = value
        return result
    return json.loads(raw.decode('utf8'), object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))


def _write_new(path, raw):
    _inspect(path.parent)
    with path.open('xb') as stream:
        if stream.write(raw) != len(raw):
            raise OSError('short_write')


def _write_tree(output, files, missing=None):
    for name in sorted(files if missing is None else missing):
        path = output / name
        parent = output
        for part in name.split('/')[:-1]:
            _inspect(parent)
            parent = parent / part
            try:
                parent.lstat()
            except FileNotFoundError:
                parent.mkdir(exist_ok=False)
        _write_new(path, files[name])


def _complete_staging(stage, files):
    directories = {path.as_posix() for name in files for path in Path(name).parents
                   if path != Path('.')}
    current, current_dirs = _inventory(stage)
    if not current <= files.keys() or not current_dirs <= directories:
        raise ContratInvalide('collision_livraison')
    partial = {}
    for name in current:
        path = stage / name
        raw = files[name]
        # A partial belongs to this private attempt only if it is an exact
        # prefix of the expected bytes and is not shared with a different path.
        info = path.lstat()
        if info.st_nlink != 1 or info.st_size > len(raw):
            raise ContratInvalide('collision_livraison')
        saved = _regular(path, len(raw))
        if not raw.startswith(saved):
            raise ContratInvalide('collision_livraison')
        if len(saved) != len(raw):
            partial[name] = raw[len(saved):]
    for name, remaining in partial.items():
        with (stage / name).open('ab') as stream:
            if stream.write(remaining) != len(remaining):
                raise OSError('short_write')
    _write_tree(stage, files, files.keys() - current)


def _stage_delivery(root, output, files, receipt):
    scope = f'.p2-livraison-{output.name}-'
    stage = root / (scope + empreinte(receipt))
    related = [p.name for p in root.iterdir()
               if p.name.casefold().startswith(scope)
               and re.fullmatch('[0-9a-f]{64}', p.name.casefold()[len(scope):])]
    if related and related != [stage.name]:
        raise ContratInvalide('collision_livraison')
    if os.name == 'nt':
        # The reserved directory is longer than a user-supplied delivery ID.
        # Keep the canonical receipt path unchanged.
        stage = Path('\\\\?\\' + str(stage))
    if not related:
        stage.mkdir(exist_ok=False)
    _complete_staging(stage, files)
    if any(path.name.casefold() == output.name.casefold() for path in root.iterdir()):
        raise ContratInvalide('collision_livraison')
    stage.rename(output)


def livrer_paquet_web(paquet, racine_autorisee, livraison_id, archive=False, *, origine_flux_sha256=None):
    try:
        if type(archive) is not bool:
            raise ContratInvalide('archive_invalide')
        livraison_id = identifiant(livraison_id)
        enveloppe(paquet, {'fichiers', 'manifeste', 'publication_effectuee'})
        if paquet['publication_effectuee'] is not False:
            raise ContratInvalide('publication_interdite')
        files = deepcopy(paquet['fichiers'])
        inventory = deepcopy(paquet['manifeste'])
        _validate(files, inventory, archive)
        root = _root(racine_autorisee)
        output = root / livraison_id
        base = {'livraison_id': livraison_id, 'repertoire': str(output),
                'fichiers': inventory, 'publication_effectuee': False}
        if origine_flux_sha256 is not None:
            if type(origine_flux_sha256) is not str or not re.fullmatch('[0-9a-f]{64}', origine_flux_sha256):
                raise ContratInvalide('empreinte_invalide')
            base['origine_flux_sha256'] = origine_flux_sha256
        manifest = json.dumps(base, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode('utf8')
        raw = _zip(files) if archive else None
        ar = None if raw is None else {
            'chemin': str(output / 'site.zip'), 'sha256': hashlib.sha256(raw).hexdigest(), 'taille': len(raw)}
        receipt = {'livraison': base, 'archive': ar, 'manifeste_sha256': hashlib.sha256(manifest).hexdigest()}
        matches = [path.name for path in root.iterdir() if path.name.casefold() == livraison_id.casefold()]
        if matches:
            if matches != [livraison_id] or origine_flux_sha256 is None:
                raise ContratInvalide('collision_livraison')
            # Recover only verified payloads bound to this exact approved flux.
            # Derive the expected receipt from trusted inputs, never from that output.
            try:
                _inspect(output)
                if raw is not None and not os.path.lexists(output / 'site.zip'):
                    verifier_livraison_web({**receipt, 'archive': None}, root)
                    _write_new(output / 'site.zip', raw)
                verifier_livraison_web(receipt, root)
            except ContratInvalide:
                raise ContratInvalide('collision_livraison') from None
            return receipt
        if origine_flux_sha256 is not None:
            staged = {**files, 'manifeste.json': manifest}
            if raw is not None:
                staged['site.zip'] = raw
            _stage_delivery(root, output, staged, receipt)
        else:
            output.mkdir(exist_ok=False)
            _write_tree(output, files)
            _write_new(output / 'manifeste.json', manifest)
            if raw is not None:
                _write_new(output / 'site.zip', raw)
        verifier_livraison_web(receipt, root)
        return receipt
    except ContratInvalide:
        raise
    except (OSError, ValueError, TypeError, UnicodeError, OverflowError, RecursionError, zipfile.BadZipFile, RuntimeError):
        raise ContratInvalide('livraison_io_refusee') from None


def verifier_livraison_web(receipt, racine_autorisee):
    _verifier_livraison_web(receipt, racine_autorisee)
    return True


def lire_archive_livraison_web(receipt, racine_autorisee):
    """Return the exact verified bytes, without reopening the archive."""
    archive = _verifier_livraison_web(receipt, racine_autorisee)
    if archive is None:
        raise ContratInvalide('archive_absente')
    return archive


def _verifier_livraison_web(receipt, racine_autorisee):
    try:
        enveloppe(receipt, {'livraison', 'archive', 'manifeste_sha256'})
        base, ar = receipt['livraison'], receipt['archive']
        enveloppe(base, {'livraison_id', 'repertoire', 'fichiers', 'publication_effectuee'},
                  {'origine_flux_sha256'})
        if 'origine_flux_sha256' in base and (type(base['origine_flux_sha256']) is not str
                or not re.fullmatch('[0-9a-f]{64}', base['origine_flux_sha256'])):
            raise ContratInvalide('empreinte_invalide')
        livraison_id = identifiant(base['livraison_id'])
        root = _root(racine_autorisee)
        output = root / livraison_id
        # Equality of canonical producer serialization, BEFORE dereferencing receipt path.
        if type(base['repertoire']) is not str or base['repertoire'] != str(output):
            raise ContratInvalide('repertoire_invalide')
        if base['publication_effectuee'] is not False:
            raise ContratInvalide('publication_interdite')
        _inspect(output)
        if type(receipt['manifeste_sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', receipt['manifeste_sha256']):
            raise ContratInvalide('empreinte_invalide')
        manifest = _regular(output / 'manifeste.json', 1024 * 1024)
        if hashlib.sha256(manifest).hexdigest() != receipt['manifeste_sha256'] or empreinte(_json(manifest)) != empreinte(base):
            raise ContratInvalide('manifeste_altere')
        inventory = base['fichiers']
        if type(inventory) is not list or not 1 <= len(inventory) <= 256:
            raise ContratInvalide('inventaire_invalide')
        # Validate entire metadata and Windows path set before any payload read.
        paths = {}
        for item in inventory:
            enveloppe(item, {'chemin', 'sha256', 'taille'})
            name = item['chemin']
            if type(name) is not str or '\\' in name:
                raise ContratInvalide('chemin_invalide')
            for part in name.split('/'):
                _component(part)
            if (name in paths or type(item['taille']) is not int or not 0 <= item['taille'] <= LIMIT
                    or type(item['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', item['sha256'])):
                raise ContratInvalide('inventaire_invalide')
            paths[name] = item
        if sum(item['taille'] for item in inventory) > LIMIT:
            raise ContratInvalide('charge_trop_grosse')
        # verifier_charge checks case/prefix collisions; synthetic bytes are avoided for large entries.
        prefixes, leaves = {}, {name.casefold() for name in paths}
        if len(leaves) != len(paths):
            raise ContratInvalide('collision_chemin')
        for name in paths:
            parts = name.split('/')
            if parts[0].casefold() == 'manifeste.json' or ar is not None and parts[0].casefold() == 'site.zip':
                raise ContratInvalide('collision_metadonnees')
            for i in range(1, len(parts) + 1):
                prefix = '/'.join(parts[:i]); key = prefix.casefold()
                if key in prefixes and prefixes[key] != prefix or i < len(parts) and key in leaves:
                    raise ContratInvalide('collision_chemin')
                prefixes[key] = prefix
        expected_dirs = {'/'.join(name.split('/')[:i]) for name in paths for i in range(1, len(name.split('/')))}
        diskfiles, diskdirs = _inventory(output)
        if diskfiles != set(paths) | {'manifeste.json'} | ({'site.zip'} if ar is not None else set()) or diskdirs != expected_dirs:
            raise ContratInvalide('inventaire_disque_invalide')
        files = {name: _regular(output / name, paths[name]['taille']) for name in paths}
        _validate(files, inventory, ar is not None)
        if ar is not None:
            enveloppe(ar, {'chemin', 'sha256', 'taille'})
            if (type(ar['chemin']) is not str or ar['chemin'] != str(output / 'site.zip')
                    or type(ar['taille']) is not int or not 0 <= ar['taille'] <= LIMIT + 1024 * 1024
                    or type(ar['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}', ar['sha256'])):
                raise ContratInvalide('archive_invalide')
            raw = _regular(output / 'site.zip', ar['taille'])
            if len(raw) != ar['taille'] or hashlib.sha256(raw).hexdigest() != ar['sha256']:
                raise ContratInvalide('archive_alteree')
            with zipfile.ZipFile(BytesIO(raw)) as archive:
                entries = archive.infolist()
                names = [entry.filename for entry in entries]
                if len(names) != len(set(names)) or set(names) != set(files):
                    raise ContratInvalide('archive_invalide')
                for entry in entries:
                    if (entry.is_dir() or entry.file_size != len(files[entry.filename])
                            or entry.flag_bits & 1 or stat.S_ISLNK(entry.external_attr >> 16)):
                        raise ContratInvalide('archive_invalide')
                    with archive.open(entry) as stream:
                        if stream.read(len(files[entry.filename]) + 1) != files[entry.filename]:
                            raise ContratInvalide('archive_alteree')
            return raw
        return None
    except ContratInvalide:
        raise
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        raise ContratInvalide('verification_refusee') from None
