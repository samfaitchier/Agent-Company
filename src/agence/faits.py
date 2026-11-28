"""Pure declaration registry and exact citation checks; no external truth check.

Assertions: list of 0..128 entries with text 1..2000 characters. Empty lists
return a_revoir. Hashes check internal consistency, not the author's identity.
"""
from .briefs import analyser_commande, _liste, _sha, _unique
from .contrats import ContratInvalide, empreinte, enveloppe, identifiant, texte


STATUT = 'declare_non_verifie_independamment'
CHAMPS_FAIT = {'id', 'cle', 'valeur', 'source_id', 'statut'}


def construire_registre(brief):
    controle = analyser_commande(brief)
    if not controle['valide']:
        raise ContratInvalide('brief_incomplet')
    copie = controle['brief']
    faits = []
    for original in copie['faits']:
        fait = dict(original, statut=STATUT)
        fait['sha256'] = empreinte(fait)
        faits.append(fait)
    registre = {'commande_id': copie['commande_id'],
                'brief_sha256': empreinte(copie), 'faits': faits}
    registre['registre_sha256'] = empreinte(registre)
    return registre


def _valider_registre(registre):
    enveloppe(registre, {'commande_id', 'brief_sha256', 'faits', 'registre_sha256'})
    identifiant(registre['commande_id'])
    _sha(registre['brief_sha256'])
    _sha(registre['registre_sha256'])
    for fait in _liste(registre['faits'], 32, 1):
        enveloppe(fait, CHAMPS_FAIT | {'sha256'})
        identifiant(fait['id'])
        identifiant(fait['source_id'])
        texte(fait['cle'], 200)
        texte(fait['valeur'], 2000)
        if type(fait['statut']) is not str or fait['statut'] != STATUT:
            raise ContratInvalide('statut_fait_invalide')
        _sha(fait['sha256'])
        if fait['sha256'] != empreinte({k: fait[k] for k in CHAMPS_FAIT}):
            raise ContratInvalide('empreinte_fait_invalide')
    _unique([fait['id'] for fait in registre['faits']])
    if registre['registre_sha256'] != empreinte({
            k: registre[k] for k in ('commande_id', 'brief_sha256', 'faits')}):
        raise ContratInvalide('empreinte_registre_invalide')


def verifier_affirmations(registre, affirmations):
    """Refuse broken references; exact values supported, paraphrases unproved.

    Malformed assertion envelopes raise ContratInvalide. Invalid registries
    produce a refusal, including when there are no assertions to check.
    """
    _liste(affirmations, 128)
    for affirmation in affirmations:
        enveloppe(affirmation, {'fait_id', 'empreinte_fait', 'texte'})
        identifiant(affirmation['fait_id'])
        _sha(affirmation['empreinte_fait'])
        texte(affirmation['texte'], 2000)
    empreinte(affirmations)
    try:
        _valider_registre(registre)
    except ContratInvalide:
        return {'statut': 'refuse',
                'decisions': [{'decision': 'refuse', 'codes': ['registre_invalide']}],
                'verite_externe_verifiee': False}
    faits = {fait['id']: fait for fait in registre['faits']}
    decisions = []
    for affirmation in affirmations:
        fait = faits.get(affirmation['fait_id'])
        if fait is None:
            decision, codes = 'refuse', ['fait_inconnu']
        elif affirmation['empreinte_fait'] != fait['sha256']:
            decision, codes = 'refuse', ['empreinte_fait_invalide']
        elif affirmation['texte'] != fait['valeur']:
            decision, codes = 'a_revoir', ['paraphrase_non_demontree']
        else:
            decision, codes = 'soutenue', []
        decisions.append({'decision': decision, 'codes': codes})
    statut = 'controle_reussi'
    if not decisions or any(d['decision'] == 'a_revoir' for d in decisions):
        statut = 'a_revoir'
    if any(d['decision'] == 'refuse' for d in decisions):
        statut = 'refuse'
    return {'statut': statut, 'decisions': decisions,
            'verite_externe_verifiee': False}
