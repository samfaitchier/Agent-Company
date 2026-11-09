# Connecteur Anthropic Messages — V1 locale

## Preuve visée et limites

Le jalon teste un client avec **un serveur simulé appartenant aux tests**, jamais
le véritable proxy. Le document V2 de `../../docs/` décrit des observations
historiques rapportées (authentification, SSE), des comportements lus dans un
ancien code (`stream=false`, outils), des hypothèses et des propositions de
passerelle. Il ne prouve pas leur état actuel. Aucun code du proxy n'a été lu.

Trois niveaux restent distincts : fonctionnement avec notre simulateur ; respect
du sous-ensemble documenté Anthropic Messages ; interopérabilité réelle avec le
proxy. Cette V1 vise les deux premiers, sans test du SDK officiel ni du proxy.

## Architecture et décisions

`ConnecteurLLM` est un Protocol asynchrone substituable, sans choix de fournisseur
final. `ClientAnthropicMessages` implémente ce Protocol avec la bibliothèque
standard, sans SDK ni dépendance nouvelle. `AgentLLM` produit le `ResultatMission`
historique. `OrchestrateurTexte` sélectionne un unique agent compatible par
responsable et contrat, puis réutilise `Orchestrateur.deleguer`. La façade
synchrone de l'agent fonctionne depuis cet orchestrateur ; dans une boucle déjà
active, appeler `executer_async`, sans boucle imbriquée. Le serveur de démonstration
est asynchrone ; la démo exécute l'orchestrateur synchrone dans un thread borné
par les délais de l'agent, sans thread réseau dans le connecteur.

Les six modules historiques et leurs cinq fichiers de tests restent inchangés.
L'évaluateur historique contrôle la structure. `EvaluateurTexte` ajoute un
prédicat de confiance : chaque critère `texte_exact:<valeur>` exige l'égalité
exacte, sensible à la casse, accents, espaces et ponctuation, sans trim. Un
critère libre ou inconnu est refusé. L'agent applique ce contrôle avant de
déclarer un succès ; le scénario vérifie ensuite le résultat séparément.
Il s'agit d'une assertion sémantique étroite, pas d'une évaluation générale de
qualité éditoriale ou de véracité d'une réponse naturelle.

Les contributions natives produit et architecture sont conservées sous
`.graphify-state/connector-proxy-v1/` à la racine de coordination. Ce sont des
propositions. L'intégrateur retient l'addition plutôt que le lookup proposé en
alternative ; il fixe le maximum à **deux retries**, donc trois tentatives, et
non deux tentatives comme dans le brouillon produit. Ce choix reste optionnel,
sous deadline, avec zéro retry par défaut. Il refuse une base terminée par /v1
plutôt que de la normaliser implicitement. Le modèle et max_tokens appartiennent
à la configuration injectée du client ; le Protocol ne choisit aucun fournisseur.
Le scénario n'exige ni lookup ni support d'une autre convention de base URL.

## Configuration explicite

Créer `ConfigurationMessages(base_url, modele, jeton, ...)` et l'injecter dans
le client puis l'agent. Aucune valeur n'est lue dans l'environnement, aucun
fichier de configuration sensible n'est recherché. Le jeton est masqué dans
repr et envoyé seulement par `x-api-key`, avec `anthropic-version: 2023-06-01`.
Le JSON est UTF8, `Content-Type: application/json; charset=utf-8`, modèle et
max_tokens explicites, `stream=false`. `system` est séparé des messages
`user`/`assistant` ; les blocs d'outil sont transportés dans le dialogue.

### Correction ciblée de l'en-tête d'authentification

La V1 initiale refusait tout caractère hors ASCII visible, puis encodait les
en-têtes en ASCII. Le correctif accepte les caractères **visibles Latin-1** et
encode l'en-tête en Latin-1 strict : un caractère devient un octet inchangé.
Les bornes restent 1–512 caractères/octet(s), sans `:` (suffixe de routage), sans
espace ni contrôle C0/C1/DEL, sans NBSP ni soft hyphen. Le JSON reste UTF8.
Les caractères hors Latin-1 (€, emoji, caractères combinants, etc.) sont refusés
avant connexion. Aucune conversion UTF8, normalisation, suppression ou substitution
automatique ne modifie l'identité du jeton. Le parseur des réponses n'est pas élargi.

