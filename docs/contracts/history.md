# History · F05

[History](../../src/orkyna/history/service.py) capture des fichiers sélectionnés
avant et après une intervention simulée. La restauration vise les octets qui
étaient présents au départ, y compris les modifications humaines non commitées.
Cette API Python 3.11+ est indépendante de Memory et de la CLI. Elle n'appelle
ni Git, ni client, ni service externe. Rien n'est initialisé à l'import.

## Deux preuves sur des copies jetables

Depuis la racine, dans un shell POSIX, exécuter ce bloc hors ligne. Les noms,
les octets et les deux scénarios proviennent de la recette synthétique J05.
Les identités, les références, l'horloge, l'autorité et les confirmations sont
fictives. Chaque appel à `sandbox()` fournit un arbre neuf et le détruit à la
sortie avec son stockage frère. Aucune racine de travail existante n'est passée
à cette fabrique.

```sh
PYTHONPATH=src python3 -B - <<'PY'
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from orkyna.history import Confirmation, Grant, History, HistoryError, Limits, Position, Request
from orkyna.history.local import LocalStore, sandbox

t = datetime(2026, 12, 31, 10, tzinfo=UTC)
start = Position("repo-demo", "worktree-demo", "essai", "initial")
end = replace(start, revision="final")
txt, binary, cache = "src/item.txt", "assets/item.bin", "cache/context.json"
paths = (txt, binary)
initial = {
    txt: b"human edit\n", binary: bytes([0, 255, 13, 10]),
    "notes.txt": b"untouched\n", cache: b"{}",
}
final = {txt: b"agent edit\n", binary: bytes([0, 254, 13, 10])}
first = Request("a", start, paths, Limits(64, 128, 256), (cache,), (cache,))

def run(stale):
    with sandbox() as tree:
        root = tree.root
        for path, data in initial.items():
            (root / path).parent.mkdir(exist_ok=True)
            (root / path).write_bytes(data)

        position = start
        chosen = paths if stale else (txt,)
        def authority(access):
            if access.at != position:
                return None
            if access.operation in ("history.capture", "history.verify"):
                allowed = access.paths in (first.paths, paths)
            elif access.operation in ("history.preview", "history.restore"):
                allowed = access.paths == chosen and position == end
            else:
                return None
            return Grant(access, allowed, "simulation", t + timedelta(hours=1), "sandbox")

        store = LocalStore(tree, root.parent / "captures locales")
        history = History(tree, store, authority, lambda: t)
        a = history.capture(first)
        assert a.success and a.complete and history.verify(a.checkpoint).covered == paths
        for path, data in final.items():
            (root / path).write_bytes(data)
        position = end
        b = history.capture(replace(first, identity="b", at=end, before=a.checkpoint))
        assert b.success and b.complete and history.verify(b.checkpoint).covered == paths
        plan = history.preview(b.checkpoint, chosen)
        assert plan.paths == chosen and all(c.effect == "replace" for c in plan.changes)
        answer = Confirmation(plan, chosen)
        expected = initial | final
        if stale:
            expected[binary] = b"human again\x00\r\n"
            (root / binary).write_bytes(expected[binary])
            try:
                history.restore(plan, answer)
            except HistoryError as error:
                assert str(error) == "stale_plan"
            else:
                raise AssertionError("Une confirmation périmée a été acceptée")
        else:
            result = history.restore(plan, answer)
            assert result.applied == (txt,) and result.reason is None
            expected[txt] = b"human edit\n"
        assert {p: (root / p).read_bytes() for p in initial} == expected
        print("refus" if stale else "restauration", repr(expected[txt]), repr(expected[binary]))

run(True)
run(False)
PY
```

Sortie attendue après vérification des quatre fichiers de chaque copie

```text
refus b'agent edit\n' b'human again\x00\r\n'
restauration b'human edit\n' b'\x00\xfe\r\n'
```

## Décisions et effets

Le [modèle](../../src/orkyna/history/model.py) sépare la position observée
(`repository`, `worktree`, `branch`, `revision`) du nom du dossier. L'autorité
injectée doit contrôler cette position indépendamment des affirmations de
l'appelant, les protections de branche, le mandat et l'effet précis. Elle reçoit
un `Access` avec la position, les chemins, la demande ou le point et, le cas
échéant, l'identifiant du plan. Elle renvoie une décision `Grant` sur cet accès
exact. Seul `allowed=True` avec un mandat nommé et une échéance strictement
future est accepté. Le mode par défaut `mentor` exclut toute mutation.
Le mode `sandbox` doit être explicitement demandé pour les deux écritures.

