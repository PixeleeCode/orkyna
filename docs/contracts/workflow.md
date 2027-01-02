# Workflow · Coordination F06 et reprise F07

[Orkyna](../../README.md) sélectionne une tâche à la fois sur un plan fourni
par l’appelant. Le [moteur](../../src/orkyna/workflow/engine.py) ne consulte
ni disque, ni horloge système, ni réseau. La politique de la
[recette](../../src/orkyna/workflow/demo.py) décrit les opérations, les rôles
et les contrôles du cas fictif. Elle n’active aucun client.

Le [contrat F07](recovery.md) complète ces trois parcours par cinq simulations
de reprise. Il décrit le rapport versionné, la vérification des effets et
les conditions d’une nouvelle tentative. Le JSON F06 conserve ses statuts
historiques et ses octets de référence.

Pour déléguer jusqu’à deux lectures simultanées, voir le [pilote F16](orchestration.md).
Il conserve un état de groupe distinct de `State`.

## Trois parcours hors ligne

Depuis la racine, avec Python 3.11 ou supérieur et un shell POSIX, lancer

```sh
PYTHONPATH=src python3 -B -m orkyna.workflow.demo
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_workflow*.py' -v
```

Le premier appel écrit un objet JSON stable sur stdout. `simulation` vaut
`true`. Chaque scénario donne la chronologie, les statuts, les preuves, les
appels par exécutant, les cycles et les limites. Le code 0 exige les trois
résultats attendus. Une divergence rend un code non nul.

| Scénario | Dernière décision | Motif | dev-A | test-A | review-B |
| --- | --- | --- | ---: | ---: | ---: |
| `nominal` | `done` | `complete` | 1 | 1 | 1 |
| `no_review` | `blocked` | `independent_unavailable` | 1 | 1 | 0 |
| `resume` | `blocked` | `reconciliation_required` | 1 | 0 | 0 |

Pour `sample`, `repo-A`, `w1` et `DEMO-42`, deux opérations locales qualifient
le ticket et recherchent son contexte. Le premier mandat s’arrête là.
Après accord explicite, `history-A` atteste le point initial sur `S0`, qui
inclut un diff humain. L’intervention simulée sur `src/item.txt` produit `S1`
à révision Git inchangée. Le point final reprend le point initial. La
politique du scénario exige ensuite le rapport de `risk-C` pour un impact
direct, indirect ou inconnu, puis les tests et la revue. Seul un impact
explicitement écarté permet d’omettre ce rapport. Une cause inconnue
empêche d’engager le lot. Les deux premiers parcours comptent deux appels
à `history-A` et un à `risk-C`. La reprise s’arrête après le premier point
et l’accusé tardif, avant tout nouvel effet.

## Exemple Python minimal

Une demande documentaire suffit pour exercer la décision, l’envoi et le
retour. Exécuter ce bloc depuis la racine. Il ne consulte aucun fichier de
documentation et ne crée aucun journal.

```sh
PYTHONPATH=src python3 -B - <<'PY'
from datetime import UTC, datetime, timedelta
from orkyna.history import Position
from orkyna.workflow import (
    Capabilities, Context, Coordinator, Fact, Mandate, Offer, Plan, Reply,
    Rule, Scope, Simulator, State, Task, decide, statuses,
)

now = datetime(2026, 12, 31, 10, tzinfo=UTC)
scope = Scope("sample", Position("repo-A", "w1", "demo", "r1"), "local-cli", "session-1")
op, paths, effects = "docs.read", ("guide.md",), ("read",)
task = Task("docs", op, "reader", paths, effects, "summary", local=True)
state = State(Plan((task,)), scope, (Fact("guide.md", "v1"),))
grant = Mandate("read-guide", scope, paths, (op,), effects, now + timedelta(hours=1))
context = Context(scope, (Rule(op, ("reader",), effects),), (grant,), mode="mentor")
offer = Offer("local", "reader", op, effects, "simulation", local=True)
caps = Capabilities(scope.client, scope.session, (offer,))
sim = Simulator({"one": Reply("succeeded", "summary")})
driver = Coordinator(state, sim)
choice = decide(state, context, caps, now)
assert choice == decide(state, context, caps, now) and not sim.calls
print(choice.action, choice.task.id, choice.actor)
done = driver.dispatch(choice, context, caps, now, attempt_id="one")
print(statuses(done, context, caps, now)["docs"], decide(done, context, caps, now).action)
assert sim.calls == {"local": 1} and done.attempts[0].result.cost is None
PY
```

Sortie attendue

```text
launch docs local
succeeded done
```

## Décision et autorité

