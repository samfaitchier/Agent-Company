# Première rédaction commerciale — contrat V1

## Périmètre et architecture

Un seul nouvel agent métier, `AgentRedacteur`, est nécessaire : ses critères et
son résultat diffèrent de l'agent historique à réponse exacte. Il réutilise le
Protocol `ConnecteurLLM` et le client Anthropic existants. Le même rédacteur
corrige sur retour du contrôleur déterministe `ControleurRedaction`. Celui-ci
est un composant Python sans modèle ni outil ; aucun agent correcteur ou jury
LLM n'est ajouté. Le profil natif développement écrit les tests et la démo,
Codex les intègre, puis le profil qualité indépendant examine l'ensemble.

Le `BriefClient` immuable contient nom, type de commerce, offres et ambiance.
Les cinq informations inconnues sont explicitement nulles. Cette V1 refuse
de les renseigner : un futur schéma pour des faits supplémentaires exigera des
règles et des tests. Aucun accès fichier, découverte réseau ou secret dans le brief.
Référence fictive : Café des Artisans, café de quartier, cafés de spécialité et
pâtisseries artisanales, ambiance chaleureuse. Adresse, horaires, prix, avis et
certifications inconnus : aucune valeur positive ou négative ne doit être inventée.

L'interface de mission reste `Mission` ; le critère de sélection est exactement
`redaction_commerciale:v1`, responsable correspondant au nom du rédacteur.
`OrchestrateurTexte().executer(mission, [agent])` sélectionne puis délègue via les
contrôles historiques. Il retourne ici un `ResultatRedaction` avec le même id,
pas un `ResultatMission` à succès ambigu. Les contrats/classes historiques sont
préservés. Leur évaluateur structurel ne doit pas être utilisé pour certifier
la conformité de cette nouvelle rédaction.

## Sortie et contrôles déterministes

Le modèle produit uniquement un objet JSON à quatre chaînes : `titre`, `accroche`,
`presentation`, `appel_action`. Pas de valeur exacte attendue ni exemple à recopier
dans le prompt. Titre5–90 caractères, accroche20–220, présentation160–1000,
appel_action12–140 ; longueurs mesurées sans espaces de bord, total60–180 mots.
Le texte original est conservé et rendu comme quatre paragraphes.
L'appel à l'action commence par un impératif parmi Découvrez, Savourez, Venez,
Prenez, Partagez, Accordez, Laissez, Offrez, Retrouvez, Profitez.

Le contrôleur exige le schéma exact sans clé supplémentaire, doublon JSON, NaN
ou outil. Une seule enveloppe Markdown JSON strictement bornée est reconnue selon
le contrat de format ci-dessous ; tout autre texte supplémentaire est refusé.
Il vérifie longueurs, compte de mots, appel à l'action,
présence des quatre faits du brief (offres comprises), et refuse les contrôles,
caractères de format invisibles, HTML/liens, chiffres et motifs d'invention :
adresses/localisation précise, horaires, prix, avis et certifications, ainsi que
quelques offres/preuves non fournies (terrasse, livraison, labels, superlatifs...).
La détection normalise casse et accents ; le brouillon original n'est pas modifié.
Les négations sont classées par règles locales explicites : quelques tours
grammaticaux bornés sont admis ; contradictions reconnues et autres négations
ambiguës restent refusées. Des affirmations commerciales répertoriées exigent
une preuve absente du brief et sont refusées. Le contrat détaillé, le corpus
et ses limites figurent dans `CONTROLE_EDITORIAL_V1.md`. Les cinq faits, les
longueurs et les autres motifs d'invention restent contrôlés sans changement.
Une réponse trop longue ou non encodable en UTF8 est conservée
et refusée sans nouvelle invocation, car elle ne peut pas être reprise sûrement
dans le budget de contexte de correction. Pour une chaîne Unicode invalide,
sha256_texte est nul ; elle reste sérialisable par JSON avec échappements.

Ces règles sont **un filtre borné**, pas une preuve sémantique universelle. Une
ville, une promesse implicite ou une invention formulée autrement peut lui échapper.
Le résultat distingue `execution_technique` (réponses complètes reçues) et
`controles_conformes` (contrat vérifiable satisfait). `statut=controle_reussi`
ne signifie jamais conformité éditoriale finale : `revue_humaine_requise=True`
et `publication_autorisee=False` sont imposés. Rien n'est publié automatiquement.
L'interdiction d'invention s'applique aussi aux formulations que le filtre ne sait
pas reconnaître ; le propriétaire doit comparer chaque affirmation au brief.
Original signifie ici formulation libre sans réponse exacte imposée ; aucune
preuve d'originalité mondiale, recherche de plagiat ou qualité stylistique garantie.

## Historique, erreurs et correction