| Appel | Décision nécessaire | Effets |
| --- | --- | --- |
| `list(at)` | `history.list` | Liste les points à cette position exacte. Un magasin absent donne `()`. |
| `verify(point, paths)` | `history.verify` | Relit et contrôle le point, son origine éventuelle et la couverture. Par défaut, vérifie tous les chemins obligatoires. |
| `compare(after)` | `history.compare` | Compare les deux captures liées. Signale `added`, `missing`, `modified`, `unchanged`, `omitted` ou `renamed`. |
| `capture(request)` | `history.capture` | Lit les sources retenues et peut initialiser puis écrire le seul stockage dédié. |
| `preview(after, paths)` | `history.preview` | Relit les deux points et les cibles. Produit un plan en mémoire sans contenu brut. |
| `restore(plan, confirmation)` | `history.restore` | Revérifie le plan sous verrou, consomme la confirmation et applique les seuls effets approuvés. |
| `reconcile(plan)` | `history.reconcile` | Relit les points et les cibles pour classifier le résultat sans rejouer d'écriture. |

Les lectures n'initialisent, ne verrouillent et ne réparent rien. Les
dépendances injectées doivent respecter le même contrat. Une erreur de droit
lève `PermissionError`. La comparaison ne permet aucune capture. Une lecture
[F03](reading.md), même complète, avec `kind_confirmed` vrai et
`missing_for_write` vide, n'accorde aucun droit History. Les permissions du
[triage](v1.md), la mission, les profils et l'index Git restent inchangés.

## Sélection, couverture et publication

- Une `Request` nomme explicitement les chemins obligatoires et facultatifs.
  Les exclusions font partie de la sélection et sont signalées individuellement.
  Seul le fichier final peut être absent, avec son parent existant et l'absence
  déclarée dans `absent` pour cette phase. Un fichier vide occupe zéro octet
  mais possède un état distinct. Un défaut de lecture donne `unreadable`.
- Une capture finale reprend le point initial dans `before`, garde le dépôt,
  le worktree, la branche, les sélections et exclusions, et précise sa propre
  référence. L'autorité de recette atteste que les différences entre ces deux
  points proviennent de la simulation. Une intervention non attribuable pendant
  cet intervalle doit empêcher l'autorisation de la capture finale.
- `Result.success` signale le succès et `complete` la couverture obligatoire
  effectivement vérifiée. `covered` liste les chemins obligatoires publiés.
  `omissions` indique chaque chemin écarté et son motif. Le cache exclu reste
  hors du contenu. Un chemin obligatoire exclu ou illisible bloque la publication
  entière. Dans ce cas `covered` reste vide, `reason` explique le refus et
  `uncovered` énumère les chemins obligatoires sans garantie. Le champ `risk`
  indique `block_intervention` sans point initial vérifié. En cas d'échec final
  (`rollback_unverified`), les changements et le dernier point valide restent en place.
  Aucun retour automatique n'est disponible.
- `Limits(file, capture, total)` fixe trois plafonds inclusifs en octets.
  On compte les octets bruts de chaque fichier, leur somme pour la capture et
  la somme de toutes les captures publiées dans ce magasin, sans déduplication.
  Les absences, omissions, en-têtes, verrous, reçus et temporaires ne comptent
  pas. Les dépassements `file_limit`, `capture_limit` et `total_limit` bloquent
  la capture sans éviction. L'autorité doit valider ces valeurs. Ce calcul
  n'estime ni la place physique libre ni le coût mémoire.
- Le [format local v1](../../src/orkyna/history/format.py) contient une empreinte
  SHA-256, un manifeste JSON canonique et les octets concaténés dans l'ordre des
  entrées. Le manifeste enregistre la demande, la phase, le lien initial, une
  identité de l'arbre jetable, l'instant UTC, la couverture, les omissions et
  pour chaque fichier son chemin, son identité observée, son état absent ou sa
  taille, son mode et son empreinte. La relecture reconstruit ces champs et
  compare la preuve au point attendu. Une version inconnue, une incohérence,
  une sélection élargie ou une altération bloque l'utilisation. Les empreintes
  détectent une dérive. Elles ne constituent ni signature ni chiffrement.
