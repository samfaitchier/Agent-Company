"""Append-only local snapshots with optimistic version conflict detection.

No process-wide locking or daemon. Pre-existing reparse points are rejected;
concurrent hostile directory replacement is outside the cooperative contract.
"""
import json
from pathlib import Path
from .contrats import ContratInvalide, identifiant
from .livraison import _inspect
from .orchestration import _ouvrir


class DepotDossiers:
    def __init__(self, racine):
        if not isinstance(racine, (str, Path)) or not str(racine).strip(): raise ContratInvalide('racine_invalide')
        root = Path(racine)
        if '..' in root.parts or str(root).startswith(('\\\\', '//')):
            raise ContratInvalide('racine_invalide')
        try: self.racine = _inspect(root.absolute()).resolve(strict=True)
        except OSError: raise ContratInvalide('racine_invalide') from None

    def _dossier(self, commande_id):
        return self.racine / identifiant(commande_id)

    def _versions(self, folder):
        try: folder.lstat()
        except FileNotFoundError: return []
        _inspect(folder)
        versions = []
        for path in folder.iterdir():
            if path.is_symlink() or path.is_junction(): raise ContratInvalide('lien_interdit')
            if not path.is_file() or not path.name.endswith('.json') or not path.stem.isascii() or not path.stem.isdecimal():
                raise ContratInvalide('stockage_invalide')
            number = int(path.stem)
            if number < 1 or path.name != str(number)+'.json': raise ContratInvalide('stockage_invalide')
            versions.append(number)
        if versions and sorted(versions) != list(range(1, max(versions)+1)):
            raise ContratInvalide('historique_incomplet')
        return sorted(versions)

    def enregistrer(self, dossier, version_attendue):
        d = _ouvrir(dossier)
        if type(version_attendue) is not int or version_attendue < 0: raise ContratInvalide('version_invalide')
        _inspect(self.racine)
        folder = self._dossier(d['commande_id'])
        versions = self._versions(folder)
        if (versions[-1] if versions else 0) != version_attendue or d['version'] != version_attendue+1:
            raise ContratInvalide('conflit_version')
        if versions:
            predecessor = self.charger(d['commande_id'], version_attendue)
            if (d['predecesseur_sha256'] != predecessor['dossier_sha256']
                    or d['evenements'][:-1] != predecessor['evenements']):
                raise ContratInvalide('historique_divergent')
        try:
            if not folder.exists(): folder.mkdir(exist_ok=False)
            _inspect(folder)
            path = folder / (str(d['version'])+'.json')
            with path.open('xb') as stream:
                stream.write(json.dumps(d, ensure_ascii=False, sort_keys=True).encode('utf8'))
        except FileExistsError: raise ContratInvalide('conflit_version') from None
        except OSError: raise ContratInvalide('stockage_io_refuse') from None
        return {'commande_id': d['commande_id'], 'version': d['version'], 'dossier_sha256': d['dossier_sha256']}

    def charger(self, commande_id, version=None):
        _inspect(self.racine)
        folder = self._dossier(commande_id); versions = self._versions(folder)
        if not versions: raise ContratInvalide('dossier_absent')
        target = versions[-1] if version is None else version
        if type(target) is not int or target not in versions: raise ContratInvalide('version_absente')
        path = folder / (str(target)+'.json')
        if path.is_symlink() or path.is_junction(): raise ContratInvalide('lien_interdit')
        try: dossier = json.loads(path.read_text(encoding='utf8'))
        except (OSError, ValueError): raise ContratInvalide('stockage_invalide') from None
        d = _ouvrir(dossier)
        if d['commande_id'] != commande_id or d['version'] != target: raise ContratInvalide('stockage_invalide')
        return d


def planifier_maintenance(livraison, controles):
    if type(livraison) is not dict or livraison.get('publication_effectuee') is not False:
        raise ContratInvalide('livraison_invalide')
    if type(controles) is not list or not controles or len(controles) > 32:
        raise ContratInvalide('controles_invalides')
    for name in controles: identifiant(name)
    if len(set(controles)) != len(controles): raise ContratInvalide('controle_duplique')
    return {'livraison_id': identifiant(livraison.get('livraison_id')), 'controles': list(controles),
            'execution_planifiee': False, 'service_actif': False, 'intervention_externe_autorisee': False}
