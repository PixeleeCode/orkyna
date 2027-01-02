# F07 · Valider et reprendre une intervention

Le [workflow F06](workflow.md) conserve les demandes et les retours.
Le [rapport v1](../../src/orkyna/workflow/report.py) distingue ce qui a été
annoncé, ce qui a été constaté et ce qui justifie encore la décision.
La [réconciliation](../../src/orkyna/workflow/recovery.py) porte sur une
tentative déjà envoyée. Seul `Coordinator.dispatch` appelle le port.

Le [contrat F16](orchestration.md) décrit la reprise des groupes de lectures
avec réservations partagées. Ce pilote possède son propre rapport.

## Recette hors ligne

Depuis la racine, avec Python 3.11 ou supérieur dans un shell POSIX, lancer

```sh
PYTHONPATH=src python3 -B -m orkyna.workflow.recovery_demo
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_workflow*.py' -v
```

La [démo](../../src/orkyna/workflow/recovery_demo.py) imprime un objet JSON
avec `version: 1`, `simulation: true` et cinq entrées dans `scenarios`.
Chaque entrée reprend la décision, les risques, les preuves, les statuts et
la consommation du rapport. `calls` compte les envois observés au simulateur.
Le code 0 exige les cinq résultats, y compris les refus et les compteurs.

| Scénario | Dernière décision | Envois History / édition / tests / revue |
| --- | --- | --- |
| `capture_unconfirmed` | `blocked / reconciliation_required` après l’accusé tardif et la seule observation de l’arbre | 1 / 0 / 0 / 0 |
| `capture_verified` | `launch / authorized` propose `edit` après vérification du point et de l’arbre | 1 / 0 / 0 / 0 |
| `selective_validation` | `on_change` propose les tests. Après le deuxième passage, `blocked / validation_limit` refuse le troisième | 2 / 1 / 2 / 2 |
| `write_uncertain` | `blocked / reconciliation_required` car l’auteur observé diffère | 1 / 1 / 0 / 0 |
| `write_confirmed` | `launch / authorized` propose seulement `after`, sans accusé inventé | 1 / 1 / 0 / 0 |

## Lire deux fois le même bilan

Cet exemple reprend le cas d’une capture dont l’accusé est perdu. Les deux
témoins History sont préparés en mémoire. Le dernier appel propose l’édition.

```sh
PYTHONPATH=src python3 -B - <<'PY'
from orkyna.workflow import (
    CaptureChecked, Coordinator, Lost, Observed, Simulator, apply, decide, report, report_json,
)
from orkyna.workflow.demo import NOW, permissions, prepared, scenario

ctx, caps = permissions(approved=True)
replies = prepared()
port = Simulator(replies | {"try-before": None})
driver = Coordinator(scenario(), port)
for name in ("ticket", "memory", "before"):
    choice = decide(driver.state, ctx, caps, NOW)
    assert choice.action == "launch" and choice.task.id == name
    driver.dispatch(choice, ctx, caps, NOW, attempt_id="try-" + name)

state = apply(driver.state, Lost("try-before"), ctx, caps, NOW)
state = apply(state, Observed(state.scope, state.facts), ctx, caps, NOW)
first = report(state, ctx, caps, NOW)
assert report_json(first) == report_json(report(state, ctx, caps, NOW))
print(first["decision"]["reason"])
check = CaptureChecked("try-before", state.scope, NOW, replies["try-before"].capture)
verified = apply(state, check, ctx, caps, NOW)
assert verified.attempts[-1].result is None
next_step = decide(verified, ctx, caps, NOW)
print(next_step.action, next_step.task.id, port.calls["history-A"], port.calls["dev-A"])
PY
```

Sortie attendue

```text
reconciliation_required
launch edit 1 0
```

## Contrat du rapport

`report(state, context, caps, now, *, adapter=None)` retourne un dictionnaire.
`report_json(data)` en produit les octets UTF-8, avec clés triées et sans
saut de ligne. `summary(data)` fournit un résumé humain de la même projection.
Les trois fonctions n’appellent ni lecteur, ni stockage, ni horloge. La
version entière `version` appartient à cette restitution uniquement.

