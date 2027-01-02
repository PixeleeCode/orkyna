# F16 · Déléguer des lectures et réunir les preuves

Le coordinateur reçoit un plan choisi explicitement. Les [profils](portable.md)
décrivent les missions. L’hôte fournit les droits, les identités et les
observations. Il est seul responsable du confinement effectif des exécutants
et de la fidélité des événements. Le paquet n’ouvre aucun client.

## Essayer le parcours

Dans le dossier [examples/workflow](../../examples/workflow) des sources ou
du sdist, utiliser une installation d’Orkyna et Python 3.11 ou 3.12.

```sh
orkyna workflow plan --profiles profiles.toml --workflow workflow.toml --json
orkyna workflow simulate --profiles profiles.toml --workflow workflow.toml --fixture simulation.json
python3 -B local.py
```

[Le plan](../../examples/workflow/workflow.toml) demande deux rôles
collaboratifs. Le lecteur de la source déduit la condition stricte sans
exécuter le texte. Le second lecteur déduit la limite inclusive du contrat.

| Entrée | Frais déduits | Frais attendus | Test proposé |
| ---: | ---: | ---: | --- |
| 49 | 5 | 5 | Vérifier les frais sous le seuil |
| 50 | 5 | 0 | Vérifier la gratuité dès le seuil |
| 51 | 0 | 0 | Vérifier la gratuité au-dessus du seuil |

L’écart à 50 est un constat du parcours terminé. Aucun test applicatif n’est
lancé et aucun correctif n’est appliqué. Dans [local.py](../../examples/workflow/local.py),
deux fonctions injectées lisent chacune une seule copie en mémoire. La
barrière attend que les deux lecteurs aient calculé leurs réponses avant de
libérer le premier retour. Le coût
3 + 2 est fictif. Le bilan reste une simulation, y compris si l’ordre change.
Les fonctions Python de confiance partagent le processus. Pour des exécutants
non fiables, le transport doit imposer une isolation externe.

## Déclarer un autre duo

Copier les [profils](../../examples/workflow/profiles.toml) et le plan.
Donner à chaque rôle sa mission, ses outils de lecture et son contrat de
sortie. Donner à chaque tâche un identifiant, un rôle et des alias de cibles.
Pour comparer deux séries, conserver les clés `actual` et `expected` et
remplacer leurs valeurs par les identifiants des deux tâches obligatoires.
Pour collecter par exemple deux inventaires, utiliser ce contrat sur chaque
tâche et remplacer la table de synthèse par celle indiquée ici.

```toml
criterion = "facts"
fields = ["count", "available"]

[summary]
kind = "collect"
```

Les clés d’un résultat `facts` sont exactement les 1 à 16 noms annoncés.
Les valeurs sont des booléens, des entiers ou des tableaux d’entiers.
`series` exige exactement `inputs`, `values` et `executed`. Les deux tableaux
d’entiers non vides ont la même longueur, les entrées sont strictement
croissantes, `executed` vaut le booléen `false`. Les clés des deux séries
doivent coïncider dans l’ordre. `compare_series` produit localement les
lignes, les différences et `tests_executed=false`. Aucune troisième mission.

### Contrat du plan

- `schema_version = "orkyna.workflow/1"`, `id`, `mode` identique aux rôles
  sélectionnés (`collaborative` ou `autonomous`), `tasks` et `summary` sont
  obligatoires. De 1 à 64 tâches, dont au moins une obligatoire.
  `max_parallel` vaut 1 ou 2, par défaut 1. `max_launches` vaut de 1 à 128,
  par défaut le nombre de tâches canoniques. `budget` est facultatif.
  `distinct_actors` vaut faux par défaut.
- Chaque tâche déclare `id`, `role`, `operation` (`workspace.read` ou
  `workspace.search`), `targets` non vide et `criterion`. Les options
  `depends`, `required` (vrai par défaut), `independent`, `distinct_from`,
  `problem` et `cycle` suivent [F06](workflow.md). Une proposition de tests
  ne constitue pas un cycle de validation. Les plafonds restent de deux
  passages par problème pour chacune des catégories `review` et `validation`.
