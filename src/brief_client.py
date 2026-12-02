"""Immutable, explicit facts for the first editorial workflow; no discovery."""
from dataclasses import dataclass
import hashlib
import json


INCONNUES = ("adresse", "horaires", "prix", "avis_clients", "certifications")


@dataclass(frozen=True)
class BriefClient:
    nom: str
    type_commerce: str
    offres: tuple[str, ...]
    ambiance: str
    adresse: None = None
    horaires: None = None
    prix: None = None
    avis_clients: None = None
    certifications: None = None
    details_offres: tuple[tuple[str, ...], ...] = ()
    details_accueil: tuple[str, ...] = ()

    def __post_init__(self):
        if (not isinstance(self.offres, tuple) or not 1 <= len(self.offres) <= 5
                or any(getattr(self, key) is not None for key in INCONNUES)):
            raise ValueError("Brief incompatible avec le contrat V1")
        values = (self.nom, self.type_commerce, self.ambiance, *self.offres)
        if any(not isinstance(v, str) or not v.strip() or len(v) > 150
               or any(not c.isprintable() for c in v) for v in values):
            raise ValueError("Fait de brief invalide")
        if len(set(self.offres)) != len(self.offres):
            raise ValueError("Offre dupliquee")
        if type(self.details_offres) is not tuple:
            raise ValueError("Details d'offres invalides")
        if type(self.details_accueil) is not tuple or len(self.details_accueil) > 3:
            raise ValueError("Details d'accueil invalides")
        if self.details_offres:
            if (len(self.details_offres) != len(self.offres)
                    or any(type(groupe) is not tuple or len(groupe) > 3 for groupe in self.details_offres)
                    or not any(self.details_offres)):
                raise ValueError("Details d'offres invalides")
        details = [detail for groupe in self.details_offres for detail in groupe]
        details.extend(self.details_accueil)
        if details:
            if any(type(detail) is not str or not 15 <= len(detail) <= 150
                   or detail != detail.strip() or not detail.endswith((".", "!", "?"))
                   or any(not c.isprintable() for c in detail) for detail in details):
                raise ValueError("Detail de brief invalide")
            cles = {" ".join(v.casefold().rstrip(".!?").split()) for v in details}
            titres = {" ".join(v.casefold().rstrip(".!?").split()) for v in self.offres}
            if len(cles) != len(details) or cles & titres:
                raise ValueError("Detail de brief duplique")

    def donnees(self):
        faits = {"nom": self.nom, "type_commerce": self.type_commerce,
                 "offres": list(self.offres), "ambiance": self.ambiance}
        if self.details_offres:
            faits["details_offres"] = [list(groupe) for groupe in self.details_offres]
        if self.details_accueil:
            faits["details_accueil"] = list(self.details_accueil)
        return {"faits_connus": faits,
                "informations_inconnues": {key: None for key in INCONNUES}}

    def empreinte(self):
        return hashlib.sha256(json.dumps(self.donnees(), ensure_ascii=False,
                              sort_keys=True, separators=(",", ":")).encode("utf8")).hexdigest()


def cafe_des_artisans():
    return BriefClient("Café des Artisans", "café de quartier",
                       ("cafés de spécialité", "pâtisseries artisanales"), "chaleureuse")
