from src.contrats import Mission
from src.agents import ResultatMission
from src.evaluateur import Evaluateur


def creer_mission():
    return Mission(
        objectif="Créer un site vitrine",
        responsable="agent-web",
        criteres_reussite=["Page d'accueil présente"]
    )


def test_evaluation_valide():
    mission = creer_mission()

    resultat = ResultatMission(
        mission_id=mission.id,
        agent="agent-web",
        succes=True,
        livrable="Simulation de site vitrine"
    )

    evaluation = Evaluateur().verifier(mission, resultat)

    assert evaluation.valide is True


def test_livrable_vide_refuse():
    mission = creer_mission()

    resultat = ResultatMission(
        mission_id=mission.id,
        agent="agent-web",
        succes=True,
        livrable=""
    )

    evaluation = Evaluateur().verifier(mission, resultat)

    assert evaluation.valide is False
    assert evaluation.raison == "Livrable vide"


def test_mauvais_identifiant_refuse():
    mission = creer_mission()

    resultat = ResultatMission(
        mission_id="identifiant-incorrect",
        agent="agent-web",
        succes=True,
        livrable="Simulation de site vitrine"
    )

    evaluation = Evaluateur().verifier(mission, resultat)

    assert evaluation.valide is False


def test_mauvais_agent_refuse():
    mission = creer_mission()

    resultat = ResultatMission(
        mission_id=mission.id,
        agent="agent-inconnu",
        succes=True,
        livrable="Simulation de site vitrine"
    )

    evaluation = Evaluateur().verifier(mission, resultat)

    assert evaluation.valide is False