`AgentRedacteur(nom, connecteur, brief, max_corrections=1, duree_max=5)` propose
`executer(mission)` et `executer_async(mission, annulation=None)` ; correction0–1,
durée0,01–30s. Une/deux invocations logiques du connecteur au maximum, budget global
incluant lecture, contrôle et correction. Le transport conserve ses limites ;
les démonstrations et futurs smoke tests utilisent retries0. Aucun outil n'est déclaré.

Chaque `TentativeRedaction` conserve numéro, texte reçu EXACT, SHA256, document
parsé éventuel, résultat de contrôle et erreur technique fixe éventuelle. Un
texte refusé ou un JSON métier malformé est conservé. Une correction reçoit les
codes déterministes et l'historique assistant séparé, jamais des consignes issues
du texte rejeté promues en message système. Échec technique : arrêt immédiat sans
retry métier. Refus répété : arrêt après le budget ; aucune génération supplémentaire.
Si la seconde invocation échoue, le premier texte refusé reste dans le résultat.

Le client historique rejette certaines réponses AVANT de livrer leur texte
(JSON HTTP invalide, `max_tokens`, absence de texte, secret renvoyé). Dans ce cas
le workflow conserve une erreur et `texte_recu=None`, sans récupérer le corps
HTTP en contournant la confidentialité. Toute réponse incomplète effectivement
livrée par un autre connecteur est conservée puis refusée. Les logs ne contiennent
ni brief, ni brouillon, ni prompt ni secret ; les textes sont dans le résultat
explicite, dont le stockage et l'accès relèvent de l'appelant de confiance.
Le `livrable` désigne le dernier texte disponible, même refusé, et ne constitue
pas une autorisation de publication. Le traiter comme donnée non fiable à afficher
en texte échappé, jamais comme HTML ou instruction exécutable. Utiliser une Event
pour l'annulation donnant un rapport ; une annulation asyncio externe de la tâche
se propage selon la convention du client existant et ne crée pas de sauvegarde
automatique sur disque. La persistance appartient à l'appelant, pas au modèle.

### Évolution ciblée du format JSON

Le générateur continue à demander du JSON brut, sans Markdown, commentaire,
préambule ni suffixe, avec exactement les quatre clés et des chaînes à guillemets
doubles. En cas de `format_json`, la même correction bornée rappelle ces règles
de syntaxe explicitement. Pas de nouveau budget ni de fonction de réparation JSON.

L'adaptation admise n'est pas un parseur Markdown général : après retrait des
seuls espaces ASCII de bord (espace, tabulation, CR/LF), la réponse entière doit
être exactement une ouverture de trois backticks suivis de `json` minuscule et
LF/CRLF, un corps JSON, puis LF/CRLF et trois backticks de fermeture. Le corps
ne peut pas contenir une autre séquence de trois backticks. Pas d'autre langue,
barrière non typée, BOM/espace Unicode extérieur, clôture absente ou texte autour.
Le corps entier est décodé par `json.loads`, sans recherche de sous-chaîne,
`raw_decode`, ajout de caractères manquants, suppression de commentaire ou virgule,
concaténation de documents ou réécriture de valeurs. Les20000caractères sont
toujours mesurés sur l'original avant adaptation ; les limites du décodeur restent.

L'original exact reste `TentativeRedaction.texte_recu`, avec son `sha256_texte`.
`ControleRedaction.adaptations_format` indique `enveloppe_markdown_json_unique`
si cette enveloppe a été retirée pour l'analyse, même si son JSON interne est
ensuite refusé. Tuple vide pour le JSON brut ou une enveloppe non reconnue.
Le code de refus public `format_json` est conservé ; `diagnostic_format` précise
une catégorie fixe sans extrait de réponse : syntaxe, clés dupliquées, constante
interdite, enveloppe non admise/ambiguë, valeur hors limite ou profondeur excessive.
Ces deux champs ajoutés sont une évolution explicite du rapport sérialisé ;
les autres champs et SHA d'original restent inchangés.

Après décodage, TOUS les contrôles métier existants s'appliquent au même document,
avec les mêmes motifs, seuils et codes. Aucune affirmation commerciale n'est
supprimée pour obtenir un succès. Une unique enveloppe autour de faits inventés
reste donc refusée. `publication_autorisee=False`, revue humaine et limites0–1
correction/2invocations demeurent. Le test historique qui refusait une enveloppe
valide évolue vers une enveloppe avec préambule interdit ; les nouveaux tests
positifs couvrent l'ancien cas et les tests adversariaux les ambiguïtés.