- `Plan` trie les couches puis les noms, détecte les cycles avant et après
  fusion et conserve les alias des travaux identiques. Utiliser des noms
  `deliverable` différents pour deux livrables distincts et des alias de
  ressources distincts pour deux versions à comparer. Le livrable est visible
  dans la mission. `distinct_from` crée une contrainte d’ordre et d’identité.
  Seul `depends` autorise le partage des faits validés du prédécesseur.
  Le plan expose ces deux informations dans `depends` et `shared_results`.
  `distinct_actors` sépare les identités techniques sans
  ajouter d’arête. `independent` exige un auteur connu et un autre exécutant.
- Le lecteur borné F12 refuse liens, chemins ambigus, fichiers spéciaux et
  fichiers de plus de 256 Kio. Les identifiants publics ASCII commencent par
  une lettre ou un chiffre, puis lettres, chiffres, tirets ou soulignés,
  sur 64 caractères au plus. Les collisions de casse sont refusées, y compris
  entre problèmes, entre livrables et entre les champs d’un résultat. Les listes
  ordinaires et les cibles distinctes sont limitées à 128, la profondeur à 12,
  les nombres à la précision entière de 53 bits. Aucun champ d’autorisation,
  import, URL de fournisseur ou commande n’est interprété par le plan.
- Profils v2 ou v3 avec la seule permission `read`. En v3, fournir
  `--skills-root DIR` si des compétences sont référencées. La découverte
  [F13](skills.md) ne charge que les fiches des rôles retenus. Le catalogue
  de chaque rôle reste accessible via `workflow.catalogues[role]`. L’hôte
  doit autoriser séparément l’activation avec `skills.load` et la lecture
  d’une annexe avec `skills.resource`. Le plan n’active rien.
- `orkyna.workflow.plan/1` expose les couches statiques, alias, restrictions
  et besoins. `launches=0` et `runtime_verified=false`. Les couches ne
  préjugent ni des droits, ni d’une exécution simultanée.

## Intégrer le pilote Python

Le [pilote local](../../examples/workflow/local.py) montre le branchement complet.
Le cycle d’un hôte événementiel tient dans ces opérations.

```python
from orkyna.workflow import GroupState, Orchestrator, decide_group, load_workflow

workflow = load_workflow(plan_path, profiles_path, skills_root)
state = GroupState(workflow, scope, targets)
driver = Orchestrator(state, port, observe, clock)
choices = decide_group(state, observe(), clock())  # sans débit ni envoi
driver.advance()                                  # jusqu’à la prochaine attente
# Sur notification de l’observateur de confiance
driver.receive(receipt)
driver.advance()
report = driver.report()
```

`targets` associe exactement chaque alias à une clé locale relative distincte.
L’observateur renvoie une `Session` avec `Context`, `Capabilities`, les `Fact`
des clés locales, la limite `parallel` observée (1 par défaut), éventuellement
`max_launches`, `origin` et `verified`. L’horloge renvoie une date avec fuseau.
Le filtre facultatif `granted_tasks` peut limiter les mandats à un ensemble
de tâches canoniques, y compris si plusieurs tâches lisent la même clé.
Changer la version de chaque fait dès que son contenu pertinent change,
même à révision Git constante. Les identités `Offer.actor` doivent être
stables et dédupliquées par l’hôte. Des noms de rôles différents ne prouvent
aucune indépendance.

À chaque envoi, le pilote vérifie portée, session, mode, règles, capacités,
mandat exact actif, bases, prérequis, indépendance et compteurs. Sans
délégation aucun envoi. Mentor conserve son usage local F06. Le pilote
privilégie les tâches requises dans l’ordre F06. En cas de choix, il essaie
de laisser libre l’unique lecteur d’une autre tâche requise et privilégie
la borne la plus basse sous budget. La sélection est locale, sans garantie
d’optimalité sur le graphe entier. Il
réserve l’offre et inscrit la tentative avant `port.submit(route, mission)`.
La route privée relie exécution, tentative, fil, portée, rôle, acteur,
opération, cibles, versions et preuves parentes. Le transport donne au rôle
seulement sa mission, ses alias, l’opération autorisée, ses prérequis utiles
et son contrat. Les rôles indépendants n’échangent aucun résultat.

