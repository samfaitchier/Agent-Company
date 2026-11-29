"""Local incident tracking, no watcher, remote intervention or scheduled job."""
import re
from .contrats import ContratInvalide, identifiant, texte, enveloppe
from .orchestration import _ouvrir, _fin, _etat


def _valider_incidents(incidents):
    if type(incidents) is not list or len(incidents) > 100: raise ContratInvalide('incidents_invalides')
    ids = set()
    for item in incidents:
        if type(item) is not dict: raise ContratInvalide('incident_invalide')
        resolved = item.get('statut') == 'resolution_declaree'
        fields = {'id', 'categorie', 'resume', 'statut', 'auteur', 'preuve_resolution', 'intervention_externe'}
        enveloppe(item, fields | ({'auteur_resolution', 'verification_externe'} if resolved else set()))
        identifiant(item['id']); identifiant(item['auteur']); texte(item['resume'])
        if item['id'] in ids or type(item['categorie']) is not str or item['categorie'] not in {'contenu', 'affichage', 'accessibilite', 'securite', 'disponibilite'}:
            raise ContratInvalide('incident_invalide')
        ids.add(item['id'])
        if item['intervention_externe'] is not False or item['statut'] not in ['ouvert', 'resolution_declaree']:
            raise ContratInvalide('incident_invalide')
        if resolved:
            identifiant(item['auteur_resolution'])
            if (item['verification_externe'] is not False or type(item['preuve_resolution']) is not str
                    or not re.fullmatch('[a-f0-9]{64}', item['preuve_resolution'])): raise ContratInvalide('preuve_invalide')
        elif item['preuve_resolution'] is not None: raise ContratInvalide('preuve_invalide')


def signaler_incident(dossier, incident_id, categorie, resume, auteur):
    d = _ouvrir(dossier); _etat(d, 'livre_local')
    _ajouter_incident(d['pieces'].setdefault('incidents', []), incident_id, categorie, resume, auteur)
    return _fin(d, 'incident_signale', 'livre_local', auteur)


def _ajouter_incident(incidents, incident_id, categorie, resume, auteur):
    identifiant(incident_id); texte(resume, 2000)
    if type(categorie) is not str or categorie not in {'contenu', 'affichage', 'accessibilite', 'securite', 'disponibilite'}:
        raise ContratInvalide('categorie_invalide')
    if len(incidents) >= 100 or any(x['id'] == incident_id for x in incidents): raise ContratInvalide('incident_invalide')
    incidents.append({'id': incident_id, 'categorie': categorie, 'resume': resume, 'statut': 'ouvert',
                      'auteur': identifiant(auteur), 'preuve_resolution': None, 'intervention_externe': False})


def resoudre_incident(dossier, incident_id, preuve_sha256, auteur):
    d = _ouvrir(dossier); _etat(d, 'livre_local')
    _resoudre_incident(d['pieces'].get('incidents', []), incident_id, preuve_sha256, auteur)
    return _fin(d, 'incident_resolution_declaree', 'livre_local', auteur)


def _resoudre_incident(incidents, incident_id, preuve_sha256, auteur):
    identifiant(incident_id)
    if type(preuve_sha256) is not str or not re.fullmatch('[a-f0-9]{64}', preuve_sha256):
        raise ContratInvalide('preuve_invalide')
    matches = [x for x in incidents if x['id'] == incident_id]
    if len(matches) != 1 or matches[0]['statut'] != 'ouvert': raise ContratInvalide('incident_invalide')
    matches[0].update(statut='resolution_declaree', preuve_resolution=preuve_sha256,
                      auteur_resolution=identifiant(auteur), verification_externe=False)
