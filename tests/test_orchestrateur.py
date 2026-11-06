from src.contrats import Mission
from src.orchestrateur import Orchestrateur


def test_orchestrateur_accepte_mission():
    mission = Mission(
        objectif="Créer un site vitrine",
        responsable="agent-web",
        criteres_reussite=["Page d'accueil présente"],
    )

    decision = Orchestrateur().evaluer(mission)

    assert decision.acceptee is True


def test_orchestrateur_refuse_mission():
    mission = Mission(
        objectif="",
        responsable="agent-web",
        criteres_reussite=["Page d'accueil présente"],
    )

    decision = Orchestrateur().evaluer(mission)

    assert decision.acceptee is False
