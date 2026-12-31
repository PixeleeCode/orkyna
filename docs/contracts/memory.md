# Memory · F04

[Memory](../../src/orkyna/memory/service.py) s’utilise en Python 3.11 ou supérieur.
Le module ne se branche sur aucun agent. Il ne modifie ni la CLI ni les
[permissions du triage](v1.md). Aucun stockage n’est créé à l’import.

## Essai hors ligne

Depuis la racine du dépôt, exécuter ce bloc dans un shell POSIX. Les deux
dépôts `atlas`, les worktrees, les textes, les autorisations et l’observation
amont sont des données fictives de la recette F04. L’horloge indique 10 h 30 UTC.
Le premier accusé se perd. La même clé de demande `r1` est indépendante
dans chacune des trois portées.

```sh
PYTHONPATH=src python3 -B - <<'PY'
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from orkyna.core import Observation
from orkyna.memory import Conflict, Knowledge, Memory, Permission, Retention, Scope
from orkyna.memory.adapters import F03StatusSource, InMemoryStore

t = datetime(2026, 1, 15, 10, tzinfo=UTC)
hour = timedelta(hours=1)
delay = timedelta(minutes=30)
labels = {"repo-A": "atlas", "repo-B": "atlas"}
a = Scope("sample", "repo-A", "w1")
b = Scope("sample", "repo-B", "w1")
c = Scope("sample", "repo-A", "w2")
key = "DEMO-42"
items = (
    Knowledge(a, "A", key, "Vue", "Le filtre conserve la sélection.", "demo", t, hour),
    Knowledge(b, "B", key, "Vue", "Le tri est décroissant.", "demo", t, hour),
    Knowledge(c, "C", key, "Vue", "Le bouton réinitialise la vue.", "demo", t, hour),
)
rules = Retention(
    frozenset((s, "demo") for s in (a, b, c)),
    {"CLOSED": True, "OPEN": False}.get, hour, delay,
)
grants = {
    (op, s): Permission(op, s, True, t + hour)
    for s in (a, b, c)
    for op in ("memory.propose", "memory.consolidate", "memory.search")
}
for op in ("memory.reconcile", "memory.archive", "memory.status"):
    reader = "status-demo" if op == "memory.status" else None
    grants[op, a] = Permission(op, a, True, t + hour, reader)

proof = Observation(
    project="sample", key=key, reader="status-demo", source_kind="upstream",
    read_at=t, kind=None, resolution="missing", title=None, observed_at=t,
    operation="issue.status.current", status="CLOSED",
)
source = F03StatusSource(a, (proof,))

class LostAckStore(InMemoryStore):
    commits = 0

    def commit(self, change, *, guard):
        version = super().commit(change, guard=guard)
        self.commits += 1
        if self.commits == 1:
            raise InterruptedError("accusé perdu")
        return version

store = LostAckStore()
memory = Memory(store, source, rules, lambda: t + delay,
                lambda op, scope: grants.get((op, scope)), mode="maintenance")
for item in items:
    scope = item.scope
    proposal = memory.propose(scope, item)
    assert proposal.accepted
    try:
        memory.consolidate(scope, proposal, request_id="r1", expected_revision=0)
    except InterruptedError:
        memory = replace(memory)  # nouveau service, même stockage
        check = memory.reconcile(scope, "r1")
        assert check.state == "applied"
        result = memory.consolidate(scope, proposal, request_id="r1", expected_revision=0)
        assert result == check.result and result.revision == 1 and store.commits == 1
        print("reprise", result.identity, check.state, "écritures", store.commits)

for item in items:
    scope = item.scope
    found = memory.search(scope, subject=key)
    assert [entry.knowledge for entry in found] == [item]
    print(labels[scope.repository], scope.repository, scope.worktree, item.identity)

plan = memory.plan_archive(a, "A")
assert plan.reason == "eligible"
source.observations = ()
try:
    memory.apply_archive(plan)
except Conflict as error:
    assert str(error) == "status_unknown"
    print("archivage refusé", error)
else:
    raise AssertionError("archivage sans preuve")
assert memory.search(a)[0].revision == 1 and store.commits == 3
PY
```

Sortie attendue

```text
reprise A applied écritures 1
atlas repo-A w1 A
atlas repo-B w1 B
atlas repo-A w2 C
archivage refusé status_unknown
```

## Décisions et effets

L’appelant fournit les identités logiques et la politique d’autorisation.
Une portée associe projet, identifiant stable du dépôt et worktree.
Le libellé affiché, la branche et le sujet ne servent jamais d’identité
du dépôt. `Scope("sample", "repo-A", None, "repository")` désigne
explicitement le partage dans ce dépôt. Il faut une permission sur cette
portée exacte. Une recherche infructueuse ne s’élargit jamais.

Chaque permission vise une opération et une portée. Le sujet facultatif
de la connaissance permet de filtrer les résultats dans cette portée.
L’autorisation doit être explicitement positive et encore valable à l’instant
du contrôle. Une décision absente, mal liée, refusée, expirée ou modifiée
entraîne `PermissionError`. Le droit `issue.read` ne confère aucun de ces droits.

