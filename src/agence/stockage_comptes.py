import json
import os
import sqlite3
import stat
from urllib.parse import quote
from pathlib import Path
from copy import deepcopy

from .contrats import ContratInvalide, identifiant


_SCHEMA_VERSION = 1
_MAX_COMPTES = 128
_MAX_COMMANDES = 128
_SEL_LENGTH = 32
_EMPREINTE_LENGTH = 32
_VALID_ROLES = frozenset({'proprietaire', 'operateur', 'client'})


def _validate_root(racine):
    if not isinstance(racine, (str, Path)):
        raise ContratInvalide('racine_invalide')
    try:
        root = Path(os.path.abspath(racine))
        if '\x00' in str(root):raise ContratInvalide('racine_invalide')
        for component in reversed((root, *root.parents)):
            info = component.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ContratInvalide('lien_interdit')
        if not root.is_dir():
            raise ContratInvalide('racine_invalide')
    except (OSError, ValueError, TypeError):
        raise ContratInvalide('racine_invalide') from None
    return root



def _validate_db_path(root_path, db_path):
    _validate_root(root_path)
    if db_path.parent != root_path:
        raise ContratInvalide('chemin_hors_racine')
    for candidate in [db_path, *[Path(str(db_path)+suffix) for suffix in ('-journal','-wal','-shm')]]:
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        except (OSError,ValueError):
            raise ContratInvalide('chemin_invalide') from None
        if not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
            raise ContratInvalide('lien_interdit')
    return db_path


def _validate_account_data(id, role, commandes, sel, empreinte):
    """Validate account data before storage."""
    identifiant(id)
    
    if type(role) is not str or role not in _VALID_ROLES:
        raise ContratInvalide('role_invalide')
    
    if type(commandes) is not list:
        raise ContratInvalide('commandes_invalide')
    if len(commandes) > _MAX_COMMANDES:
        raise ContratInvalide('commandes_trop_longues')
    for cmd in commandes:
        identifiant(cmd)
    if len(set(commandes)) != len(commandes):
        raise ContratInvalide('commandes_dupliquees')
    
    if type(sel) is not bytes or len(sel) != _SEL_LENGTH:
        raise ContratInvalide('sel_invalide')
    
    if type(empreinte) is not bytes or len(empreinte) != _EMPREINTE_LENGTH:
        raise ContratInvalide('empreinte_invalide')


def _row_to_account(row):
    try:
        if len(row) != 5 or type(row[2]) is not str:
            raise ContratInvalide('enregistrement_invalide')
        commands = json.loads(row[2])
        _validate_account_data(row[0], row[1], commands, row[3], row[4])
        return {'id': row[0], 'role': row[1], 'commandes': list(commands),
                'sel': row[3], 'empreinte': row[4]}
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ContratInvalide('enregistrement_invalide') from None



def _check_schema(connection):
    if connection.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
        raise ContratInvalide('schema_corrompu')
    objects = connection.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
    if set(objects) != {('table','schema_version'),('table','comptes')}:
        raise ContratInvalide('schema_incompatible')
    expected = {'schema_version': [('version','INTEGER',0,None,1)],
                'comptes': [('id','TEXT',0,None,1),('role','TEXT',1,None,0),('commandes','TEXT',1,None,0),('sel','BLOB',1,None,0),('empreinte','BLOB',1,None,0)]}
    trusted_sql = {
        'schema_version': 'CREATE TABLE schema_version (version INTEGER PRIMARY KEY)',
        'comptes': 'CREATE TABLE comptes (id TEXT PRIMARY KEY, role TEXT NOT NULL, commandes TEXT NOT NULL, sel BLOB NOT NULL, empreinte BLOB NOT NULL)'}
    for table, statement in trusted_sql.items():
        actual_sql = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if actual_sql is None or type(actual_sql[0]) is not str or ''.join(actual_sql[0].split()).casefold() != ''.join(statement.split()).casefold():
            raise ContratInvalide('schema_incompatible')
    for table, columns in expected.items():
        actual = [(r[1],r[2].upper(),r[3],r[4],r[5]) for r in connection.execute('PRAGMA table_info('+table+')')]
        if actual != columns or connection.execute('PRAGMA foreign_key_list('+table+')').fetchall():
            raise ContratInvalide('schema_incompatible')
    if connection.execute('SELECT version FROM schema_version').fetchall() != [(1,)]:
        raise ContratInvalide('schema_incompatible')
    rows = connection.execute('SELECT id,role,commandes,sel,empreinte FROM comptes LIMIT 129').fetchall()
    if len(rows) > 128:
        raise ContratInvalide('limite_comptes_atteinte')
    for row in rows:
        _row_to_account(row)


