from dataclasses import dataclass

from src.contrats import Mission


@dataclass
class ResultatMission:
    mission_id: str
    agent: str
    succes: bool
    livrable: str


class AgentSimule:
    def __init__(self, nom: str):
        self.nom = nom

    def executer(self, mission: Mission) -> ResultatMission:
        return ResultatMission(
            mission_id=mission.id,
            agent=self.nom,
            succes=True,
            livrable=f"Simulation : {mission.objectif}"
        )
