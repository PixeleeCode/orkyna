# Orkyna Map · F09

Une carte locale aide à choisir les sources à lire avant de modifier un
symbole. Chaque consultation utilise un instantané existant. L’absence de
résultat laisse ouverte la possibilité d’un impact, en particulier si la
couverture est partielle. Aucune commande ne lance le projet, Git ou un test.

## Essayer la carte

Voir la [recette pour un dossier existant](../../README.md#cartographier-un-dossier-existant).
Pour reproduire exactement la boutique depuis les sources, en shell POSIX,
utiliser un dossier temporaire privé et la [fabrique unique](../../tests/codemap_fixture.py).

```sh
export PYTHONPATH="$PWD/src:$PWD/tests" PYTHONDONTWRITEBYTECODE=1
essai="$(mktemp -d)" || exit 1
export projet="$essai/Boutique démo" index="$essai/carte.json"
python3 -B -c 'from pathlib import Path; import os, codemap_fixture as f; f.boutique(Path(os.environ["projet"]))'
carte_orkyna() {
  action="$1"
  shift
  python3 -B -m orkyna map "$action" --project boutique --root "$projet" --index "$index" "$@"
}
symbole=boutique.prix.Tarif.valider
carte_orkyna build --write-index --json
carte_orkyna status --verify --json
carte_orkyna find --symbol valider --json
carte_orkyna impact --symbol "$symbole" --depth 3 --limit 10 --verify --json
carte_orkyna workset --symbol "$symbole" --depth 3 --limit 2 --verify --json
carte_orkyna update --write-index --json
```

Un agent peut en tirer la réponse suivante.

> Ouvrir `boutique/prix.py:3`. Le nom `Prix` importé dans `boutique/devis.py:1`
> relie l’appel de la ligne 4 à cette méthode. Examiner ensuite
> `boutique/commande.py:4`. Avec trois fichiers liés, on retrouve aussi
> `tests/test_commande.py:4`. Le test reste à vérifier. L’appel par `getattr`
> de `boutique/dynamique.py:2` est indéterminé et le fichier Vue est inventorié
> sans analyse sémantique.

## Surface et résultats

Les six commandes exigent `--project` (identifiant déclaré), `--root`
(dossier existant) et `--index` (fichier JSON dédié, hors racine).
`--json` rend un seul objet sur stdout. Sans ce drapeau, la CLI résume
l’opération. `--exclude NOM`, répétable, restreint la portée par nom de
composant entier, sans distinction de casse. `--exclude .git` désactive
aussi l’observation des références. Utiliser les mêmes exclusions
pour les lectures et la construction.

| Opération | Résultat et paramètres |
| --- | --- |
| `build` | `--write-index` confirme la création exclusive. `results.changes` compte les ajouts, modifications et suppressions. |
| `update` | Même confirmation, index existant requis. `published=false` indique qu’il n’y a pas eu de remplacement. |
| `status` | Inventaire trié et borné de fichiers avec taille, module et état, compteurs des exclusions par raison. |
| `find` | `--symbol` accepte le dernier nom exact, le nom qualifié ou l’identifiant. `matches` et `total` donnent les candidats, y compris les homonymes. |
| `impact` | `--symbol` doit être unique. `definition`, relations `incoming` et `outgoing`, puis `callers` avec distance, sites de preuve et indication `test`. |
| `workset` | Même parcours. `files` contient un exemplaire par fichier lié, avec symbole, distance, raison et preuve. La définition reste séparée et son fichier ne consomme aucune place. |

Les quatre lectures proposent `--verify` et `--limit` (1 à 100, défaut 10).
La limite s’applique à chaque liste de résultats. Pour `impact` et `workset`,
`--depth` borne les distances (1 à 20, défaut 3) et `--budget` les arêtes
d’appel examinées (1 à 50 000, défaut 1 000). Le parcours en largeur part
de la définition et remonte les appels, une seule visite par symbole.
À distance égale, tri par chemin, ligne et identifiant. Chaque preuve
énumère les sites du plus proche au plus éloigné, en conservant la direction
appelant → appelé. Une limite de profondeur ou de budget laisse `total=null`.
La réduction de la liste à afficher conserve un total déjà calculé.

Le champ `schema_version` vaut `orkyna.map.response/1`. Les quatre axes
suivants se lisent séparément.

* `allowed` donne la décision sur la demande. `operation`, `reason` et `code`
  indiquent son résultat. Un refus ne révèle aucune portée de l’index.
* `freshness` vaut `unchecked` sur lecture rapide, `fresh` après contrôle,
  `stale` si l’observation diverge ou `unknown` sans observation exploitable.
  Une carte périmée ne fournit pas de résultats de graphe.
* `coverage.partial` concerne les fichiers inspectés. `inspected` est la
  somme de `analyzed` (extraction réussie), `unsupported` (aucun extracteur),
  `ignored` (trop gros ou octet nul) et `errors` (échec d’extraction).
  `excluded` compte à part chaque entrée écartée, un dossier écarté comptant
  une fois sans en visiter les enfants. Même avec tous les fichiers analysés,
  certaines cibles restent inconnues.
* `truncated` indique au moins une liste écourtée ou un parcours borné.
  `limits` détaille `limit`, `relations`, `depth`, `budget` ou `uncertain`.
  `uncertain` échantillonne au plus cinq sites sans cible dans le projet.
  Ces sites ne sont pas attribués au symbole interrogé.

Les exemples ci-dessous sont des extraits de réponses. La première montre
le site de la première preuve de `impact`. La seconde vient de
`map update --mode mentor --write-index` avec la même portée.

```json
{
  "schema_version": "orkyna.map.response/1", "operation": "impact",
  "code": 0, "allowed": true, "reason": "ok", "freshness": "fresh",
  "coverage": {"inspected":9,"analyzed":8,"unsupported":1,"ignored":0,"errors":0,"excluded":1,"partial":true},
  "truncated": false,
  "results": {"callers": [{"distance":1,"test":false,"proof":[
    {"kind":"call","source":"boutique/devis.py#3:0","target":"boutique/prix.py#3:4",
     "path":"boutique/devis.py","line":4,"column":11,"expression":"Prix.valider",
     "import_line":1,"method":"import","certainty":"inferred"}
  ]}]}
}
```

```json
{
  "schema_version":"orkyna.map.response/1","operation":"update","code":2,
  "allowed":false,"reason":"mode_denied","scope":null,"freshness":"unknown",
  "coverage":null,"truncated":false,"limits":[],"uncertain":[],"metrics":{},"results":{}
}
```

| Code | Sens et motifs usuels |
| --- | --- |
| 0 | `ok`, y compris `find` sans résultat et une couverture partielle. |
| 1 | Carte indisponible ou inutilisable (`index_missing`, `invalid_index`, `rebuild_required`, `stale`), cible `ambiguous` ou `not_found`, conflit (`index_busy`, `index_changed`, `sources_changed`, `file_changed`) ou `io_error`. |
| 2 | Refus de mandat, confirmation manquante, effets inconnus, portée incompatible, arguments invalides, destination occupée ou dangereuse, dépassement d’une borne de stockage ou d’inventaire. |

## API et mandat

```python
from pathlib import Path
from orkyna.codemap import Access, CodeMapReader, LocalReader, Scope, suggest

scope = Scope("boutique", Path("boutique").absolute(), Path("boutique.map.json").absolute())
reader = LocalReader(Access(scope, frozenset({"read", "verify"}), mode="mentor"))

def preparer_lecture(carte: CodeMapReader, nom: str):
    choix = suggest(carte, nom)
    if choix["code"]:
        return {"lecture_directe_si_autorisée": True, "motif": choix["reason"]}
    return choix

print(preparer_lecture(reader, "boutique.prix.Tarif.valider"))
```

Le rôle ne reçoit qu’un `CodeMapReader`. `reader.query("impact", symbol=...,
verify=True)` vérifie aussi les sources. `reader.freeze()` crée un
`MemoryReader` sur un exemplaire validé, sans dépendance au fichier pour
les requêtes rapides. Il peut aussi être créé sur les octets d’un index avec
`MemoryReader(access, raw)`. La portée est contrôlée à l’ouverture.
`hypothesis(gauche, origine, droite, destination)` exige les deux mandats
avant toute lecture et renvoie deux provenances distinctes. Cette hypothèse
déclarée ne modifie aucun graphe.

L’hôte fournit `Access` pour la portée exacte, y compris la destination.
L’API attend des `Path` absolus. La CLI accepte aussi les chemins relatifs.
Par défaut, seul `read` est accordé en mode Mentor. Ajouter `verify` pour
l’inventaire, `build` pour créer et `update` pour actualiser. Construire
exige `verify`, actualiser exige aussi `read`. Un constructeur local
s’obtient séparément avec `LocalBuilder(access)` et
`write("build", write_index=True)` en mode `local`. `denied` prévaut sur
`grants`. Si le rappel `permit(scope, opération)` est fourni, seul `True`
autorise la demande. L’hôte peut ainsi révoquer une autorisation, y compris
pour la carte en mémoire. Les effets doivent être déclarés exactement.
Un adaptateur qui rafraîchit un cache ne convient pas à la lecture stricte.

La CLI autonome suppose le mode `local` et les droits locaux de l’utilisateur.
Elle ne connaît pas les permissions d’une application englobante. Utiliser
l’API pour les imposer. `--write-index` confirme seulement l’opération sur
l’index choisi. `--mode mentor` interdit les deux écritures. Aucun export sur
disque n’est proposé. Utiliser `python -B` ou `PYTHONDONTWRITEBYTECODE=1` pour
éviter le bytecode de l’interpréteur. Les adaptateurs doivent être dignes de
confiance. Ce contrôle interne ne remplace pas l’isolation du système.

La lecture directe de repli exige sa propre autorisation. Aucune proposition
de Map n’autorise un changement de code, un test, un accès réseau, un
contournement des validations ou une écriture dans History ou Memory.

## Instantané et fraîcheur

Le [format JSON](../../src/orkyna/codemap/format.py) UTF-8 canonique porte
`version="orkyna.map.index/1"`, `built_at` en UTC, `extractors` par extension,
`scope`, `files` triés, `excluded`, `exclusions` et `checksum` SHA-256 du document
sans ce dernier champ. Chaque fichier porte `path` relatif avec séparateurs
`/`, `size`, `digest` SHA-256 ou `null` au-delà du plafond de lecture, `state`,
`module`, `symbols` et `sites`. On valide les types, les chemins autorisés,
les références internes, l’identité, les versions et l’intégrité avant
d’utiliser les faits. L’empreinte détecte des altérations accidentelles.
Elle n’authentifie pas l’auteur. Conserver l’index dans un parent privé de
confiance, les chemins relatifs et identifiants de code peuvent être sensibles.
Aucun corps de source, littéral, commentaire ou contenu de ticket n’est copié.

`scope.declared` associe le nom fourni, la politique `rules`, les restrictions
`exclude` et la racine attendue `root_id`. L’identité du worktree est calculée
localement à partir du chemin normalisé et de l’identité physique du répertoire.
Le chemin absolu ne sort pas. L’observateur par défaut relève `repository`
sur le dossier `.git` de la racine, `branch` et `revision` à partir de `HEAD`,
d’une référence locale ou de `packed-refs`. `null` signifie inconnu. Il ne
remonte pas vers un dépôt parent et ne suit pas les fichiers `gitdir` hors
portée. Deux worktrees liés gardent donc des identités distinctes. Un hôte
peut injecter le même `observer(root)` de confiance aux deux ports pour
préciser le dépôt commun et fournir ses trois valeurs. Aucun appel à Git.

Le [filtrage local](../../src/orkyna/codemap/files.py) écarte notamment
`.git` hors observation des références, profils et métadonnées de clients,
`vendor`, `node_modules`, environnements usuels, caches, artefacts de
construction, binaires reconnus par extension et noms sensibles tels que
`.env*`, `credentials.json`, `*.pem`. Les octets nuls des autres fichiers
sont détectés à la lecture. Cette politique par nom ne reconnaît pas tous
les secrets. Ajouter des exclusions ou restreindre la racine avant l’analyse.
Aucun chemin réseau explicite, composant ambigu, lien symbolique, jonction,
fichier à plusieurs liens physiques ou fichier spécial n’est admis parmi
les entrées à ouvrir. Prévoir un système de fichiers local de confiance.

| Borne du pilote | Comportement |
| --- | --- |
| 10 000 entrées, 32 niveaux de sous-dossiers, 32 Mio lus par passe | Arrêt sans publication au dépassement. |
| 512 Kio par source | Au-delà, seule la taille est observée. Le contenu exclu de la lecture peut changer à taille constante sans être détecté. |
| 25 000 nœuds syntaxiques et noms de 1 024 caractères par symbole ou site Python | L’échec reste local au fichier. |
| 16 Mio par index | Refus avant lecture d’un index trop gros ou avant publication. |

`--verify` réinventorie et hache les entrées lisibles même si la taille,
la date et HEAD sont identiques. La comparaison porte aussi sur les
références observées et les compteurs d’exclusions. Une erreur de lecture
interrompt l’opération. `update` réutilise les faits de chemin, taille et
empreinte inchangés. Un renommage est une suppression et un ajout. Une
source devenue invalide perd ses anciens sites. Toutes les cibles sont
résolues de nouveau en mémoire, y compris pour les imports inchangés.
L’index ne stocke pas de graphe résolu. `metrics` compte `read`, `bytes`,
`hashed` pour les lectures de sources, `analyzed` pour les appels réels
à l’extracteur, `reused` pour les extractions réutilisées, puis `symbols`,
`relations` et `unresolved` pour la résolution globale.

Une publication relit les sources une seconde fois. Un état inchangé ne
crée ni verrou ni temporaire et conserve sa date. Pour publier, le
[stockage](../../src/orkyna/codemap/storage.py) réserve un verrou exclusif
voisin, prépare un fichier unique, le synchronise et recontrôle le mandat,
les sources, l’identité, la destination et la version de départ. La création
refuse une collision, l’actualisation remplace atomiquement le fichier.
Les lecteurs ne prennent aucun verrou. Deux constructeurs coopératifs ne
peuvent pas publier une modification sur un état périmé. Il reste une fenêtre
de changement externe après le dernier contrôle. Un arrêt brutal peut
laisser un verrou, sans récupération automatique. Ne pas supprimer un verrou
ou un temporaire d’origine incertaine. En cas d’index illisible, incompatible
ou de règles différentes, construire explicitement ailleurs. Pour désactiver
Map, ne plus fournir le lecteur et ne plus appeler `map`. Après arrêt des
constructeurs, retirer seulement son propre index identifié.

## Interpréter le graphe

L’[extracteur](../../src/orkyna/codemap/python.py) utilise `ast.parse` sur
du Python UTF-8. Les modules suivent l’arborescence depuis la racine choisie.
`__init__.py` représente son package. Les chemins non importables ont un
nom synthétique. Un symbole indique `kind`, `name` qualifié, `path`, `line`
et `end` inclusives à partir de 1, `parent`, `test` et un `id` local au
worktree et à l’instantané, par exemple `boutique/prix.py#3:4`. La colonne
est l’offset UTF-8 de l’AST à partir de 0. Un identifiant ne suit pas une
déclaration déplacée.

| Relation | Origine → destination |
| --- | --- |
| `definition` | Conteneur → déclaration observée. |
| `import` | Portée des instructions → module ou symbole importé. |
| `reference` | Portée d’utilisation → nom employé hors appel. |
| `call` | Appelant → cible déduite si elle est unique. |
| `test` | Test candidat → cible d’un appel direct. Les fichiers `test_*.py` et `*_test.py` et fonctions ou méthodes commençant par `test` sont reconnus par convention. |

Un site enregistre l’origine `source`, la position, le nom syntaxique
`expression` si disponible, `method`, `import_line` si applicable et une
piste de résolution `lookup`. Le [résolveur](../../src/orkyna/codemap/graph.py)
produit `target` et `certainty`. `observed` décrit une déclaration,
`inferred` une cible déduite d’un import ou d’une liaison lexicale,
`unknown` une cible `null`. Seuls les appels à cible unique alimentent
la remontée. Importer une classe ne constitue pas un appel à ses méthodes.

Les paramètres, réaffectations, imports conditionnels ou génériques et
certaines portées imbriquées peuvent masquer une liaison. Le traitement
est conservateur. L’ordre réel d’exécution, les effets de décorateurs,
l’héritage, la mutation d’objets, les types, les chemins d’import configurés
et les accès dynamiques ne sont pas simulés. Des liens peuvent manquer ou
être inexacts. Les fichiers sans extracteur ne donnent aucune conclusion
sémantique. Pour un autre format, fournir un `Extractor` versionné par
extension à `LocalBuilder` et les `versions` correspondantes aux lecteurs.
Il doit émettre le même contrat de faits localisés, sans exécuter le projet,
puis passer les tests de résolution, de droits et de distribution. Un outil
tiers qui écrit à la consultation doit être réservé à une construction
autorisée ou exposer un instantané strictement lisible.

## Reproduire les mesures

```sh
PYTHONPATH=src python3 -B tools/measure_codemap.py
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_codemap*.py' -v
```

Le [script](../../tools/measure_codemap.py) mesure une passe par opération
dans le même processus, sur la boutique seule puis avec 250 modules de calcul
indépendants. La référence directe réinventorie, hache, extrait toutes les
sources admissibles et applique le même résolveur et la même requête `impact`,
sans lire ni publier d’index. On compare donc le coût de la réutilisation des
faits. Cette référence ne mesure ni une recherche textuelle ni un analyseur
indépendant. Après la permutation de l’import, la question vise `port`.

`reads` et `bytes_read` comptent les ouvertures de fichiers lues et les
octets retournés par les flux du pilote, index et relectures des temporaires
compris. Les métadonnées, répertoires et écritures ne sont pas comptés.
`source_reads` isole les lectures de l’inventaire. `response_bytes` mesure
l’objet JSON compact UTF-8 sans saut de ligne. `ms` mesure le temps écoulé
de l’API sans démarrage de Python ni impression. Le score compare les paires
appelant-cible des preuves aux trois liens attendus de la fabrique. Il
n’évalue pas l’ensemble des projets Python. Le cache du système, le matériel
et l’ordre des essais influencent la durée. Aucun seuil de CI ni gain de
jetons, coût ou productivité n’en découle.

### Observation locale sous Windows avec Python 3.12.14

Une exécution, durées en millisecondes et tailles en octets. La colonne
« résolution » isole la construction du graphe en mémoire dans la durée
totale. On résout 18 relations pour la boutique et 268 avec les 250 modules.
Les requêtes directes et indexées retrouvent toutes les trois paires
attendues, sans omission ni fausse attribution, avant et après le changement.
Les écritures ne sont pas des requêtes d’impact et ne reçoivent pas de score.

| Jeu | Opération | Ouvertures | Octets lus | Analysés | Index | Durée | Résolution | Réponse |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Boutique | Directe | 9 | 608 | 8 | — | 37,41 | 0,04 | 3 984 |
| Boutique | Construction | 19 | 7 530 | 8 | 6 314 | 60,91 | 0,04 | 1 466 |
| Boutique | Impact rapide | 1 | 6 314 | 0 | 6 314 | 6,49 | 0,03 | 4 016 |
| Boutique | Impact vérifié | 10 | 6 922 | 0 | 6 314 | 24,94 | 0,04 | 4 014 |
| Boutique | Actualisation | 21 | 20 158 | 1 | 6 314 | 69,70 | 0,05 | 1 467 |
| +250 | Directe | 259 | 9 888 | 258 | — | 633,30 | 0,40 | 3 997 |
| +250 | Construction | 519 | 153 490 | 258 | 133 714 | 594,37 | 0,53 | 1 479 |
| +250 | Impact rapide | 1 | 133 714 | 0 | 133 714 | 13,36 | 0,34 | 4 022 |
| +250 | Impact vérifié | 260 | 143 602 | 0 | 133 714 | 281,42 | 0,50 | 4 025 |
| +250 | Actualisation | 521 | 420 918 | 1 | 133 714 | 607,98 | 0,68 | 1 478 |

Sur ces sources très courtes, le JSON exige davantage d’octets que les
sources elles-mêmes. La requête rapide évite de les rouvrir et de les
analyser, au prix d’une fraîcheur non vérifiée. Le contrôle réintroduit une
lecture de chaque source. L’actualisation réutilise 7 ou 257 extractions
et paie les deux passes d’inventaire ainsi que les contrôles de publication.
