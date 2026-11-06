import pytest

from src.contrats import Mission
from src.agents import AgentSimule
from src.orchestrateur import Orchestrateur


def creer_mission(objectif="Créer un site vitrine"):
    return Mission(
        objectif=objectif,
        responsable="agent-web",
        criteres_reussite=["Livrable présent"]
    )


def test_delegation_reussie():
    mission = creer_mission()
    agent = AgentSimule("agent-web")

    resultat = Orchestrateur().deleguer(mission, agent)

    assert resultat.succes is True
    assert resultat.mission_id == mission.id
    assert resultat.agent == "agent-web"
    assert resultat.livrable


def test_mission_invalide_non_deleguee():
    mission = creer_mission("")
    agent = AgentSimule("agent-web")

    with pytest.raises(ValueError, match="Mission invalide"):
        Orchestrateur().deleguer(mission, agent)


def test_agent_non_autorise():
    mission = creer_mission()
    agent = AgentSimule("agent-inconnu")

    with pytest.raises(ValueError, match="Agent non autorisé"):
        Orchestrateur().deleguer(mission, agent)
