"""Additive LLM agent; historical agents, contracts and evaluator stay intact."""
import asyncio

from src.agents import ResultatMission
from src.contrats import Mission
from src.connecteur_llm import ConnecteurLLM, ErreurConnecteur, RequeteLLM
from src.evaluateur import Evaluateur, Evaluation
from src.orchestrateur import Orchestrateur


PREFIXE = "texte_exact:"
OUTIL_ADDITION = {
    "name": "addition", "description": "Addition de deux petits entiers, sans effet de bord.",
    "input_schema": {"type": "object", "properties": {
        "a": {"type": "integer", "minimum": -1000, "maximum": 1000},
        "b": {"type": "integer", "minimum": -1000, "maximum": 1000}},
        "required": ["a", "b"], "additionalProperties": False}}


def criteres_exacts(mission):
    return (isinstance(mission, Mission) and isinstance(mission.objectif, str)
            and isinstance(mission.responsable, str) and isinstance(mission.criteres_reussite, list)
            and bool(mission.criteres_reussite) and all(isinstance(c, str) for c in mission.criteres_reussite)
            and mission.est_valide() and all(c.startswith(PREFIXE)
            and bool(c[len(PREFIXE):].strip()) and len(c) <= 512 for c in mission.criteres_reussite))


class EvaluateurTexte(Evaluateur):
    def verifier(self, mission, resultat):
        structure = super().verifier(mission, resultat)
        if not structure.valide:
            return structure
        if not criteres_exacts(mission):
            return Evaluation(False, "Critere textuel non supporte")
        if not all(resultat.livrable == c[len(PREFIXE):] for c in mission.criteres_reussite):
            return Evaluation(False, "Texte exact attendu absent")
        return Evaluation(True, "Texte exact et identite de mission verifies")


class AgentLLM:
    def __init__(self, nom: str, connecteur: ConnecteurLLM, *, outils=False,
                 max_appels=2, duree_max=5.0):
        if type(max_appels) is not int or not 1 <= max_appels <= 2:
            raise ValueError("Budget d'appels invalide")
        if type(duree_max) not in (int, float) or not 0.01 <= duree_max <= 30:
            raise ValueError("Duree de mission invalide")
        if type(outils) is not bool:
            raise ValueError("Mode outils invalide")
        self.nom, self.connecteur, self.outils = nom, connecteur, outils
        self.max_appels, self.duree_max = max_appels, duree_max

    def supporte(self, mission):
        return mission.responsable == self.nom and criteres_exacts(mission)

    def executer(self, mission: Mission) -> ResultatMission:
        # Existing orchestration is synchronous. Async callers use executer_async.
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.executer_async(mission))
        raise RuntimeError("Utiliser executer_async depuis une boucle asyncio")

    async def executer_async(self, mission, annulation=None):
        try:
            if not self.supporte(mission):
                raise ErreurConnecteur("mission_non_supportee")
            deadline = asyncio.get_running_loop().time() + self.duree_max
            async with asyncio.timeout(self.duree_max):
                text = await self._dialoguer(mission, annulation)
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError
            resultat = ResultatMission(mission.id, self.nom, True, text)
            if not EvaluateurTexte().verifier(mission, resultat).valide:
                raise ErreurConnecteur("critere_non_satisfait")
            return resultat
        except TimeoutError:
            return ResultatMission(mission.id, self.nom, False, "Echec connecteur : timeout_mission")
        except ErreurConnecteur as exc:
            return ResultatMission(mission.id, self.nom, False, "Echec connecteur : " + exc.code)

    async def _dialoguer(self, mission, annulation):
        messages = [{"role": "user", "content": mission.objectif}]
        ids = set()
        for step in range(self.max_appels):
            if annulation is not None and annulation.is_set():
                raise ErreurConnecteur("annule")
            reply = await self.connecteur.completer(RequeteLLM(
                messages, "Traite uniquement cette tache textuelle fictive.",
                [OUTIL_ADDITION] if self.outils and step == 0 else []), annulation)
            if annulation is not None and annulation.is_set():
                raise ErreurConnecteur("annule")
            if not reply.appels:
                return reply.texte
            if not self.outils or len(reply.appels) != 1:
                raise ErreurConnecteur("outil_interdit")
            call = reply.appels[0]
            if call.id in ids:
                raise ErreurConnecteur("appel_outil_duplique")
            if step + 1 == self.max_appels:
                raise ErreurConnecteur("limite_etapes")
            if (call.nom != "addition" or set(call.arguments) != {"a", "b"}
                    or any(type(v) is not int or not -1000 <= v <= 1000 for v in call.arguments.values())):
                raise ErreurConnecteur("outil_arguments_invalides")
            ids.add(call.id)
            value = call.arguments["a"] + call.arguments["b"]
            messages = messages + [{"role": "assistant", "content": reply.contenu},
                                   {"role": "user", "content": [{"type": "tool_result",
                                    "tool_use_id": call.id, "content": str(value)}]}]
        raise ErreurConnecteur("limite_etapes")


class OrchestrateurTexte(Orchestrateur):
    def executer(self, mission, agents):
        compatibles = [a for a in agents if a.supporte(mission)]
        if len(compatibles) != 1:
            raise ValueError("Selection d'agent compatible absente ou ambigue")
        return self.deleguer(mission, compatibles[0])
