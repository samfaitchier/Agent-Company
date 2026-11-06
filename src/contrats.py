from dataclasses import dataclass, field
from uuid import uuid4


@dataclass
class Mission:
    objectif: str
    responsable: str
    criteres_reussite: list[str]
    contraintes: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: str(uuid4()))

    def est_valide(self) -> bool:
        return (
            bool(self.objectif.strip())
            and bool(self.responsable.strip())
            and bool(self.criteres_reussite)
            and all(c.strip() for c in self.criteres_reussite)
        )