| Appel | Permission | Effet |
| --- | --- | --- |
| `search` | `memory.search` | Lit les entrées actives de la seule portée demandée. Aucun appel de statut. Le tuple vide est un succès. |
| `propose` | `memory.propose` | Calcule une proposition en mémoire sans consulter le stockage. `no_candidate` distingue l’absence d’un refus tel que `unverified_source`. |
| `consolidate` | `memory.consolidate` | Relit la demande. Pour un nouvel effet, vérifie l’admission et le mandat sous le contrôle du stockage, puis insère ou met à jour. |
| `plan_archive` | `memory.archive` et `memory.status` | Lit l’entrée et qualifie les preuves déjà disponibles. Renvoie le motif et la révision sans mutation. |
| `apply_archive` | Les deux mêmes permissions | Recontrôle le plan puis passe l’entrée à `archived` et incrémente sa révision. Aucune suppression. |
| `archives` | `memory.archives` | Consulte uniquement les archives, y compris après expiration du rappel. |
| `reconcile` | `memory.reconcile` | Inspecte un reçu par portée et identifiant de demande. Ne lance aucune réparation. |

Le mode par défaut `mentor` accepte seulement `search`, `archives` et
`propose` lorsque ces opérations sont autorisées. Les lectures doivent
être locales et sans effet. Ce mode interdit la maintenance, l’accès aux
fichiers, les écritures temporaires, la journalisation et les requêtes distantes.
Le mode `maintenance` ne donne aucun droit à lui seul. Les contrôles
couvrent les appels à Memory. Les dépendances injectées doivent respecter
leurs contrats, notamment l’absence d’effets externes en Mentor.

## Rappel et conservation

- Les [données immuables](../../src/orkyna/memory/model.py) utilisent des
  identifiants sans chemin. Une provenance absente, une date sans fuseau,
  une durée non positive ou une portée incohérente entraîne `ValueError`.
  La date est normalisée en UTC. Les textes fournis restent des données
  informatives. Ils ne sont jamais exécutés et n’accordent aucun droit.
- L’admission vérifie le couple portée et provenance déclaré par la
  politique, puis `observed_at <= now < observed_at + max_age`.
  Le rappel exige en plus l’état actif. À 10 h 59 min 59 s, A est encore
  fraîche. À 11 h elle est périmée. La lecture ne renouvelle aucune date
  et l’expiration n’archive rien.
- `subject` compare le sujet à l’identique. `query` recherche une sous-chaîne
  du titre ou du contenu avec `casefold()`. Tri par observation décroissante
  puis identifiant croissant. Deux titres identiques restent indépendants.
- [F03StatusSource](../../src/orkyna/memory/adapters.py) reçoit des
  observations déjà obtenues pour une portée et un sujet. Il vérifie la
  portée, absente de l’observation F03, puis délègue la qualification à
  [current_status](../../src/orkyna/evidence.py). Le lecteur vient de
  `memory.status`. Un lecteur inconnu, une preuve absente, future, périmée,
  locale ou relative à un autre sujet donne `status_unknown`. Une source
  indisponible (`OSError`) donne `status_unavailable`.
- Les libellés différents donnent `status_conflict`. Dans cet exemple,
  seul `CLOSED` autorise l’archivage après 30 minutes depuis l’observation
  de statut la plus récente. `OPEN` donne `open` et un libellé inconnu reste
  indéterminé. La règle métier et le délai sont injectés. À l’application,
  une nouvelle preuve, même favorable, impose un nouveau plan
  (`proof_changed`). Un changement de révision donne `revision_conflict`.

## Écriture et reprise

Le [contrat MemoryStore](../../src/orkyna/memory/store.py) sépare l’identité
de la connaissance de celle de la demande. La révision attendue vaut 0
pour créer. Pour modifier, fournir la révision actuelle et une nouvelle
demande. Un conflit exige une relecture et une résolution explicite.
Aucun texte n’est fusionné. Une archive, un changement de sujet ou une
observation plus ancienne ne peuvent écraser l’entrée.

Le stockage compare la demande complète, y compris la révision attendue,
et publie ensemble entrée et reçu. Une répétition exacte renvoie la version
d’origine, même après une modification ultérieure. Réutiliser la clé pour
une demande différente donne `request_conflict`. Le magasin de démonstration
sérialise ces opérations sous un verrou. Les contrôles sous verrou doivent
rester locaux et ne pas rappeler le magasin.

Après interruption, `lookup` doit pouvoir garantir l’application ou
l’absence. `reconcile` rend `applied` avec la version, `absent` si l’absence
est certaine, ou `unknown` si la lecture échoue ou si le reçu est incohérent.
Une nouvelle consolidation relit toujours le reçu. En cas de doute,
`StoreUnavailable` bloque l’écriture. Une lecture ordinaire indisponible
propage aussi l’échec. Après une absence certaine, seule une nouvelle
consolidation autorisée peut écrire.

Recréer le service conserve ici le même objet `InMemoryStore`. La fin du
processus perd les entrées et les reçus. Un futur adaptateur durable devra
assurer leur atomicité et leur relecture après redémarrage. Pour reprendre
[la suite de contrat](../../tests/test_memory_store.py), combiner
`MemoryStoreContract` avec `unittest.TestCase` et fournir `make_store()`
sur un stockage vide et jetable. Aucun ancien moteur, format historique,
service amont ou client réel n’a été validé. Aucune migration n’est lancée.

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_memory*.py' -v
```