| Champs | Lecture |
| --- | --- |
| `scope`, `mode`, `simulation`, `origins`, `at` | Projet, dépôt, worktree, branche, révision, client, session, mode et instant UTC fourni. La présence d’une simulation est signalée même si les origines sont mixtes. |
| `facts`, `observed_at`, `changes` | Instantané local, date connue de sa mise à jour et dernières sorties confirmées encore présentes, une ligne par ressource. La date de consultation ne rafraîchit aucune preuve. |
| `decision`, `blockers`, `risks` | Action globale de `decide`, motif stable, tâche et tentative éventuelles, condition de reprise, obstacles et risques. Seul `launch` propose un envoi. |
| `tasks` | Identifiant canonique, alias, rôle, opération, exigence, parents, critère, disponibilité de l’offre, proposition de lancement, motif, `workflow_status` F06 et `status` public. `valid` indique si la preuve vaut sur les entrées actuelles. |
| `attempts` | Envois dans l’ordre, identifiant, acteur, mandat, début, origine, parents d’origine, arrêt, perte, statut historique, résultat annoncé ou `null`, effets attendus et observés, divergence, limites et coût. |
| `attempts[].proof` | Critère, portée, ressources et versions contrôlées, parents utilisés, source, date d’observation, satisfaction initiale, validité actuelle et motif d’invalidation. `superseded` identifie une tentative remplacée. |
| `consumption` | Envois et appels par acteur, cycles `validation` et `review` par problème, somme des coûts connus si tous sont mesurés. Une mesure absente reste `null`. |

Le résumé consolide les changements confirmés, les contrôles valides et
ceux à établir. Il conserve les risques. Les versions et identifiants
fournis doivent être des références techniques publiques. L’adaptateur
garde les textes, les secrets et les chemins locaux absolus hors de ces
champs. La projection filtre les identifiants non conformes, masque les
limites libres et omet le titre, le contenu mémoire et le texte du retour.

## Statuts et rôles

La [mission de triage](../../catalog/roles/triage.md) définit les champs
du ticket et la lecture seule. Les [profils](profiles.md) décrivent des
candidats. [Doctor](doctor.md) expose une autorisation, [Lecture](reading.md)
un état complet ou partiel, [Memory](memory.md) un reçu, [History](history.md)
une couverture et des risques. Aucun de ces contrats ne fournit le vocabulaire
de fin de tâche d’un projet consommateur.

| Situation | `tasks[].status` |
| --- | --- |
| Avant appel | `waiting_prerequisites`, `authorization_required`, `ready`, `tool_unavailable`, `independent_unavailable`, `refused`, `omitted` |
| Envoi en cours | `running`, `stop_requested`, `stop_unconfirmed`, `uncertain` |
| Retour insuffisant | `failed`, `blocked`, `partial`, `cancelled` |
| Vérification à reprendre | `stale`, `conflict`, `reconciliation_required`, `reconciling`, `absent` |
| Preuve établie | `succeeded`, `simulated_success`, `effect_verified` pour un effet confirmé indépendamment d’un succès déclaré, `historical` pour un prérequis consommé |

`RoleAdapter(vocabulary)` reçoit une table explicite par rôle et par statut.
L’injecter dans `report` ajoute `role_status` et conserve le statut interne.
Chaque table réserve sa valeur de `succeeded` au succès réel. Une preuve
simulée, même héritée d’un parent, ne peut donner ce statut. Un rôle, un
statut ou une correspondance absents, ou une traduction qui confond les
deux verdicts, donnent `ValueError("incompatible_status")`.
Les [tests](../../tests/test_workflow_report.py) utilisent uniquement deux
vocabulaires fictifs.

| Statut | `tester` fictif | `reviewer` fictif |
| --- | --- | --- |
| `succeeded` | PASS | accepté |
| `simulated_success` | SIM | fictif |
| `stale` | OLD | caduc |

## Vérifier un effet sans le répéter

L’appelant autorisé fournit les [événements](../../src/orkyna/workflow/events.py)
au réducteur `apply`. Le moteur fait confiance à la provenance des observations
de cet appelant. Le port de délégation ne peut renvoyer qu’un `Result` ou
`None`. Le simulateur F06 peut joindre directement les observations préparées
à un succès synchrone. Pour un port réel, une mutation attend un constat
externe. Un accusé tardif, un échec ou une annulation peuvent laisser une
mutation en suspens.

