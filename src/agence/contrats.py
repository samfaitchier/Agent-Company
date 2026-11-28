"""Common candidate contracts, owned by Codex; no effect on legacy contracts."""
import hashlib
import json
import re


class ContratInvalide(ValueError):
    """A fixed diagnostic code, never an echo of user/model content."""


def texte(value, maximum=2000):
    if (type(value) is not str or not value.strip() or len(value) > maximum
            or any(ord(c) < 32 and c not in '\n\t' for c in value)):
        raise ContratInvalide('texte_invalide')
    return value


def identifiant(value):
    if (type(value) is not str or not re.fullmatch(r'[a-z][a-z0-9_-]{0,47}', value)
            or value.upper() in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(10)), *(f'LPT{i}' for i in range(10))}):
        raise ContratInvalide('identifiant_invalide')
    return value


def enveloppe(value, requis, optionnels=()):
    if type(value) is not dict or not set(requis) <= set(value) <= set(requis) | set(optionnels):
        raise ContratInvalide('schema_invalide')
    return value


def empreinte(value):
    try:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf8')
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ContratInvalide('json_invalide') from None
    return hashlib.sha256(raw).hexdigest()
