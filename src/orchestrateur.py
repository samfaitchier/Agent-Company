from dataclasses import dataclass

from src.contrats import Mission
from src.agents import AgentSimule, ResultatMission


@dataclass
class Decision:
    acceptee: bool
    raison: str


class Orchestrateur:
    def evaluer(self, mission: Mission) -> Decision:
        if not mission.est_valide():
            return Decision(
                acceptee=False,
                raison="Mission invalide"
            )

        return Decision(
            acceptee=True,
            raison="Mission valide, prête pour délégation"
        )

    def deleguer(
        self,
        mission: Mission,
        agent: AgentSimule
    ) -> ResultatMission:
        decision = self.evaluer(mission)

        if not decision.acceptee:
            raise ValueError(decision.raison)

        if mission.responsable != agent.nom:
            raise ValueError("Agent non autorisé pour cette mission")

        resultat = agent.executer(mission)

        if resultat.mission_id != mission.id:
            raise ValueError("Identifiant de mission incorrect")

        return resultat