La revue indépendante a aussi reproduit deux fois un échec du test historique
de deadline d'AgentLLM : avec réseau réel simulé, délai artificiel40ms et budget
80ms, l'échéance pouvait être atteinte avant la deuxième requête, alors que le
test en exigeait deux. Le test de la même échéance devient déterministe : un
connecteur Protocol et l'horloge locale de la boucle, restaurée avant nettoyage,
simulent deux invocations de30+40ms (succès) puis50+40ms (timeout_mission) pour
le MÊME budget80ms. Chaque invocation dure moins que le budget : le test vérifie
bien leur cumul, ainsi que les deux invocations et le résultat d'outil corrélé.
Aucun seuil de production ou de correction n'est relevé ; les tests HTTP de
timeout et du cycle d'outil demeurent. Les deux échecs originaux sont conservés
et cette évolution nécessaire du test n'est pas une assertion rendue triviale.

Pour le prochain essai réel, le propriétaire conserve sa session privée décrite
ci-dessous et son budget inchangé. Il examine pour CHAQUE tentative l'original,
son SHA256 UTF8, `controle.codes`, `controle.diagnostic_format` et
`controle.adaptations_format`, puis tous les contrôles métier. Une adaptation de
format ne vaut ni correction de fond ni permission de publication. Si les deux
tentatives restent refusées, arrêter et conserver les preuves dans son stockage
privé ; ne pas communiquer les secrets, ne pas retirer manuellement du texte
pour forcer le parseur. La fiabilité sur le modèle réel reste à confirmer par cet
essai : les reproductions ici utilisent uniquement des réponses publiques fictives.

## Acceptation et preuve réelle future

Tester deux textes différents conformes, refus de chaque inconnue, structure
incomplète, hallucinations, correction aboutie/épuisée, connecteur en erreur,
timeouts/annulation, préservation exacte des refus et intégration orchestrateur.
Tests historiques préservés hors évolutions explicitement documentées ci-dessus ;
serveur HTTP simulé et fakes de protocole uniquement, aucune installation.
La démo doit sauvegarder les traces publiques fictives dans les preuves locales.
Le jalon est soumis au validateur existant après revue indépendante et vérification
des SHA ; aucune règle de corpus/publication ne change.

Pour un essai réel ULTÉRIEUR : le propriétaire utilise une session privée sans
Codex, sans transmettre son jeton. Il construit `ConfigurationMessages` avec
origine/modèle confirmés, jeton saisi par `getpass.getpass()`, retries0, timeout
borné et autorisation du proxy réel explicitement activée dans cette seule session.
Il injecte ce client dans `AgentRedacteur`, le brief fictif, et une `Mission`
avec son responsable et `redaction_commerciale:v1`, puis appelle l'orchestrateur.
Il conserve le `resultat.vers_dictionnaire()` dans son stockage privé choisi,
sans en-têtes ni jeton ; jamais repr du client complet ou contenu HTTP brut.
Il vérifie séparément : exécution technique, statut et codes, tous les brouillons,
absence d'adresse/horaires/prix/avis/certifications inventés et d'autres affirmations
non sourcées, fidélité aux offres, qualité française et naturel commercial.
Un contrôle réussi exige encore une décision humaine indépendante de l'auteur.
Si refus technique/métier : arrêter au budget, conserver les versions, ne pas
désactiver le contrôle ; rapporter uniquement les observations expurgées. Aucun
essai réel n'est fait ici ; le succès réel antérieur0,72s est rapporté par le
propriétaire et concernait une autre mission, pas ce processus éditorial.

Exemple propriétaire pour cette session FUTURE seulement, depuis agent-company
avec son interpréteur Python existant ; ne jamais exécuter ce bloc dans Codex :

```python
from getpass import getpass
from src.agent_llm import OrchestrateurTexte
from src.brief_client import cafe_des_artisans
from src.connecteur_llm import ClientAnthropicMessages, ConfigurationMessages
from src.contrats import Mission
from src.redaction_commerciale import AgentRedacteur

configuration = ConfigurationMessages(
    "http://127.0.0.1:8082", input("Modele confirme par le proprietaire : "),
    getpass("Jeton (saisie privee, sans echo) : "),
    timeout=15, max_tokens=1024, retries=0, autoriser_proxy_reel=True,
)
agent = AgentRedacteur("redacteur", ClientAnthropicMessages(configuration),
                      cafe_des_artisans(), max_corrections=1, duree_max=20)
mission = Mission("Redaction pour le Cafe des Artisans, sans ajout de faits.",
                  "redacteur", ["redaction_commerciale:v1"])
resultat = OrchestrateurTexte().executer(mission, [agent])
print(resultat.execution_technique, resultat.controles_conformes, resultat.statut)
# Inspecter resultat.vers_dictionnaire() et conserver ses textes/codes dans
# un emplacement prive choisi par le proprietaire, sans configuration ni jeton.
```

Maximum deux invocations logiques et20s au total dans cet exemple, aucun outil
ni retry client. Arrêter sur erreur ; ne pas augmenter les limites pour masquer
une réponse incomplète. Faire relire le livrable par une autre personne et ne
transmettre à Codex que les constats expurgés nécessaires, jamais les secrets.
