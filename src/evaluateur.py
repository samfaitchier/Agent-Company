from dataclasses import dataclass

from src.contrats import Mission
from src.agents import ResultatMission


@dataclass
class Evaluation:
    valide: bool
    raison: str


class Evaluateur:
    def verifier(
        self,
        mission: Mission,
        resultat: ResultatMission
    ) -> Evaluation:

        if resultat.mission_id != mission.id:
            return Evaluation(False, "Identifiant incorrect")

        if resultat.agent != mission.responsable:
            return Evaluation(False, "Agent incorrect")

        if not resultat.succes:
            return Evaluation(False, "Agent signale un echec")

        if not resultat.livrable.strip():
            return Evaluation(False, "Livrable vide")

        return Evaluation(True, "Controles structurels reussis")
