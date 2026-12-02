"""Facts declared in an explicit client brief, never discovered from model output.

Hashes bind bytes and provenance; they do not independently certify truth.
"""
from dataclasses import asdict, dataclass
import hashlib
import json

from src.brief_client import BriefClient, INCONNUES


def empreinte(valeur):
    return hashlib.sha256(json.dumps(valeur, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode("utf8")).hexdigest()


INCONNUES_FACTUELLES = INCONNUES + (
    "fabrication_sur_place", "origine_produits", "reputation", "methodes_preparation")


@dataclass(frozen=True)
class FaitAutorise:
    id: str
    propriete: str
    valeur: str
    type_valeur: str
    provenance: str
    statut_verification: str
    source_sha256: str
    brief_sha256: str

    def sha256(self):
        return empreinte(asdict(self))


def _faits(brief):
    valeurs = [("nom", "nom", brief.nom), ("type_commerce", "type_commerce", brief.type_commerce),
               ("ambiance", "ambiance", brief.ambiance)]
    valeurs += [(f"offre_{i}", "offre", v) for i, v in enumerate(brief.offres)]
    valeurs += [(f"detail_offre_{i}_{j}", "detail_offre", detail)
                for i, groupe in enumerate(brief.details_offres) for j, detail in enumerate(groupe)]
    valeurs += [(f"detail_accueil_{i}", "detail_accueil", detail)
                for i, detail in enumerate(brief.details_accueil)]
    return tuple(FaitAutorise(i, p, v, "texte", "brief_client_declare",
                             "declare_non_verifie_independamment", brief.empreinte(), brief.empreinte())
                 for i, p, v in valeurs)


@dataclass(frozen=True)
class RegistreFaits:
    brief: BriefClient
    faits: tuple[FaitAutorise, ...]

    def __post_init__(self):
        if (type(self.brief) is not BriefClient or type(self.faits) is not tuple
                or self.faits != _faits(self.brief)):
            raise ValueError("Registre incompatible avec le brief autorise")

    @classmethod
    def depuis_brief(cls, brief):
        if type(brief) is not BriefClient:
            raise ValueError("Brief explicite requis")
        return cls(brief, _faits(brief))

    def trouver(self, identifiant):
        return next((f for f in self.faits if f.id == identifiant), None)

    def reference(self, identifiant):
        fait = self.trouver(identifiant)
        if fait is None:
            raise ValueError("Fait non autorise")
        return {"id": fait.id, "sha256": fait.sha256()}

    def donnees(self):
        return {"schema_version": 1, "brief_sha256": self.brief.empreinte(),
                "faits": [asdict(f) | {"sha256": f.sha256()} for f in self.faits],
                "inconnues": {key: None for key in INCONNUES_FACTUELLES}}

    def sha256(self):
        return empreinte(self.donnees())