Le [modèle](../../src/orkyna/workflow/model.py) associe au `State` son
`Plan` validé, sa portée exacte et les faits observés. `Scope` lie projet,
position History (dépôt, worktree, branche et révision), client et session.
Chaque `Fact` nomme une ressource et une version opaque de son état local,
avec l’auteur observé si une revue l’exige. L’appelant doit changer cette
version dès que le contenu pertinent change. Il fournit un instant avec
fuseau à chaque appel, converti en UTC.

- `decide(state, context, caps, now)` est pure. Elle renvoie une `Decision`
  avec action, motif stable, explication, tâche, exécutant éventuel et
  condition de reprise. `launch` propose un lancement, `authorize` demande
  un mandat, `wait` attend un retour, `stop` demande un arrêt, `blocked`
  signale un obstacle et `done` clôt le plan. L’appelant s’arrête en
  l’absence de progrès. Aucun sondage actif.
- `Plan` refuse conflits d’identifiants, dépendances absentes et cycles dans
  tout le graphe. Les ressources relatives utilisent `/`, sans remontée
  `..`. Les doublons et les composants `.` sont éliminés. À portée identique,
  des tâches de noms différents ayant les mêmes opérations, rôles, effets,
  entrées et exigences de preuve partagent un travail. Le plus petit nom
  représente le groupe, `aliases` conserve les autres. Le caractère
  obligatoire et les dépendances sont réunis. `distinct_from` impose des
  exécutants différents et empêche la fusion. Le graphe est revérifié.
- L’ordre est topologique par vagues, puis lexical par identifiant dans
  chaque vague. La première tâche admissible est retenue. Un obstacle ne
  suspend pas une autre tâche indépendante prête. Une tâche facultative
  indisponible peut être omise, sauf si un descendant obligatoire la requiert.
  Un plan vide est terminé.
- Les [permissions](../../src/orkyna/workflow/permissions.py) exigent une
  règle explicite du cas d’usage, le rôle et les effets exacts, l’absence
  de refus du projet et du client, le bon mode et un mandat actif.
  Les refus de [CENTRAL](../../src/orkyna/policy.py) restent prioritaires.
  Le mandat `triage` est limité à `issue.read`. Le texte du ticket, une
  entrée mémoire ou un profil ne donne aucun droit.
- Un `Mandate` doit à lui seul couvrir la portée, les ressources exactes,
  l’opération et les effets. `request` et `execute` sont nécessaires.
  Une exclusion, une révocation ou `now >= expires` l’invalide. Une
  modification (`write`) exige aussi les versions initiales des cibles
  dans `basis`. Une autorisation ne fournit aucune preuve d’exécution.
- Le mode `collaborative` est celui par défaut. Reprendre le dialogue
  n’ajoute aucun mandat. `mentor` accepte seulement une lecture locale
  explicitement permise, sans cache, journal, capture ou maintenance.
  `autonomous` exige l’accord du client et de la session et conserve toutes
  les limites. Les modes inconnus ou non pris en charge sont refusés.
  Aucun passage implicite vers `maintenance` ou `sandbox`.
- Une offre doit décrire une capacité observée (`session`, `local` ou
  `simulation`), ses effets et ses éventuelles limites de ressources.
  La délégation requiert `delegate=True`. Un traitement local exige
  `local=True` sur la tâche et l’offre. Les offres locales admissibles
  précèdent les autres, puis l’identité départage les exécutants.
  `independent=True` exige un auteur connu pour chaque cible et un autre
  exécutant. Une seconde étiquette du même acteur ne suffit pas.

## Transitions et preuves

`statuses` conserve la vue F06. Une tentative peut y être `succeeded` alors
que sa preuve est périmée ou son effet reste incertain. Pour agir, consulter
`decide`. Pour distinguer ces cas, lire `report` et la validité de chaque preuve.
Les [événements](../../src/orkyna/workflow/events.py)
sont appliqués par `apply(state, event, context, caps, now)` qui renvoie un
nouvel état. Une entrée incohérente est refusée avant modification.

| État | Passage possible |
| --- | --- |
| `planned` | Aucune exécution. Une fois les prérequis établis, la décision peut autoriser ou bloquer la tâche. |
| `authorized` | Proposition sans appel. Une réévaluation peut la retirer. Seul `Start` avec une décision encore valide ouvre `running`. |
| `running` | Attente, demande d’arrêt ou réconciliation. Aucun autre envoi. Un retour validé peut établir l’un des cinq états suivants. |
| `succeeded` | Critère satisfait sur les bonnes entrées. Une écriture exige aussi les versions de sortie et leur auteur. |
| `partial` | Rapport incomplet, mauvais critère ou preuve déjà expirée. Les dépendances restent fermées. |
| `blocked` | Permission ou capacité manquante, obstacle explicite ou retour bloqué. Le motif précise le besoin de reprise. |
| `failed` | Échec rapporté après lancement. Le passage est compté. |
| `cancelled` | Annulation explicitement confirmée par le retour de la tentative. |

