def valider_mission(objectif: str) -> bool:
    """Vérifie qu'une mission possède un objectif non vide."""
    return isinstance(objectif, str) and bool(objectif.strip())
