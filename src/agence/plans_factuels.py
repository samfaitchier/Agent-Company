"""Translate verified editorial plans into pages awaiting a dossier review."""
from hashlib import sha256

from src.brief_client import BriefClient
from src.redaction_factuelle import verifier_plan
from src.registre_faits import RegistreFaits

from .contrats import ContratInvalide, enveloppe, identifiant


def registre_redaction(brief):
    offres = [fait for fait in brief['faits'] if fait['cle'] == 'offre']
    ambiances = [fait for fait in brief['faits'] if fait['cle'] == 'ambiance']
    if not 1 <= len(offres) <= 5 or len(ambiances) != 1:
        raise ContratInvalide('faits_redaction_incomplets')
    try:
        brief_redaction = BriefClient(brief['commerce']['nom'], brief['commerce']['secteur'],
                                     tuple(fait['valeur'] for fait in offres), ambiances[0]['valeur'])
    except ValueError as exc:
        raise ContratInvalide('faits_redaction_invalides') from exc
    return RegistreFaits.depuis_brief(brief_redaction)


def assembler_plans_factuels(brief, plans):
    if not isinstance(plans, list) or len(plans) != len(brief['pages']):
        raise ContratInvalide('plans_factuels_incomplets')
    registre = registre_redaction(brief)

    pages, preuves = {}, {}
    for entree in plans:
        enveloppe(entree, {'page_id', 'plan'})
        page_id = identifiant(entree['page_id'])
        if page_id in pages or page_id not in brief['pages'] or type(entree['plan']) is not str:
            raise ContratInvalide('plan_page_invalide')
        original = entree['plan']
        controle = verifier_plan(registre, original)
        if not controle.controles_conformes:
            raise ContratInvalide('plan_factuel_non_conforme')
        document = controle.document
        pages[page_id] = {'id': page_id, 'titre': document.titre, 'blocs': [
            {'titre': 'Présentation', 'texte': '\n'.join((document.accroche, document.presentation, document.appel_action))},
        ]}
        preuves[page_id] = sha256(original.encode('utf-8')).hexdigest()
    return [pages[page_id] for page_id in brief['pages']], {
        'registre_redaction_sha256': registre.sha256(), 'plans_sha256': preuves,
    }