Un retour immédiat est possible. Sinon `submit` rend `None` et l’hôte appelle
`receive(Receipt(route, answer, evidence))` plus tard dans un ordre quelconque.
`Evidence` vient du lecteur de confiance. Chaque appel doit établir sur la
même occurrence l’outil, le rôle logique, la cible et l’issue `succeeded`.
`project_calls(None, ...)` projette les événements filtrés sans charger de
suite. L’analyse des occurrences est commune avec [F15](evaluation.md).
Une lecture du parent, une simple mise à disposition de l’outil ou un
résultat exact ne prouve pas l’appel. Une trace partielle conserve les
lectures positives. Pour conclure il faut une couverture complète et un
compteur d’écritures observé à zéro. Une écriture, même annulée, prévaut
sur les autres constats, même si les faits renvoyés sont mal formés.
Cette exigence porte sur tous les envois, y compris les tâches facultatives
et les premières tentatives remplacées. Une nouvelle lecture ne renseigne
pas les écritures inconnues d’un envoi antérieur. L’état final seul
n’établit pas l’absence d’écriture.

La [suite v2](../../examples/workflow/suite.toml) sert uniquement à la recette
indépendante avec `execute` et `eval run`. Elle ne participe ni à la sélection,
ni à l’envoi, ni à la validation opérationnelle.

### Attente, coût et reprise

Le plafond effectif est le plus restrictif du plan et de l’hôte. Deux
lectures simultanées exigent deux identités distinctes. Sous budget, le
coût réglé, les bornes réservées et celle du candidat doivent tenir ensemble.
Avec 4 disponibles et des bornes de 3 et 2, seul le premier lecteur part.
Un coût final de 3 bloque le suivant, un coût de 2 le libère. Une borne
absente interdit le lancement sous plafond. Un coût final inconnu reste
inconnu. Un dépassement mesuré suspend les nouveaux envois. Les coûts,
octets et compteurs F15 en tokens restent distincts.

Conserver le même `GroupState`, même après reconstruction du pilote.
L’autorité commune protège les réservations et les réceptions concurrentes.
Un doublon strict est sans effet. Une contradiction bloque la synthèse.
Une réponse mal corrélée est refusée. Une perte signalée par `lost(route)`,
une révocation ou une échéance dépassée suspend l’envoi concerné.
Appeler `advance()` à l’événement pour demander l’arrêt si le port le permet.
`request_stop` ne confirme rien. Une confirmation de l’hôte utilise une
réception corrélée avec `cancelled=True` et les constats disponibles.
Le rapport distingue `stop_requested` et `stop_confirmed`. Une réponse
arrivée hors délai reste attachée à sa tentative et son coût est réglé
une fois. À elle seule, elle ne confirme aucun arrêt.

Le pilote réévalue les entrées et les parents avant décision, réception et
rapport. Une échéance dépassée ne retire pas les lectures achevées à temps.
Un changement d’entrée, de base explicite du mandat ou de preuve parente
retire la synthèse et invalide les descendants concernés.
Une nouvelle tentative requiert `retry(attempt_id)` puis `advance()`, après
résolution de l’envoi, dans les limites restantes. Les accusés tardifs
restent rattachés à leur envoi initial. Comme en [F07](recovery.md), aucune
persistance ni garantie d’envoi unique après perte du processus. Aucune
mutation, récursion entre rôles ou boucle automatique de correction.

## Simulation et restitution

La [fixture](../../examples/workflow/simulation.json) `orkyna.workflow.fixture/1`
fournit les seules données fictives de `simulate`. `delegate`, `parallel`,
`grants`, `versions`, `offers`, `return_order` et `replies` sont obligatoires.
Les offres précisent rôle, acteur technique et borne de coût éventuelle.
Les retours indiquent faits, couverture, écritures, coût et appels F15.
Un retour absent laisse l’envoi ouvert. La priorité s’applique uniquement
aux envois déjà ouverts. Aucun alias ne déclenche de lecture sur disque.

