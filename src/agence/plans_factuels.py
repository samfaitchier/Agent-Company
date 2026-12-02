"""Translate verified editorial plans into pages awaiting a dossier review."""
from hashlib import sha256
from itertools import groupby

from src.brief_client import BriefClient
from src.redaction_factuelle import verifier_plan
from src.registre_faits import RegistreFaits

from .contrats import ContratInvalide, enveloppe, identifiant


def registre_redaction(brief):
    offres = [fait for fait in brief['faits'] if fait['cle'] == 'offre']
    ambiances = [fait for fait in brief['faits'] if fait['cle'] == 'ambiance']
    if not 1 <= len(offres) <= 5 or len(ambiances) != 1:
        raise ContratInvalide('faits_redaction_incomplets')
    details = {fait['id']: [] for fait in offres}
    for fait in brief['faits']:
        if fait['cle'].startswith('detail_offre:'):
            offre = fait['cle'].removeprefix('detail_offre:')
            if offre not in details:
                raise ContratInvalide('detail_offre_sans_offre')
            details[offre].append(fait['valeur'])
    options = {}
    if any(details.values()):
        options['details_offres'] = tuple(tuple(details[fait['id']]) for fait in offres)
    presentation = tuple(fait['valeur'] for fait in brief['faits'] if fait['cle'] == 'detail_accueil')
    if presentation:
        options['details_accueil'] = presentation
    try:
        brief_redaction = BriefClient(brief['commerce']['nom'], brief['commerce']['secteur'],
                                     tuple(fait['valeur'] for fait in offres), ambiances[0]['valeur'],
                                     **options)
    except ValueError as exc:
        raise ContratInvalide('faits_redaction_invalides') from exc
    return RegistreFaits.depuis_brief(brief_redaction)


def _blocs_page(controle, registre):
    document = controle.document
    plat = [{'titre': 'Présentation', 'texte': '\n'.join((document.accroche, document.presentation))}]
    offres = {fait.id: fait.valeur for fait in registre.faits if fait.propriete == 'offre'}
    sections = []
    for texte, references in controle.segments_corps:
        associees = offres.keys() & set(references)
        cle = next(iter(associees)) if len(associees) == 1 else None
        sections.append((cle, texte))
    offres_citees = {cle for cle, _ in sections if cle is not None}
    enrichi = any(fait.propriete in ('detail_offre', 'detail_accueil') for fait in registre.faits)
    minimum = 1 if enrichi else 2
    if len(offres_citees) < minimum:
        return plat
    if enrichi:
        groupes = {}
        for cle, texte in sections:
            groupes.setdefault(cle, []).append(texte)
        return [{'titre': offres.get(cle, 'Présentation'), 'texte': ' '.join(textes)}
                for cle, textes in groupes.items()]
    blocs = [{'titre': offres.get(cle, 'Présentation'), 'texte': ' '.join(texte for _, texte in groupe)}
             for cle, groupe in groupby(sections, key=lambda section: section[0])]
    return blocs if len(blocs) <= 16 else plat


def assembler_plans_factuels(brief, plans):
    if not isinstance(plans, list) or len(plans) != len(brief['pages']):
        raise ContratInvalide('plans_factuels_incomplets')
    registre = registre_redaction(brief)

    pages, preuves = {}, {}
    ordre = brief['pages']
    destinations = dict(zip(ordre, ordre[1:] + ordre[:1])) if len(ordre) > 1 else {}
    enriched = any(fait.propriete in ('detail_offre', 'detail_accueil') for fait in registre.faits)
    faits_accueil = {fait.id for fait in registre.faits if fait.propriete == 'detail_accueil'}
    contacts = [fait['valeur'] for fait in brief['faits'] if fait['cle'] == 'courriel_contact']
    if enriched and len(contacts) > 1:
        raise ContratInvalide('courriel_contact_ambigu')
    couverture = set()
    pages_offres = set()
    for entree in plans:
        enveloppe(entree, {'page_id', 'plan'})
        page_id = identifiant(entree['page_id'])
        if page_id in pages or page_id not in brief['pages'] or type(entree['plan']) is not str:
            raise ContratInvalide('plan_page_invalide')
        original = entree['plan']
        controle = verifier_plan(registre, original, page_site=enriched or bool(destinations))
        if not controle.controles_conformes:
            raise ContratInvalide('plan_factuel_non_conforme')
        details_accueil = faits_accueil.intersection(controle.faits_soutenus)
        if details_accueil != (faits_accueil if page_id == ordre[0] else set()):
            raise ContratInvalide('details_accueil_hors_page')
        document = controle.document
        couverture.update(controle.faits_soutenus)
        page = {'id': page_id, 'titre': document.titre}
        if enriched:
            page['blocs'] = _blocs_page(controle, registre)
            if any(ref.startswith('detail_offre_') for _, refs in controle.segments_corps for ref in refs):
                pages_offres.add(page_id)
        elif page_id in destinations:
            page['appel_action'] = {'texte': document.appel_action, 'cible': destinations[page_id],
                                    'afficher_destination': True}
            page['blocs'] = _blocs_page(controle, registre)
        else:
            corps = (document.accroche, document.presentation, document.appel_action)
            page['blocs'] = [{'titre': 'Présentation', 'texte': '\n'.join(corps)}]
        pages[page_id] = page
        preuves[page_id] = sha256(original.encode('utf-8')).hexdigest()
    if couverture != {fait.id for fait in registre.faits}:
        raise ContratInvalide('faits_site_non_couverts')
    if enriched:
        premiere_offre = next((pid for pid in ordre if pid in pages_offres), None)
        for pid in ordre:
            if pid not in pages_offres and premiere_offre is not None:
                pages[pid]['appel_action'] = {'texte': 'Découvrir les offres', 'cible': premiere_offre}
            elif contacts:
                pages[pid]['appel_action'] = {'texte': 'Écrire par courriel', 'courriel': contacts[0]}
    return [pages[page_id] for page_id in brief['pages']], {
        'registre_redaction_sha256': registre.sha256(), 'plans_sha256': preuves,
    }
