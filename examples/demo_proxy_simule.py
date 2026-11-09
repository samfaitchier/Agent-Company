"""Offline demonstration; creates and closes its own ephemeral fake proxy."""
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agent_llm import AgentLLM, EvaluateurTexte, OrchestrateurTexte
from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages
from src.contrats import Mission
from tests.proxy_simule import JETON_TEST, TEXTE_TEST, appel, faux_proxy, message


async def demonstration():
    preuves = []
    for outils, attendu, fixtures in [
        (False, TEXTE_TEST, [{"json": message()}]),
        (True, "5", [{"json": appel()}, {"json": message("5")}]),
    ]:
        async with faux_proxy(*fixtures) as proxy:
            client = ClientAnthropicMessages(ConfigurationMessages(proxy.url, "modele-simule", JETON_TEST))
            agent = AgentLLM("redacteur", client, outils=outils)
            mission = Mission("Présente Café Démo." if not outils else "Additionne 2 et 3.",
                              "redacteur", ["texte_exact:" + attendu])
            resultat = await asyncio.to_thread(OrchestrateurTexte().executer, mission, [agent])
            evaluation = EvaluateurTexte().verifier(mission, resultat)
            assert resultat.succes and evaluation.valide and resultat.livrable == attendu
            assert len(proxy.requetes) == (2 if outils else 1)
            preuves.append(dict(simulation=True, mission_id=mission.id, outils=outils,
                                succes=resultat.succes, evaluation=evaluation.raison,
                                livrable=resultat.livrable, appels_http=len(proxy.requetes)))
    return preuves


if __name__ == "__main__":
    print(json.dumps(asyncio.run(demonstration()), ensure_ascii=False, indent=2))
