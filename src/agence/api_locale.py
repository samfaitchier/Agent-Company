"""Local SDK for a trusted, cooperative single-writer owner program.

Declared authors are not authenticated identities. This is not a public HTTP
service. Delivery and ledger writes are separate operations: a delivery created
before a ledger failure remains evidence, without publication or rollback.
"""
from copy import deepcopy
from pathlib import Path

from .contrats import ContratInvalide, enveloppe, identifiant
from .livraison import _inspect
from .suivi import DepotDossiers
from . import orchestration as metier
from . import maintenance


_SCHEMAS = {
    'ouvrir': None,
    'charger': set(),
    'valider_faits': {'auteur', 'registre_sha256', 'acceptee'},
    'soumettre_contenus': {'pages'},
    'soumettre_plans_factuels': {'dossier_sha256', 'plans'},
    'exporter_contexte_redaction': {'dossier_sha256'},
    'valider_contenus': {'auteur', 'pages_sha256', 'acceptee'},
    'produire_site': {'theme'},
    'autoriser_livraison_locale': {'auteur', 'site_sha256', 'avis_visuel'},
    'modifier_brief': {'auteur', 'commande'},
    'livrer_local': {'livraison_id'},
    'signaler_incident': {'incident_id', 'categorie', 'resume', 'auteur'},
    'resoudre_incident': {'incident_id', 'preuve_sha256', 'auteur'},
}


class ClientAgenceLocal:
    def __init__(self, depot, racine_livraisons=None):
        if type(depot) is not DepotDossiers:
            raise ContratInvalide('depot_invalide')
        self._depot = depot
        self._racine_livraisons = None
        if racine_livraisons is not None:
            if not isinstance(racine_livraisons, (str, Path)):
                raise ContratInvalide('racine_invalide')
            try:
                chemin = Path(racine_livraisons)
                if (not str(racine_livraisons).strip() or '..' in chemin.parts
                        or str(chemin).startswith(('\\\\', '//'))):
                    raise ContratInvalide('racine_invalide')
                self._racine_livraisons = _inspect(chemin.absolute()).resolve(strict=True)
            except (OSError, ValueError):
                raise ContratInvalide('racine_invalide') from None

    def executer(self, requete):
        """Validate, load latest, compare version, apply one fixed business action."""
        try:
            return self._executer(requete)
        except ContratInvalide:
            raise
        except (OSError, TypeError, ValueError, KeyError, IndexError,
                RecursionError, OverflowError):
            raise ContratInvalide('operation_locale_refusee') from None

    def _executer(self, requete):
        enveloppe(requete, {'action', 'commande_id', 'version_attendue', 'donnees'})
        action = requete['action']
        if type(action) is not str or action not in _SCHEMAS:
            raise ContratInvalide('action_inconnue')
        commande_id = identifiant(requete['commande_id'])
        version = requete['version_attendue']
        lecture_courante = action == 'charger' and version is None
        if not lecture_courante and (type(version) is not int or version < 0
                or (action == 'ouvrir' and version != 0)
                or (action != 'ouvrir' and version == 0)):
            raise ContratInvalide('version_invalide')
        donnees = requete['donnees']
        if action == 'ouvrir':
            dossier = metier.ouvrir_commande(donnees)
            if dossier['commande_id'] != commande_id:
                raise ContratInvalide('commande_differente')
        else:
            optionnels = ('motif',) if action == 'valider_contenus' else ()
            enveloppe(donnees, _SCHEMAS[action], optionnels)
            dossier = self._depot.charger(commande_id)
            if not lecture_courante and dossier['version'] != version:
                raise ContratInvalide('version_obsolete')
            if action == 'charger':
                return self._resultat(dossier)
            if action == 'exporter_contexte_redaction':
                return metier.exporter_contexte_redaction(dossier, donnees['dossier_sha256'])
            if action == 'valider_faits':
                dossier = metier.valider_faits(dossier, donnees['auteur'],
                    donnees['registre_sha256'], donnees['acceptee'])
            elif action == 'soumettre_contenus':
                dossier = metier.soumettre_contenus(dossier, donnees['pages'])
            elif action == 'soumettre_plans_factuels':
                dossier = metier.soumettre_plans_factuels(dossier, donnees['dossier_sha256'], donnees['plans'])
            elif action == 'valider_contenus':
                dossier = metier.valider_contenus(dossier, **donnees)
            elif action == 'produire_site':
                dossier = metier.produire_site(dossier, donnees['theme'])
            elif action == 'autoriser_livraison_locale':
                dossier = metier.autoriser_livraison_locale(dossier, donnees['auteur'],
                    donnees['site_sha256'], donnees['avis_visuel'])
            elif action == 'modifier_brief':
                dossier = metier.modifier_brief(dossier, donnees['commande'],
                    version, donnees['auteur'])
            elif action == 'livrer_local':
                if self._racine_livraisons is None:
                    raise ContratInvalide('livraison_non_configuree')
                dossier = metier.livrer_local(dossier, self._racine_livraisons,
                    donnees['livraison_id'])
            elif action == 'signaler_incident':
                dossier = maintenance.signaler_incident(dossier, donnees['incident_id'],
                    donnees['categorie'], donnees['resume'], donnees['auteur'])
            elif action == 'resoudre_incident':
                dossier = maintenance.resoudre_incident(dossier, donnees['incident_id'],
                    donnees['preuve_sha256'], donnees['auteur'])
        self._depot.enregistrer(dossier, version)
        return self._resultat(dossier)

    @staticmethod
    def _resultat(dossier):
        return {'commande_id': dossier['commande_id'], 'version': dossier['version'],
                'etat': dossier['etat'], 'dossier_sha256': dossier['dossier_sha256'],
                'dossier': deepcopy(dossier)}
