"""Local HTTP demonstration: corrected copy and a separate final refusal.

Only stdout is produced. The caller decides how to retain these fictitious texts.
Successful checks still require human editorial review before publication.
"""
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agent_llm import OrchestrateurTexte
from src.brief_client import cafe_des_artisans
from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages
from src.contrats import Mission
from src.redaction_commerciale import AgentRedacteur
from tests.proxy_simule import JETON_TEST, faux_proxy, message


DOCUMENT = {
    "titre": "Café des Artisans, le plaisir d'une pause",
    "accroche": "Un café de quartier où cafés de spécialité et pâtisseries artisanales invitent à la gourmandise.",
    "presentation": "Dans une ambiance chaleureuse, le Café des Artisans vous invite à savourer une pause à votre rythme. Cafés de spécialité et pâtisseries artisanales se rencontrent pour accompagner une envie de douceur, une conversation ou un moment pour soi. Ce café de quartier propose une parenthèse gourmande que chacun peut imaginer selon ses envies. Prenez le temps de découvrir cette association et laissez une place aux plaisirs simples dans votre journée.",
    "appel_action": "Découvrez le Café des Artisans et donnez une touche gourmande à votre prochaine pause.",
}


async def demonstration():
    conforme = json.dumps(DOCUMENT, ensure_ascii=False)
    refuse = json.dumps(DOCUMENT | {
        "presentation": DOCUMENT["presentation"] + " Notre terrasse vous attend."}, ensure_ascii=False)
    preuves = []
    for nom, deuxieme in [("correction_aboutie", conforme), ("refus_final", refuse)]:
        async with faux_proxy({"json": message(refuse)}, {"json": message(deuxieme)}) as proxy:
            connecteur = ClientAnthropicMessages(ConfigurationMessages(
                proxy.url, "modele-simule", JETON_TEST, retries=0))
            agent = AgentRedacteur("redacteur", connecteur, cafe_des_artisans(), max_corrections=1)
            mission = Mission("Présenter le Café des Artisans à partir du seul brief fictif.",
                              "redacteur", ["redaction_commerciale:v1"])
            resultat = await asyncio.to_thread(OrchestrateurTexte().executer, mission, [agent])
            assert len(proxy.requetes) == len(resultat.tentatives) == 2
            assert resultat.statut == ("controle_reussi" if nom == "correction_aboutie" else "refuse")
            assert resultat.revue_humaine_requise and not resultat.publication_autorisee
            preuves.append({"simulation": True, "scenario": nom,
                            "appels_http": len(proxy.requetes),
                            "resultat": resultat.vers_dictionnaire()})
    return preuves


if __name__ == "__main__":
    print(json.dumps(asyncio.run(demonstration()), ensure_ascii=False, indent=2))
