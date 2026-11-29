"""Local incident revisions for a verified delivery, separate from its snapshots."""
from contextlib import closing
import json
import sqlite3
import stat

from .contrats import ContratInvalide
from .livraison import _inspect
from .maintenance import _valider_incidents


class DepotIncidentsZip:
    def __init__(self, racine):
        self._racine = racine
        self._chemin = racine / 'incidents-zip.sqlite3'
        try:
            with closing(self._connexion('rwc')) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS suivi (cle TEXT PRIMARY KEY, '
                           'revision INTEGER NOT NULL, incidents TEXT NOT NULL)')
        except sqlite3.Error as exc:
            raise ContratInvalide('stockage_incidents_refuse') from exc

    def _connexion(self, mode):
        _inspect(self._racine)
        for suffix in ('', '-journal', '-wal', '-shm'):
            try:
                meta = self._chemin.with_name(self._chemin.name + suffix).lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1
                    or getattr(meta, 'st_file_attributes', 0) & 0x400):
                raise ContratInvalide('stockage_incidents_refuse')
        return sqlite3.connect(f'{self._chemin.as_uri()}?mode={mode}', uri=True, timeout=2)

    @staticmethod
    def _charger(db, cle):
        ligne = db.execute('SELECT revision, incidents FROM suivi WHERE cle = ?', (cle,)).fetchone()
        if ligne is None:
            return {'revision': 0, 'incidents': []}
        revision, raw = ligne
        if type(revision) is not int or revision < 1 or type(raw) is not str or len(raw) > 512000:
            raise ContratInvalide('suivi_incidents_invalide')
        incidents = json.loads(raw)
        _valider_incidents(incidents)
        return {'revision': revision, 'incidents': incidents}

    def charger(self, cle):
        try:
            with closing(self._connexion('ro')) as db:
                return self._charger(db, cle)
        except (sqlite3.Error, ValueError) as exc:
            if isinstance(exc, ContratInvalide):
                raise
            raise ContratInvalide('stockage_incidents_refuse') from exc

    def modifier(self, cle, revision_attendue, modifier_incidents):
        if type(revision_attendue) is not int or revision_attendue < 0:
            raise ContratInvalide('revision_incidents_invalide')
        try:
            with closing(self._connexion('rw')) as db, db:
                db.execute('BEGIN IMMEDIATE')
                suivi = self._charger(db, cle)
                if suivi['revision'] != revision_attendue:
                    raise ContratInvalide('conflit_incidents')
                modifier_incidents(suivi['incidents'])
                _valider_incidents(suivi['incidents'])
                suivi['revision'] += 1
                raw = json.dumps(suivi['incidents'], ensure_ascii=False, allow_nan=False)
                db.execute('INSERT INTO suivi (cle, revision, incidents) VALUES (?, ?, ?) '
                           'ON CONFLICT(cle) DO UPDATE SET revision=excluded.revision, incidents=excluded.incidents',
                           (cle, suivi['revision'], raw))
                return suivi
        except (sqlite3.Error, ValueError) as exc:
            if isinstance(exc, ContratInvalide):
                raise
            raise ContratInvalide('stockage_incidents_refuse') from exc
