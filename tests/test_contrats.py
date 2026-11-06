from src.contrats import Mission


def test_contrat_valide():
    mission = Mission(
        objectif="Créer un site vitrine",
        responsable="orchestrateur-general",
        criteres_reussite=["Le site possède une page d'accueil"],
    )
    assert mission.est_valide()
    assert mission.id


def test_contrat_sans_objectif():
    mission = Mission(
        objectif="",
        responsable="orchestrateur-general",
        criteres_reussite=["Livrable vérifié"],
    )
    assert not mission.est_valide()