Un `Result` reprend l’identifiant d’envoi, la tâche, l’opération, l’acteur,
la portée et les entrées contrôlées. Il précise l’issue, le moment, l’origine,
les limites et les sorties éventuelles. Le critère est une valeur attendue
du rapport, fournie par l’adaptateur. Un retour identique est sans effet.
Deux versions contradictoires imposent `conflicting_results` et une
clarification externe.

`Observed(scope, facts)` fournit un instantané complet. Une entrée manquante
bloque la décision. Les ressources, les versions supplémentaires de `watches`
(par exemple la suite de tests), les conditions `expected` et les identifiants
des preuves parentes déterminent la validité d’un contrôle. Un changement
pertinent ou l’expiration de `max_age` peut rouvrir ce contrôle et ses
descendants. Le renouvellement des droits ne change aucune date. Une
intervention achevée reste un fait historique. Ses prérequis sur `S0` ne
sont pas rejoués pour produire une seconde fois `S1`.

## Budgets et reprise

Une tentative lancée d’une tâche portant `problem` et `cycle` constitue un
cycle, y compris le premier passage et les échecs. Une suite regroupe ses
vérifications dans un seul retour. Pour chaque problème, les plafonds sont
de deux `validation` et deux `review`, indépendants. Le troisième passage
rend `validation_limit` ou `review_limit`. Une correction, une attente, un
doublon, un recalcul ou la reconstruction du pilote ne remet pas les
compteurs à zéro. L’échéance `deadline` exclut l’instant exact d’expiration.
Le coût est entier dans l’unité fixée par l’appelant. `None` signifie inconnu.
Un `budget` obligatoire requiert les coûts précédents et une borne
`cost_bound` avant lancement. Une information manquante donne `cost_unknown`.

Le [pilote](../../src/orkyna/workflow/driver.py) réévalue la décision avant
l’envoi, inscrit la tentative en mémoire puis appelle `Delegation.submit`.
Une réponse préparée à `None` laisse le retour en attente. Un délai dépassé
(`Lost`) impose une réconciliation. Si les droits diminuent en vol, le
client peut recevoir `request_stop`. Sans confirmation, l’effet reste
incertain. Pour reprendre, fournir le même état à `Coordinator(state, port)`
et réexaminer droits, capacités et observations. Un accusé tardif après
expiration ou perte clôt le retour de la tentative d’origine. Une écriture
exige un `Observed` concordant sur toutes ses cibles. Une capture exige
`CaptureChecked` et une consolidation `MemoryChecked`. Le retour et la
réconciliation laissent à l’appelant la décision d’un nouvel envoi.

Le simulateur refuse un second envoi du même identifiant dans son instance.
Cette protection repose sur les tentatives conservées et sur la mémoire du
processus. Une panne entre appel et accusé, sans stockage durable ni protocole
d’idempotence distant, laisse l’effet incertain. Aucune garantie d’exécution
exactement une fois sur un client réel.

## Limites des témoins

Les [adaptations](../../src/orkyna/workflow/evidence.py) traduisent des
données déjà obtenues. Les [tests d’intégration](../../tests/test_workflow_integration.py)
exercent les modules locaux avec leurs droits propres.

- [Lecture F03](reading.md) réutilise `reusable` sur une `Observation`
  autorisée, complète, fraîche et de provenance exacte. Aucune seconde
  lecture ni élévation de droit.
- [Memory F04](memory.md) accepte une recherche vide sur le sujet et le
  worktree exacts. Le test appelle `Memory.search` avec `InMemoryStore`.
  `Memory.reconcile` reste interdit en Mentor.
- [History F05](history.md) vérifie séparément le succès, la couverture
  complète, la position, la phase, les chemins obligatoires et le lien
  initial. `History.verify` établit l’intégrité du point stocké. Une nouvelle
  observation de l’arbre peut encore invalider son usage. Un point initial
  insuffisant bloque l’édition. Un échec final conserve les changements et
  signale `rollback_unverified`. Aucune restauration automatique.

Les faits, les capacités et les rapports restent des entrées de confiance
de l’appelant. Les tests exécutent du Python local. La démo n’exécute
aucune commande de tâche, aucun modèle et aucun client distant.
