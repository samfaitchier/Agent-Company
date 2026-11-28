"""Pure command validation; provenance is a declaration, never verified truth.

Limits: commerce fields and fact keys 200 characters; objective, fact values,
source references and requirements 2000; pages 1..8; facts/sources 0..32;
requirements 0..32. Empty facts/sources describe an incomplete command.
"""
from copy import deepcopy
import re

from .contrats import ContratInvalide, empreinte, enveloppe, identifiant, texte


def _liste(value, maximum, minimum=0):
    if type(value) is not list or not minimum <= len(value) <= maximum:
        raise ContratInvalide('liste_invalide')
    return value


def _sha(value):
    if type(value) is not str or not re.fullmatch('[0-9a-fA-F]{64}', value):
        raise ContratInvalide('sha256_invalide')
    return value


def _unique(ids):
    if len(ids) != len(set(ids)):
        raise ContratInvalide('identifiant_duplique')


def analyser_commande(donnees):
    """Validate exactly the command schema and return an independent copy."""
    enveloppe(donnees, {'commande_id', 'commerce', 'objectif', 'pages',
                        'faits', 'sources', 'exigences'})
    identifiant(donnees['commande_id'])
    enveloppe(donnees['commerce'], {'nom', 'secteur'})
    for champ in ('nom', 'secteur'):
        texte(donnees['commerce'][champ], 200)
    texte(donnees['objectif'], 2000)
    pages = _liste(donnees['pages'], 8, 1)
    _unique([identifiant(page) for page in pages])
    sources = _liste(donnees['sources'], 32)
    for source in sources:
        enveloppe(source, {'id', 'reference', 'sha256'})
        identifiant(source['id'])
        texte(source['reference'], 2000)
        _sha(source['sha256'])
    _unique([source['id'] for source in sources])
    source_ids = {source['id'] for source in sources}
    faits = _liste(donnees['faits'], 32)
    for fait in faits:
        enveloppe(fait, {'id', 'cle', 'valeur', 'source_id'})
        identifiant(fait['id'])
        texte(fait['cle'], 200)
        texte(fait['valeur'], 2000)
        identifiant(fait['source_id'])
        if fait['source_id'] not in source_ids:
            raise ContratInvalide('source_inconnue')
    _unique([fait['id'] for fait in faits])
    for exigence in _liste(donnees['exigences'], 32):
        texte(exigence, 2000)
    # Also reject strings that cannot be represented as canonical UTF-8 JSON.
    empreinte(donnees)
    erreurs = []
    if not faits:
        erreurs.append('faits_manquants')
    if not sources:
        erreurs.append('sources_manquantes')
    return {'valide': not erreurs, 'erreurs': erreurs, 'brief': deepcopy(donnees)}
