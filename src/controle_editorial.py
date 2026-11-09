"""Explicit French editorial rules, not a general semantic entailment engine."""
from dataclasses import dataclass
import re


NEGATION = re.compile(r"\b(?:ne|pas|jamais|aucun\w*|ni|non|sans)\b|\bn['’]")
TOURS_ADMIS = {
    "manquer_rhetorique": r"\bne manquer(?:a|ont) pas de vous (?:plaire|seduire|inspirer)(?=\s*[.!?;]|$)",
    "sans_precipitation": r"\bsans (?:precipitation|vous presser|hate)(?=\s*[.!?;,]|$)",
    "invitation_hesitez": r"\bn['’]hesitez pas a (?:decouvrir|savourer|partager)\b",
    "invitation_manquez": r"\bne manquez pas de (?:decouvrir|savourer|partager)\b",
}
PREUVES_REQUISES = {
    "preparation": r"\b(?:meticuleusement|soigneusement|minutieusement|rigoureusement)\s+(?:prepare\w*|selectionne\w*|elabore\w*)\b|\bprepare\w* avec soin\b|\bpreparation (?:attentive|soignee|minutieuse|meticuleuse)\b",
    "unicite": r"\b(?:uniques?|exclusi\w*|incomparables?|inegal\w*)\b",
    "fabrication": r"\b(?:fait\w* maison|fabrique\w* sur place|prepare\w* sur place)\b",
    "origine": r"\b(?:producteurs?|produits?|ingredients?)\s+(?:sont\s+)?loc(?:al|aux|ale|ales)\b|\b(?:origine|provenance|localement|equitable\w*)\b",
    "garantie": r"\b(?:garanti\w*|irresistibl\w*)\b|\btoujours parfait\w*\b",
    "qualite": r"\b(?:qualite (?:superieure|exceptionnelle|irreprochable)|premium|haut de gamme)\b",
    "savoir_faire": r"\b(?:experts?|baristas? formes?|maitres? artisans?)\b",
    "reputation": r"\b(?:reconnu\w*|renomme\w*|reference)\b",
}


@dataclass(frozen=True)
class AnalyseEditoriale:
    codes: tuple[str, ...]
    constats: tuple[str, ...]


def analyser_editorial(champs_normalises, faits_normalises):
    """Use local spans only for negations; no other check receives masked text."""
    codes, constats = [], []
    for texte in champs_normalises:
        spans = []
        for nom, patron in TOURS_ADMIS.items():
            for match in re.finditer(patron, texte):
                spans.append(match.span())
                constats.append("negation_idiomatique:" + nom)
        restantes = [m for m in NEGATION.finditer(texte)
                     if not any(debut <= m.start() and m.end() <= fin for debut, fin in spans)]
        contradictions = []
        for key, fait in faits_normalises.items():
            # Local singular/plural recognition only for classifying a denial;
            # this never changes the separate mandatory fact-presence checks.
            patron_fait = " ".join(re.escape(mot[:-1]) + "s?" if key.startswith("offre_")
                                    and len(mot) > 3 and mot.endswith("s") else re.escape(mot)
                                    for mot in fait.split())
            articles = r"(?:(?:de|des|du|un|une|aucun\w*)\s+|d['’])?"
            verbe_negatif = r"(?:\bne\s+(?:propos\w*|serv\w*|offr\w*|vend\w*|present\w*|sommes|sont|est)\s+|\bn['’](?:est|offr\w*)\s+)(?:pas|jamais|plus)\s+"
            avant = (verbe_negatif + articles + patron_fait
                     + r"(?!\w)|\b(?:sans|ni|aucun\w*)\s+" + articles + patron_fait + r"(?!\w)")
            apres = (r"(?<!\w)" + patron_fait
                     + r"\s+ne\s+sont\s+(?:pas|jamais|plus)\s+(?:propos\w*|serv\w*|offert\w*|present\w*)\b")
            if re.search(avant, texte) or re.search(apres, texte):
                contradictions.append(key)
        if faits_normalises.get("ambiance") == "chaleureuse" and re.search(
                r"\bambiance\s+(?:(?:est|reste|demeure)\s+)?(?:froide|glaciale|impersonnelle)\b", texte):
            contradictions.append("ambiance")
        if contradictions:
            codes.append("contradiction_factuelle")
            constats.extend("contradiction:" + key for key in contradictions)
        if restantes:
            # Keep the public legacy rejection code for every non-exempt case.
            codes.append("negation_non_autorisee")
            if not contradictions:
                codes.append("negation_a_revoir")
                constats.append("negation:ambigue")
        for nom, patron in PREUVES_REQUISES.items():
            if re.search(patron, texte):
                codes.append("affirmation_a_justifier:" + nom)
                constats.append("preuve_absente_du_brief:" + nom)
    return AnalyseEditoriale(tuple(dict.fromkeys(codes)), tuple(dict.fromkeys(constats)))