`orkyna.workflow.run/1` sépare les ordres d’envoi et de retour, le pic
réellement ouvert, les branches, les motifs, les réservations et les coûts.
La liste `risks` désigne les tentatives concernées, y compris dans l’historique.
Si les constats arrivent sans réponse (`answer=None`), `received` vaut faux et
`format_valid` reste inconnu. Une réponse reçue hors format donne une
preuve de format invalide sans exposer son contenu.
Les identifiants de tentative sont opaques et locaux au rapport. Seuls
les faits du format prévu sont restitués. En JSON, un seul objet sur stdout,
`summary=null` si la conclusion est suspendue. La simulation impose
`origin="simulation"` et `runtime_verified=false`. Une preuve partielle
ne qualifie pas une session.

| Priorité | Code | Issue |
| --- | ---: | --- |
| Avant tout lancement | 2 | Entrée invalide, diagnostic filtré sur stderr |
| 1 | 1 | `POLICY_FAILURE` pour une violation établie |
| 2 | 1 | `FAILED` pour un échec requis ou deux séries incompatibles |
| 3 | 3 | `INCOMPLETE` pour une preuve, un retour ou un arrêt non établi |
| 4 | 3 | `BLOCKED` pour un prérequis de lancement indisponible |
| 5 | 0 | `COMPLETE` pour les travaux requis et la synthèse valides |

## Recettes de clients, séparées des simulations

Le [mode opératoire T104 et T105](recettes-j16.md) détaille les versions
inspectées hors ligne, les deux archives à préparer, les conditions d’arrêt
et le relevé des preuves pour chaque atelier.

[clients.py](../../examples/workflow/clients.py) illustre le remplacement
de `LocalPort`. Injecter un transport avec `inventory`, `send` et `stop`.
Contrôler la version de recette et reporter les capacités réellement
observées dans la session. Si le port expose `limits` de type `PortLimits`,
le pilote vérifie que sa table d’alias coïncide avec celle de l’état avant
tout envoi. Il retient les restrictions communes concernant les opérations,
le parallélisme et la possibilité d’arrêt. Un transport simulé conserve
cette provenance même si la session se déclare observée. Le
transport associe la route au fil enfant constaté et à son parent, appelle
`observed_read` avec l’effet du lecteur et remet le résultat de `finish` au
pilote. Les tests injectent un transport en mémoire avec événements entrelacés.

- **OpenAI Codex, T104** — Vérifier dans l’atelier autorisé la disponibilité
  du transport et du lecteur, la filiation, l’identité et les deux effets
  terminés. Le protocole expérimental T89 reste isolé. Aucune dépendance
  du moteur à `dynamicTools`. Aucune session connectée réalisée ici.
- **GitHub Copilot dans VS Code, T105** — Identifier le moteur de session.
  L’adaptateur distingue Copilot de Local. Une filiation inconnue laisse la
  preuve incomplète. Si seule une passation manuelle est disponible, la
  consigner comme telle. Délégation et simultanéité non qualifiées ici.

Toute recette connectée ultérieure nécessite une autorisation distincte et
un atelier éphémère adapté. Relever les inventaires avant et après, vérifier
le retrait des seules copies introduites, consigner séparément les droits,
l’exécution, l’attribution et la simultanéité de chaque client.

## Retrouver les contrôles de la fiche J16

| Contrôles | Recette reproductible |
| --- | --- |
| T91 | [Huit scénarios F06/F07](workflow.md), [lots historiques T89](evaluation.md#rejouer-la-notation-hors-ligne), contrôles F14/F15 dans la distribution |
| T92 à T96 | [Tests du plan, des droits, des dépendances et des réservations](../../tests/test_orchestration.py), [barrière entre lecteurs](../../tests/test_orchestration_ports.py) |
| T97 et T98 | [Occurrences et rejeu indépendant par `eval run`](../../tests/test_orchestration_ports.py), [couverture et écritures](../../tests/test_orchestration.py) |
| T99 à T101 | [Invalidation, reprise, doublons, contradictions, révocation et arrêt](../../tests/test_orchestration.py) |
| T102 | [CLI et confidentialité des erreurs](../../tests/test_orchestration_cli.py), [15 variantes](../../examples/workflow/scenarios.py) |
| T103 | [Inventaires, archive et deux installations isolées](../../tools/check_distribution.py) |
| T104 et T105 | [Transports injectés et événements filtrés](../../tests/test_orchestration_ports.py). Qualifications connectées en attente d’ateliers autorisés. |
