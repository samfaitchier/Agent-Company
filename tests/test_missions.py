from src.missions import valider_mission


def test_mission_valide():
    assert valider_mission("Créer un site vitrine") is True


def test_mission_vide():
    assert valider_mission("") is False


def test_mission_espaces():
    assert valider_mission("   ") is False
