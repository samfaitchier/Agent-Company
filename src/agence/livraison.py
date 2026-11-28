"""Exclusive local delivery; no publication, deletion or overwrite."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .contrats import ContratInvalide, identifiant


def _component(value):
    # A portable subset excludes Windows normalization and alternate streams.
    if (not value or value in {'.', '..'} or len(value) > 180
            or not re.fullmatch(r'[A-Za-z0-9_\-.]+', value)
            or value.endswith(('.', ' '))
            or value.split('.')[0].upper() in
            {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(10)),
             *(f'LPT{i}' for i in range(10))}):
        raise ContratInvalide('chemin_invalide')


def _inspect(path):
    """lstat each prefix before any dereferencing operation."""
    current = None
    for part in path.parts:
        current = Path(part) if current is None else current / part
        info = current.lstat()
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            raise ContratInvalide('lien_interdit')
        if not stat.S_ISDIR(info.st_mode):
            raise ContratInvalide('racine_invalide')
    return path


def preparer_livraison(fichiers, racine_autorisee, identifiant_livraison):
    """Keep partial outputs on I/O failure, and report success only at the end.

    Component checks reject pre-existing reparse points. As for any portable
    pathlib writer, concurrent hostile replacement of directories is outside
    this local, single-writer contract.
    """
    livraison_id = identifiant(identifiant_livraison)
    if type(fichiers) is not dict or not 1 <= len(fichiers) <= 256:
        raise ContratInvalide('fichiers_invalides')
    payload = []
    names = {}
    for name, content in fichiers.items():
        if type(name) is not str or type(content) is not str or '\\' in name:
            raise ContratInvalide('fichiers_invalides')
        parts = name.split('/')
        for part in parts:
            _component(part)
        if parts[0].casefold() == 'manifeste.json':
            raise ContratInvalide('collision_manifeste')
        # Catch both file collisions and differently-cased parent directories.
        for index in range(1, len(parts) + 1):
            original = '/'.join(parts[:index])
            key = original.casefold()
            if key in names and names[key] != original:
                raise ContratInvalide('collision_chemin')
            names[key] = original
        try:
            raw = content.encode('utf8')
        except UnicodeError:
            raise ContratInvalide('utf8_invalide') from None
        payload.append((name, parts, raw))
    file_names = {name.casefold() for name in fichiers}
    for _, parts, _ in payload:
        if any('/'.join(parts[:i]).casefold() in file_names for i in range(1, len(parts))):
            raise ContratInvalide('collision_chemin')
    if type(racine_autorisee) not in (str, Path) and not isinstance(racine_autorisee, Path):
        raise ContratInvalide('racine_invalide')
    root_text = str(racine_autorisee)
    if not root_text.strip() or root_text.startswith(('\\\\', '//')):
        raise ContratInvalide('racine_invalide')
    try:
        root = Path(racine_autorisee)
        if '..' in root.parts or not str(root):
            raise ContratInvalide('racine_invalide')
        # abspath does not follow links; inspection must precede resolve.
        root = _inspect(Path(os.path.abspath(root)))
        root = root.resolve(strict=True)
        if any(child.name.casefold() == livraison_id.casefold() for child in root.iterdir()):
            raise ContratInvalide('collision_livraison')
        output = root / livraison_id
        output.mkdir(exist_ok=False)
        inventory = []
        for name, parts, raw in sorted(payload):
            parent = output
            for part in parts[:-1]:
                _inspect(parent)
                parent = parent / part
                try:
                    parent.lstat()
                except FileNotFoundError:
                    parent.mkdir(exist_ok=False)
                _inspect(parent)
            _inspect(parent)
            target = parent / parts[-1]
            # xb prevents overwrites including a last-component symlink.
            with target.open('xb') as stream:
                stream.write(raw)
            inventory.append({'chemin': name, 'sha256': hashlib.sha256(raw).hexdigest(),
                              'taille': len(raw)})
        result = {'livraison_id': livraison_id, 'repertoire': str(output),
                  'fichiers': inventory, 'publication_effectuee': False}
        _inspect(output)
        with (output / 'manifeste.json').open('xb') as stream:
            stream.write(json.dumps(result, ensure_ascii=False, sort_keys=True,
                                    indent=2).encode('utf8'))
    except (OSError, ValueError) as error:
        if isinstance(error, ContratInvalide):
            raise
        raise ContratInvalide('livraison_io_refusee') from None
    return result
