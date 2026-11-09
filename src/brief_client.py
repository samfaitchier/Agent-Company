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

    def donnees(self):
        return {"faits_connus": {"nom": self.nom, "type_commerce": self.type_commerce,
                                 "offres": list(self.offres), "ambiance": self.ambiance},
                "informations_inconnues": {key: None for key in INCONNUES}}

    def empreinte(self):
        return hashlib.sha256(json.dumps(self.donnees(), ensure_ascii=False,
                              sort_keys=True, separators=(",", ":")).encode("utf8")).hexdigest()


def cafe_des_artisans():
    return BriefClient("Café des Artisans", "café de quartier",
                       ("cafés de spécialité", "pâtisseries artisanales"), "chaleureuse")