- **Fichier** — `write` porte sur toutes les cibles de la tâche. Après
  `Lost`, fournir un `Observed(scope, facts, at)` complet. Sans retour,
  `Task.outputs` doit avoir annoncé les versions et l’auteur de toutes les
  sorties avant l’envoi. Avec un retour probant, ses sorties peuvent servir
  de cible. Chaque version doit différer de l’entrée et l’auteur doit être
  l’exécutant. Un fichier inchangé ne prouve aucune absence d’effet.
- **History** — `history.capture` utilise `("capture",)`, sans `produced`.
  `CaptureChecked` lie la tentative, la portée et l’instant à un
  `CaptureEvidence` contenant le résultat de capture, celui de
  `History.verify(point)`, les faits capturés et l’observation des cibles.
  La demande, la position, la phase, la couverture et le point doivent
  correspondre. Le point final reprend exactement le point initial consommé
  par l’intervention. Un point insuffisant expose `block_intervention` ou
  `rollback_unverified`. Aucune restauration automatique.
- **Memory** — `memory.consolidate` déclare `("consolidate",)` et
  `Task.memory_version`, une `memory.Version` attendue. `MemoryChecked`
  porte la tentative, la portée, l’instant, la portée Memory, la demande et
  le résultat de `Memory.reconcile(scope, request_id)`. Seul `applied` avec
  l’identité et la révision exactes confirme l’effet. `absent` établit
  l’absence. `unknown` maintient le blocage. Le module Memory exige ses
  propres permissions et son mode de maintenance explicite. Aucun passage
  automatique depuis Mentor.
- **Lecture et contrôle** — `read` exige le retour du bon acteur sur les
  entrées et les preuves parentes encore pertinentes. Une capacité disponible
  ou une permission ne fournit aucune preuve d’exécution.

Pour History et Memory, `Task.request_id` fixe la demande au premier envoi.
À défaut, utiliser `Attempt.id`. Un témoin History synchrone déjà vérifié
par l’adaptateur F06 peut conserver son identifiant initial. Une nouvelle
tentative utilise sa propre identité. Une preuve doit dater de l’envoi ou
d’après le retour connu. Sans `max_age`, le rapprochement exige un constat
à l’instant fourni. `Observed` sans date explicite est daté de cet instant.
Un doublon identique ne consomme rien. Une contradiction impose
`conflicting_results` et la vérification d’une autre tâche ne l’efface pas.

## Invalidation et reprise

Le [moteur](../../src/orkyna/workflow/engine.py) compare les faits pertinents
de `inputs`, y compris `watches`, `expected`, les parents et `max_age`.
L’auteur est contrôlé pour les mutations, les attentes explicites et la
revue indépendante. Une nouvelle version de la suite invalide les tests et la revue
qui en dépend. Le changement de version locale suffit à révision Git égale.
Une intervention consomme ses prérequis sur S0. Sa sortie S1 doit encore
correspondre pour justifier les contrôles suivants.

Une nouvelle recherche Memory avant l’édition change le parent de la
capture. `capture_verification_required` suspend son usage. Pour réutiliser
le point, vérifier le même mandat, les entrées, l’arbre et le point avec
`CaptureChecked`. La tentative garde les parents de l’envoi et la preuve
référence les parents revérifiés. Si une preuve parente expire pendant
l’interruption, la confirmation du point clôt l’envoi sur ses parents
historiques. La lecture expirée redevient nécessaire avant de pouvoir
réutiliser le point. Le renouvellement des droits ne renvoie aucune capture.

Les effets `unknown` ou `partial` restent bloqués tant que leur sort est
incertain. Après une absence certaine ou une preuve antérieure devenue
inutilisable, `Retry(attempt_id, scope)` matérialise la décision explicite
de l’appelant. Elle exige les prérequis et un mandat actif. Vérifier de
nouveau `decide` et fournir un autre identifiant à `dispatch`. Les limites
de deux validations et deux revues par problème incluent les échecs et
survivent à `Coordinator(state, port)`. Aucune observation ou restitution
n’entame un cycle.

Les [intégrations locales](../../tests/test_workflow_recovery_local.py)
comptent séparément envois, vérifications et publications sur `sandbox()`,
`LocalStore` et `InMemoryStore`. La reprise suppose le même état disponible
en mémoire. Elle ne fournit ni journal durable ni garantie d’exécution unique
après perte du processus.
