"""Provider-neutral release/rollback plans. No transfer, activation or secret IO."""
from copy import deepcopy
import hashlib
import ipaddress
import re
from .contrats import ContratInvalide, enveloppe, empreinte, identifiant
from .livraison import _component


def verifier_charge(livraison,fichiers):
    enveloppe(livraison,{'livraison_id','repertoire','fichiers','publication_effectuee'})
    identifiant(livraison['livraison_id'])
    if (livraison['publication_effectuee'] is not False or type(livraison['repertoire']) is not str
            or type(livraison['fichiers']) is not list or not 1 <= len(livraison['fichiers']) <= 256
            or type(fichiers) is not dict): raise ContratInvalide('livraison_invalide')
    expected={}
    prefixes={}
    for item in livraison['fichiers']:
        enveloppe(item,{'chemin','sha256','taille'})
        path=item['chemin']
        if type(path) is not str or '\\' in path: raise ContratInvalide('chemin_invalide')
        for part in path.split('/'):_component(part)
        parts=path.split('/')
        for index in range(1,len(parts)+1):
            prefix='/'.join(parts[:index]); key=prefix.casefold()
            if key in prefixes and prefixes[key]!=prefix:
                raise ContratInvalide('collision_chemin')
            prefixes[key]=prefix
        if (path.casefold() in expected or type(item['taille']) is not int or item['taille'] < 0
                or type(item['sha256']) is not str or not re.fullmatch('[0-9a-f]{64}',item['sha256'])):
            raise ContratInvalide('inventaire_invalide')
        expected[path.casefold()]=item
    for item in expected.values():
        parts=item['chemin'].split('/')
        if any('/'.join(parts[:i]).casefold() in expected for i in range(1,len(parts))):
            raise ContratInvalide('collision_chemin')
    if set(fichiers)!={item['chemin'] for item in expected.values()}: raise ContratInvalide('charge_incomplete')
    for path,value in fichiers.items():
        if type(value) not in (str,bytes): raise ContratInvalide('charge_invalide')
        try:raw=value.encode('utf8') if type(value) is str else value
        except UnicodeError:raise ContratInvalide('charge_invalide') from None
        item=expected[path.casefold()]
        if len(raw)!=item['taille'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:
            raise ContratInvalide('charge_alteree')
    return True


def preparer_publication(livraison,fichiers,cible,livraison_precedente=None):
    verifier_charge(livraison,fichiers)
    enveloppe(cible,{'fournisseur','projet','domaine'})
    identifiant(cible['fournisseur']);identifiant(cible['projet'])
    domain=cible['domaine']
    if (type(domain) is not str or len(domain)>253 or '.' not in domain
            or any(not re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in domain.split('.'))):
        raise ContratInvalide('domaine_invalide')
    try:ipaddress.ip_address(domain)
    except ValueError:pass
    else:raise ContratInvalide('domaine_invalide')
    if livraison_precedente is not None:identifiant(livraison_precedente)
    result={'livraison_id':livraison['livraison_id'],'livraison_sha256':empreinte(livraison),
        'cible':deepcopy(cible),'livraison_precedente':livraison_precedente,
        'operations':['verifier_charge','transfert_a_autoriser','verification_distante_a_autoriser','activation_a_autoriser'],
        'autorisation_externe_requise':True,'publication_effectuee':False,'disponibilite_domaine_verifiee':False}
    result['plan_sha256']=empreinte(result)
    return result


def preparer_retour_arriere(plan,livraison_precedente,fichiers_precedents):
    enveloppe(plan,{'livraison_id','livraison_sha256','cible','livraison_precedente','operations',
        'autorisation_externe_requise','publication_effectuee','disponibilite_domaine_verifiee','plan_sha256'})
    if plan['plan_sha256']!=empreinte({k:v for k,v in plan.items() if k!='plan_sha256'}):
        raise ContratInvalide('plan_altere')
    verifier_charge(livraison_precedente,fichiers_precedents)
    if plan['livraison_precedente']!=livraison_precedente['livraison_id']: raise ContratInvalide('version_precedente_invalide')
    result={'action':'retour_arriere_prepare','cible':deepcopy(plan['cible']),
        'plan_origine_sha256':plan['plan_sha256'],'livraison_sha256':empreinte(livraison_precedente),
        'autorisation_externe_requise':True,'execution_effectuee':False,'version_distante_verifiee':False}
    result['plan_sha256']=empreinte(result)
    return result