- Le [magasin local](../../src/orkyna/history/local.py) sérialise les mutations
  par `flock` sur POSIX ou verrou d'octet Windows. Le premier accès en capture
  peut créer le répertoire et `.lock`. Sous verrou, il contrôle l'unicité de
  la demande par dépôt et worktree et le quota restant. Il prépare un objet
  privé, le synchronise, le relit, revérifie les sources et publie par renommage.
  Les objets en attente restent invisibles. Aucun balayage ne les efface.
- Après une interruption, le service cherche le point publié avant de conclure.
  Une répétition exacte retrouve le point initial. Une demande différente ou
  des sources différentes nécessitent un nouvel identifiant et une décision
  fraîche. En cas de doute sur le stockage, suspendre toute mutation et relire
  le point. Une publication par fichier ne garantit pas la durabilité après
  perte d'alimentation.

## Restauration et limites

Le plan lie un identifiant neuf, le mandat, les deux preuves, la position
finale et les chemins ordonnés. Il expose les états courant et visé, avec les
effets `keep`, `replace`, `create`, `delete` ou `conflict`. Le contenu, le mode
et les identités observées doivent correspondre à la capture de fin. Un fichier
inconnu, remplacé ou modifié depuis cette capture ne peut être écrasé.
Les renommages doivent être déclarés dans `renames=((source, destination),)`
et démontrés par les états de présence et l'égalité des contenus et modes.
Aucun rapprochement par ressemblance. Les deux chemins sont requis ensemble.
Les créations précèdent les suppressions.

Une `Confirmation` doit provenir d'une entrée explicite, sur le plan entier
et la sélection exacte. Le service recontrôle la position et le mandat sous
verrou et recalcule toutes les propositions avant la première écriture. Un
plan périmé ou en conflit lève `HistoryError`. Le reçu à création exclusive
empêche le rejeu, même après réouverture du magasin. Chaque cible est encore
contrôlée avant l'effet. Un remplacement utilise un temporaire du même dossier.
Une création refuse une destination occupée. Après une panne, `Outcome`
distingue `applied`, `intact` et `uncertain` par relecture. `reason` signale
une interruption ou un résultat incomplet. Conserver le plan pour une
réconciliation, examiner les écarts et demander un nouveau plan limité aux
chemins encore attribuables. Aucune atomicité globale entre fichiers.

Les chemins sont relatifs, sans ambiguïté de casse, de séparateur ou de
composants. Les liens, points de réanalyse, fichiers à liens physiques multiples,
répertoires cibles, fichiers spéciaux et modes spéciaux sont refusés. Aucun
parcours récursif, création de parent, déplacement de dossier ou fusion.
Les octets et les fins de ligne restent intacts. Les neuf bits de permission
POSIX ordinaires sont conservés. Sous Windows, seuls les fichiers ordinaires
inscriptibles sont pris en charge. Propriétaire, ACL, attributs étendus et
dates ne sont pas restaurés. Les contrôles d'identité et d'horodatage sont
conservateurs. Le verrou coordonne les utilisateurs du même magasin. Un
programme externe peut encore intervenir entre un contrôle et l'appel
système suivant.

## Vérification et compatibilité

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_history*.py' -v
```

La [recette](../../tests/test_history.py) borne les écritures aux copies
jetables et détecte aussi les écritures transitoires interdites.
Pour réutiliser le [contrat de stockage](../../tests/test_history_store.py),
combiner `HistoryStoreContract` et `HistoryCase` dans cet ordre. Fournir
`make_store(tree, location)` qui ouvre le même espace jetable. Le magasin
de référence écrit le premier point, le candidat le relit et écrit le
second, puis la référence vérifie le nouveau point et son lien au premier.
Aujourd'hui les deux côtés utilisent `LocalStore` v1. Seule la réouverture
pendant la vie de la copie temporaire est exercée. L'autorité réelle, la
lecture qualifiée, un autre adaptateur, les anciens formats, les clients
et une reprise après redémarrage restent à valider avant tout usage réel.
Une mise à niveau ou un retour de version ne déclenche aucune restauration.