Fondement : [RFC9110 §5.5](https://www.rfc-editor.org/rfc/rfc9110.html#section-5.5)
permet des octets obs-text opaques ; le mapping Latin-1 est celui de
[CPython HTTP](https://github.com/python/cpython/blob/3.13/Lib/http/client.py)
et des [Headers Starlette](https://github.com/Kludex/starlette/blob/main/starlette/datastructures.py).
Ce sont des références de transport, pas une inspection de la version du proxy.
Le simulateur et le parseur HTTP indépendant de la bibliothèque standard vérifient
les octets exacts de valeurs fictives. Cela ne garantit pas l'acceptation de tous
ces caractères par tous les intermédiaires ou services.

Si le jeton réel reste refusé, le propriétaire vérifie sa configuration dans sa
session privée, sans appel réseau ni affichage de sa valeur. Un échec de la
validation ASCII visible n'identifie pas le caractère fautif : il peut s'agir
d'un contrôle, espace ou caractère hors Latin-1, qui reste interdit. Ne pas tenter
`strip`, encodage UTF8/base64 ou remplacement silencieux. Le propriétaire peut
remplacer le jeton par une valeur aléatoire ASCII visible (par exemple produite
par `secrets.token_urlsafe(32)` dans sa session privée), selon sa procédure
d'administration habituelle. Il synchronise les clients concernés par ce jeton
partagé et révoque l'ancien selon sa politique. Aucune valeur à communiquer à Codex.
Reprendre ensuite le seul test réel autorisé dans sa session distincte, avec
retries0, délais bornés et comparaison exacte du livrable. Aucun essai réel n'est
exécuté par Codex pendant cette correction.

L'URL désigne une origine sans `/v1`, query, fragment ou credentials. Seul
`http://127.0.0.1:<port>` littéral est accepté, port1024–65535. Pas de DNS,
hostname, fournisseur distant, proxy système, suivi de redirection ou appel de
découverte health/models. Le port8082 est refusé par défaut. Le commutateur
`autoriser_proxy_reel=True` ne peut ouvrir que ce port loopback supplémentaire ;
il est réservé à une **future session explicitement autorisée**, jamais activé
par les tests ou la démonstration. Ce paramètre n'est pas une isolation système.

Valeurs par défaut : timeout total par appel2s (0,01–30s), max_tokens256
(1–4096), retries0 (0–2), attente retry0,05s (0–1s). Seuls429/503 permettent
un retry explicitement demandé ; trois tentatives de transport au maximum
pour un appel logique. La deadline couvre connexion, envoi, lecture et attente.
Pas de retry401/400/500, transport ambigu, JSON, texte vide ou annulation ;
pas de fallback de modèle. Retry-After ne peut pas augmenter les bornes.

Agent : délai total5s (0,01–30s), max_appels2 (1–2). Sans outil, une seule
réponse terminale est demandée. Avec outil, un calcul et deux appels logiques
au maximum. Au maximum six tentatives HTTP avec retries2 explicitement activés,
toujours sous le délai global de mission. Par défaut : un ou deux POST seulement.
Une Event asyncio pré-déclenchée ou en vol arrête l'opération ; annuler la tâche
parente propage CancelledError après fermeture et récupération des tâches réseau.
Une annulation ne prouve pas l'arrêt du fournisseur derrière un futur vrai proxy.

## Outil fermé

Seul `addition` est exécutable : exactement `a` et `b`, entiers Python stricts
(booléens refusés), de-1000 à1000, aucune clé supplémentaire. Un bloc structuré
complet `tool_use`, un ID unique, nom et arguments sont vérifiés avant calcul.
Plusieurs appels simultanés sont refusés. Le bloc assistant est conservé et
`tool_result` reprend exactement `tool_use_id`. La seconde requête ne déclare
plus d'outil ; toute nouvelle demande échoue sans nouveau calcul. Aucun eval,
commande, script, import piloté par modèle, fichier ou réseau dans l'outil.

## Sécurité et protocole pris en charge

Le jeton ne peut être inclus dans les chaînes du corps sortant ni dans une
réponse décodée, y compris avec échappement JSON. Les erreurs et logs exposent
des catégories fixes, statut HTTP et numéros de tentative, sans prompt, réponse,
en-tête, URL, jeton ni erreur serveur brute. Les fixtures emploient uniquement
des valeurs publiques fictives. Les logs n'attestent ni modèle réellement servi
ni usage fournisseur ; `modele_rapporte` reste une déclaration de la réponse.

Sous-ensemble HTTP volontaire : Content-Length décimal unique obligatoire,
en-têtes au plus16Kio via StreamReader, corps au plus1Mio, requête64Kio. Pas de
Transfer-Encoding/chunked, compression, SSE, TLS ou réponse intermédiaire. Les
réponses invalides/tronquées, JSON ambigu (clés doublées, NaN), blocs inconnus,
texte blanc/thinking seul et stop_reason autre que end_turn/tool_use échouent.
Un max_tokens est donc une réponse partielle refusée, même avec texte présent.
Ces limites doivent être vérifiées contre le futur proxy avant usage réel.

Le garde de tests interdit les créations de connexion asyncio hors ports des
simulateurs actifs et la résolution DNS. Il ne constitue pas une ACL OS et
n'isole pas tous les outils d'une session Codex. Les fils natifs partagent les
permissions. Aucun pare-feu ni sandbox système supplémentaire n'a été installé.

## Tests et démonstration hors ligne

Depuis agent-company, avec l'interpréteur explicite et les plugins désactivés :

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1' # uniquement processus de test
& .\.venv\Scripts\python.exe -I -B -X utf8 -m pytest -p no:cacheprovider -v
& .\.venv\Scripts\python.exe -I -B -X utf8 .\examples\demo_proxy_simule.py
```

L'intégrateur exécute réellement ces commandes avec un environnement enfant
minimal reconstruit (variables système Windows seulement), sans réutiliser des
variables d'authentification héritées. Ne pas employer pytest.exe/pip.exe.
La matrice T01–T17 du mandat est matérialisée dans test_connecteur_proxy.py ;
les 14 tests historiques restent exécutés dans la suite complète. Les cas
limites couvrent framing, slow drip, annulations, outils et concurrence.

## Connexion réelle future : procédure propriétaire, non exécutée

1. Ouvrir une session distincte, sans Codex ni agent ayant accès au jeton. Décider
   explicitement de l'autorisation réseau, du modèle, de l'éventuel coût et des
   limites côté fournisseur. Ne transmettre aucun secret dans la conversation.
2. Le propriétaire vérifie lui-même le proxy et sa version, disponibilité du
   modèle explicite, autorisations, heuristiques Claude et quotas. Les propositions
   multiclients de V2 ne sont pas supposées implémentées. Aucun changement du proxy
   n'est prescrit ici et aucune recherche de secret n'est requise.
3. Dans son propre client Python temporaire NON enregistré dans le projet,
   récupérer le jeton avec `getpass.getpass()` (pas variable héritée, argument CLI,
   fichier ou prompt modèle), construire la configuration avec l'origine locale,
   le modèle confirmé et `autoriser_proxy_reel=True`, timeout borné et retries0.
   Ne jamais imprimer la configuration complète ni le jeton.
4. Envoyer un seul message fictif en stream=false et inspecter localement statut,
   Content-Type/Length, structure et stop_reason, puis comparer la sortie à un
   critère explicite. Arrêter sur chunked, erreur, timeout, réponse vide/partielle
   ou absence de preuve de modèle servi ; ne pas contourner le parseur.
5. Confirmer séparément, dans les traces expurgées du propriétaire, modèle demandé
   et effectivement servi et absence d'optimisation locale. Un200 ne suffit pas.
   Ne poursuivre vers l'addition qu'après validation du texte ; deux appels max,
   IDs conservés et résultat exactement5. Ne publier que des observations expurgées.
6. Le propriétaire retire son client temporaire et son jeton selon sa politique.
   Aucun secret ni rapport brut ne doit être communiqué à Codex. Toute adaptation
   du framing ou des permissions demande une mission distincte avec tests.