class StockageComptes:
    """Persistent account storage using SQLite under a confined root directory."""
    
    def __init__(self, racine):
        self._root = _validate_root(racine)
        self._db_path = _validate_db_path(self._root, self._root / 'comptes.sqlite')
        self._conn = None
        self._closed = False
        self._init_db()
    
    def _init_db(self):
        existing = self._db_path.exists()
        self._closed = True
        try:
            if existing:
                uri = 'file:' + quote(str(self._db_path).replace('\\', '/'), safe='/:') + '?mode=ro'
                inspection = sqlite3.connect(uri, uri=True, timeout=2)
                try:
                    _check_schema(inspection)
                finally:
                    inspection.close()
            else:
                with self._db_path.open('xb'):
                    pass
            _validate_db_path(self._root, self._db_path)
            self._conn = sqlite3.connect(str(self._db_path), isolation_level=None, timeout=2)
            if not existing:
                self._conn.execute('BEGIN IMMEDIATE')
                self._conn.execute('CREATE TABLE schema_version (version INTEGER PRIMARY KEY)')
                self._conn.execute('CREATE TABLE comptes (id TEXT PRIMARY KEY, role TEXT NOT NULL, commandes TEXT NOT NULL, sel BLOB NOT NULL, empreinte BLOB NOT NULL)')
                self._conn.execute('INSERT INTO schema_version VALUES (1)')
                self._conn.execute('COMMIT')
            _check_schema(self._conn)
            info = self._db_path.stat()
            self._identity = (info.st_dev, info.st_ino)
            self._closed = False
        except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError):
            if self._conn is not None:
                self._conn.close()
                self._conn = None
            raise ContratInvalide('stockage_invalide') from None

    
    def _check_open(self):
        if self._closed or self._conn is None:
            raise ContratInvalide('ferme')
        _validate_db_path(self._root, self._db_path)
        try:
            info = self._db_path.stat()
        except OSError:
            raise ContratInvalide('stockage_invalide') from None
        if (info.st_dev, info.st_ino) != self._identity:
            raise ContratInvalide('stockage_remplace')

    
    def _rollback(self):
        try:
            if self._conn.in_transaction:
                self._conn.execute('ROLLBACK')
        except sqlite3.Error:
            self.fermer()

    def _count_accounts(self):
        cursor = self._conn.execute('SELECT COUNT(*) FROM comptes')
        return cursor.fetchone()[0]
    
    def creer(self, id, role, commandes, sel, empreinte):
        """Create a new account record transactionally."""
        self._check_open()
        _validate_account_data(id, role, commandes, sel, empreinte)
        
        try:
            self._conn.execute('BEGIN IMMEDIATE')
            _check_schema(self._conn)
            if self._count_accounts() >= _MAX_COMPTES:
                raise ContratInvalide('limite_comptes_atteinte')
            # Check for existing account
            cursor = self._conn.execute('SELECT 1 FROM comptes WHERE id = ?', (id,))
            if cursor.fetchone() is not None:
                raise ContratInvalide('compte_existant')
            
            self._conn.execute(
                'INSERT INTO comptes (id, role, commandes, sel, empreinte) VALUES (?, ?, ?, ?, ?)',
                (id, role, json.dumps(commandes, ensure_ascii=False, separators=(',', ':')), sel, empreinte)
            )
            self._conn.execute('COMMIT')
        except ContratInvalide:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise ContratInvalide('operation_refusee') from None
    
    def charger(self, id):
        self._check_open()
        identifiant(id)
        try:
            _check_schema(self._conn)
            row = self._conn.execute('SELECT id,role,commandes,sel,empreinte FROM comptes WHERE id=?', (id,)).fetchone()
            if row is None:
                raise ContratInvalide('compte_inconnu')
            return _row_to_account(row)
        except sqlite3.Error:
            raise ContratInvalide('lecture_refusee') from None

    
    def associer(self, id, commandes):
        """Associate additional commands with an account transactionally."""
        self._check_open()
        identifiant(id)
        
        if type(commandes) is not list:
            raise ContratInvalide('commandes_invalide')
        if len(commandes) > _MAX_COMMANDES:
            raise ContratInvalide('commandes_trop_longues')
        for cmd in commandes:
            identifiant(cmd)
        if len(set(commandes)) != len(commandes):
            raise ContratInvalide('commandes_dupliquees')
        
        try:
            self._conn.execute('BEGIN IMMEDIATE')
            _check_schema(self._conn)
            # Load current account
            cursor = self._conn.execute(
                'SELECT id, role, commandes, sel, empreinte FROM comptes WHERE id = ?',
                (id,)
            )
            row = cursor.fetchone()
            if row is None:
                raise ContratInvalide('compte_inconnu')
            
            current_commandes = json.loads(row[2])
            # Merge commands (union, preserving uniqueness)
            merged = list(dict.fromkeys(current_commandes + commandes))
            if len(merged) > _MAX_COMMANDES:
                raise ContratInvalide('commandes_trop_longues')
            
            self._conn.execute(
                'UPDATE comptes SET commandes = ? WHERE id = ?',
                (json.dumps(merged, ensure_ascii=False, separators=(',', ':')), id)
            )
            self._conn.execute('COMMIT')
        except ContratInvalide:
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise ContratInvalide('operation_refusee') from None
    
    def fermer(self):
        if not self._closed and self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.Error:
                raise ContratInvalide('fermeture_refusee') from None
            finally:
                self._conn = None
                self._closed = True

    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.fermer()
        return False