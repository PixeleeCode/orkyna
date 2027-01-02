# Orkyna Map · F09, F10 et F17

Une carte locale aide à choisir les sources à lire avant de modifier un
symbole. Chaque consultation utilise un instantané existant. L’absence de
résultat laisse ouverte la possibilité d’un impact, en particulier si la
couverture est partielle. Aucune commande ne lance le projet, Git ou un test.
Les sections F09 décrivent la configuration Python par défaut. La
[configuration web](#parcours-web-f10) ajoute ses propres formats et relations.
La [carte générique](#carte-générique-f17) accepte tout suffixe.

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

Par défaut, le champ `schema_version` vaut `orkyna.map.response/1`. Les quatre axes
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

## Parcours web F10

Les six opérations acceptent `--extractors web` pour activer Python, PHP,
JavaScript, TypeScript et Vue ensemble. L’extra [documenté avec ses
licences](../provenance.md#f10--cartographie-web) est requis pour les deux
opérations d’écriture. Les imports de grammaires viennent après le contrôle
du mandat et de la confirmation. Une bibliothèque absente donne
`web_unavailable`, une version ou une interface incompatible donne
`web_incompatible` (code 1, aucune publication). Choisir un environnement
isolé en dehors de la racine analysée. Aucun chargement de code du projet,
de Composer, du compilateur Vue ou d’un outil JS. Les consultations fonctionnent
sans les cinq paquets, y compris avec `--verify`.

### Rejouer la boutique

Depuis les sources avec les bibliothèques installées, en shell POSIX,
garder le dossier temporaire hors de la boutique.

```sh
export PYTHONPATH="$PWD/src:$PWD/tests" PYTHONDONTWRITEBYTECODE=1
export work="$(mktemp -d)"
python3 -B -c 'from pathlib import Path; import os; from codemap_web_fixture import boutique; boutique(Path(os.environ["work"]) / "Boutique web")'
carte_web() {
  op="$1"
  shift
  python3 -B -m orkyna map "$op" --project boutique --root "$work/Boutique web" \
    --index "$work/web.json" --extractors web --json "$@"
}
cible='App\Facturation\Tarif::total'
carte_web build --write-index
carte_web status --mode mentor --verify
carte_web find --symbol total
carte_web impact --symbol "$cible" --depth 8 --verify
carte_web impact --symbol "$cible" --include-related --depth 8 --verify
carte_web impact --symbol Devis --include-related --depth 8 --verify
carte_web workset --symbol "$cible" --include-related --depth 8 --limit 2 --mode mentor
carte_web update --write-index
```

Le même lecteur peut être utilisé depuis Python. Ici, `work` est le
répertoire de l’exemple précédent.

```python
import os
from pathlib import Path
from orkyna.codemap import Access, Scope, LocalBuilder, LocalReader

work = Path(os.environ["work"]).resolve()
scope = Scope("boutique", work / "Boutique web", work / "web.json")
access = Access(scope, frozenset({"read", "verify"}))
reader = LocalReader(access, extractors="web")
result = reader.freeze().query("impact", symbol=r"App\Facturation\Tarif::total",
                               depth=8, include_related=True, verify=True)
print(result["results"]["related"])
```

Pour construire en Python, utiliser `LocalBuilder(access, extractors="web")`
avec un mandat local accordant `verify` et `build`, puis
`write("build", write_index=True)` sur une destination neuve. Pour actualiser,
accorder `read`, `verify`, `update`. Les lecteurs locaux et mémoire emploient
le même registre. `suggest` reste en lecture simple. Entre deux dépôts,
`hypothesis` exige deux lecteurs autorisés avant toute lecture et laisse
les cartes séparées. Aucun rapprochement HTTP ne traverse les portées.

### Lire la preuve

| Distance depuis la méthode | Fichier et ligne du site | Interprétation |
| --- | --- | --- |
| 0 | `backend/Facturation/Tarif.php:4` | Définition PHP distincte de `App\Port\Tarif::total` et `temoin.total` |
| 1 | `backend/DevisController.php:9` | `Prix::total` dans `lire`, alias importé ligne 3. Seul appelant PHP sur ce jeu. |
| 2 | `front/http.js:2` et `backend/DevisController.php:7` | `fetch` et attribut Symfony concordent sur `GET /api/total`. Hypothèse HTTP. |
| 3 | `front/devis.ts:4` | `lire` importé ligne 2 appelle la fonction JS `requete`. L’import de type ligne 1 reste distinct. |
| 4 | `front/Devis.vue:9` | `charger` appelle `chargerTotal`, importé ligne 7. |
| 5 | `front/Devis.vue:3` | Le clic est lié à `charger`. Aucune observation d’exécution. |

La boutique initiale ne contient aucun test. L’essai T28 ajoute un test
PHPUnit candidat. La liaison de `LignePrix` aux lignes 2 et 6 est visible
depuis `Devis` et reste indépendante du chemin vers la méthode.

`results.callers` conserve les appels résolus. Avec `--include-related`
sur `impact` ou `workset`, `results.related` contient les autres symboles
ou fichiers accessibles par les relations de code, de type, de template
ou de transport. Les imports, exports et définitions restent des preuves
directes, sans raccourci de parcours. Les deux sens sont explorés séparément
en largeur. `direction` décrit le parcours. Chaque arête de `proof` conserve
le sens source vers cible, son site, son éventuel alias et la chaîne `via`
des exports. Une arête `http` et tous les chemins qui la traversent ont
`certainty="hypothesis"`. Une réponse statique ne prouve ni le départ de
la requête ni son arrivée. Les appelants sont prioritaires dans le budget
commun. Pour `workset`, les fichiers des deux listes partagent la limite,
sans répéter le fichier de définition. `total` porte sur le parcours
d’appels. Vérifier `truncated` et `limits` avant toute conclusion.

### Contrat de données et limites

La carte web porte `orkyna.map.index/2` et ses réponses
`orkyna.map.response/2`. Le registre versionne extracteurs, bibliothèques,
résolution et options. Tout changement incompatible donne `rebuild_required`.
Créer explicitement une nouvelle carte ailleurs. Omettre `--extractors web`
et reprendre le chemin v1 pour revenir à Python seul, sans migration.
Les identifiants web dépendent du langage, fichier, nom, genre, parent et
site. Chercher par identifiant, nom court ou nom qualifié
(`front/devis.ts::chargerTotal`, `Devis::charger`). Les emplacements
comptent les lignes dès 1 et les colonnes en octets UTF-8 dès 0, dans
le fichier original. Les identifiants ne sont comparables que dans leur
portée et leur instantané.

| Surface | Cas pris en charge | Limites du pilote |
| --- | --- | --- |
| PHP | Pages mixtes, namespaces, fonctions, classes, propriétés, interfaces, traits, héritage, `use` et `use function`, alias, `new`, appels statiques, `$this`, paramètre concret ou service promu, inclusion littérale relative | Pas de conteneur, de choix d’implémentation, de dispatch magique ou de suivi général du flot. Imports groupés et réaffectations complexes hors couverture. |
| JS | `.js`, `.mjs`, `.cjs`, fonctions, flèches liées, classes, méthodes, masquage local, imports et exports ES, réexports explicites, `require` et `module.exports` simples | Pas de bundler, résolution de paquet, export étoile, chargement calculé ou exécution de code. |
| TS | `.ts`, interfaces, alias, enums, signatures, surcharges avec un corps, `implements`, `import type` et `export type` | Les déclarations `.d.ts` ne fournissent aucun appelant exécutable. Pas de TSX, d’inférence générale ou de compilation. |
| Vue 3 | `.vue`, template seul, scripts JS ou TS, script setup, double script de même langage, Options API simple, `components`, `methods`, `this`, props et événements simples, PascalCase et kebab-case, `v-for`, handlers et appels simples | Styles, commentaires et blocs personnalisés ignorés. Préprocesseurs, `src`, `:is`, fonctions de rendu et macros complexes hors couverture. |
| HTTP | `fetch` local et attribut Symfony `Route` importé ou qualifié, méthode et chemin uniques, préfixe de classe statique | Aucun hôte, paramètre, URL calculée, doublon compatible ou préfixe dynamique. Deux chemins publics de recette en clair. Les autres chemins admissibles sont comparés par empreinte et masqués dans les réponses. |

Les [résolveurs](../../src/orkyna/codemap/web_resolve.py) utilisent les
seules déclarations inventoriées. Un chemin JS relatif avec extension est
exact. Sans extension, essayer les six suffixes JS, TS, `.d.ts`, Vue et
les mêmes suffixes sur `index`. Toute pluralité reste ambiguë. Les seuls
réglages exploités sont deux fichiers JSON stricts à la racine, dans la
portée autorisée. `composer.json` peut départager des classes déjà observées
avec `autoload.psr-4` et des répertoires relatifs simples. Dans
`tsconfig.json`, seul `compilerOptions.paths` avec `"@/*": ["src/*"]`
ou une autre cible relative unique est exploité, avec `baseUrl` local
facultatif, sans `extends`. Aucun sens implicite de `@`. Le changement
d’un réglage ou d’une déclaration recalcule les liens des consommateurs
sans réextraire leurs octets inchangés.

Les bornes F09 restent actives. Par fichier web, au plus 25 000 nœuds
syntaxiques, 128 niveaux, 4 096 symboles et sites cumulés et 16 diagnostics.
Les expressions de template sont limitées à 2 048 octets. La résolution
d’exports borne la chaîne à 16 étapes (`resolution`). Les listes de résultats web ont un
budget cumulé de 1 Mio de JSON (`output`). Les limites locales, erreurs de
syntaxe et blocs non interprétés apparaissent dans `status`.
`coverage.by_language` distingue analyses complètes, partielles, ignorées,
sans extracteur et en erreur. `coverage.partials` compte les fichiers
partiels en plus des autres états. Un état `fresh` n’implique pas que
l’analyse est complète. Une erreur de syntaxe écarte les anciens faits.

Pour mesurer les quatre opérations sur une nouvelle copie de la boutique,
exécuter `PYTHONPATH=src python3 -B tools/measure_codemap_web.py`.
Les relations attendues correspondent aux cinq sites du tableau. La durée
inclut le chargement des bibliothèques au premier appel. Ces mesures
locales ne mesurent ni gain de temps humain ni économie de jetons.

## Carte générique F17

`--extractors generic` sélectionne `orkyna.map.index/3` et
`orkyna.map.response/3` sur les six opérations. L’index doit avoir sa
propre destination. [Reproduire l’atelier](../../README.md#explorer-un-format-inconnu)
avec le socle seul. Un agent peut alors répondre ainsi.

> Dans l’atelier vérifié, je trouve huit mentions de `QuoteRate` dans sept
> fichiers. La carte ne donne aucune définition. Je propose de lire sous
> mandat `rules/seuil.qzx:1` (colonne 7), `api/rates.go:2` et
> `engine/lib.rs:1`. La note contient deux mentions. Ces positions ne
> permettent ni de relier les appels ni de conclure sur l’impact.

### Explorer les capacités

`status` conserve la liste plate. `--directory .` ou `--directory rules`
renvoie les sous-dossiers immédiats (`directories`, objets avec `path`)
et fichiers directs (`files`), triés séparément. Le lecteur déduit les
parents des chemins indexés. Les dossiers vides et exclus restent inconnus.
Le paramètre ne déclenche aucune ouverture de dossier. Il accepte `.` ou
un chemin relatif normalisé avec `/`, 32 niveaux et 4 096 caractères au
maximum. Un nom valide absent donne `not_found`. Un chemin absolu,
ambigu, exclu ou contenant `..` donne `invalid_request` avant lecture.

`capabilities` suit cet ordre pour chaque chemin autorisé.

| Capacité | Ce qui a pu être traité | Limite |
| --- | --- | --- |
| `inventory` | Chemin et taille connus | `size_limit` au-delà de 512 Kio, `binary` pour un octet nul, `encoding` si l’UTF-8 strict échoue |
| `text` | Recherche autorisable dans un texte UTF-8 | `no_provider` ou `no_symbols` sans déclaration exploitable, langage inconnu (`null`) |
| `symbols` | Extraction spécialisée ou déclaration rapportée | `relations_unknown` pour un fournisseur de déclarations seul |
| `relations` | Résolution statique Python ou web applicable | Les appels dynamiques restent incertains et HTTP reste une hypothèse |

`provider` et `language` indiquent la provenance et la langue établie.
Un chemin ou un suffixe seul ne prouve aucune couche métier. Un fichier
à plusieurs langues rapportées conserve les langues sur ses déclarations
et `null` au niveau du fichier. Les extracteurs spécialisés sont prioritaires,
y compris en cas d’erreur. Le texte reste disponible après `analysis_error`.
Les faits partiels web portent `analysis_partial` et les diagnostics F10.

Le dénominateur est `coverage.inspected`, hors `excluded`. Il additionne
`analyzed`, `partials`, `errors`, `unsupported` et `ignored`.
`partial` est vrai dès qu’un fichier n’est pas entièrement analysé.
`text_files`, `symbol_files` et `relation_files` comptent les capacités
qui se recouvrent, y compris si aucun appel n’a été trouvé. `by_language`
est une liste de compteurs à champs fixes, limitée à 64 groupes (`languages`).
La langue est une valeur descriptive. La réponse générique est bornée
à 1 Mio et la projection [MCP](mcp.md#carte-générique-f17) à 256 Kio sur le fil.

### Rechercher un mot

`find --symbol QuoteRate` consulte les déclarations, sans ouvrir de
source. `--candidates --verify` sollicite aussi la recherche textuelle.
L’hôte doit accorder `read`, `verify` et `search`, même en mode Mentor.
Un seul mot littéral de 1 à 128 caractères correspondant à `\w+` Unicode
Python est admis. La casse et la forme Unicode sont conservées. Pas de
mot composé avec des points ou des tirets, ni d’opérateur ou de motif.
Les requêtes ordinaires acceptent toujours les identifiants et noms qualifiés.

Les limites de mots suivent `\w`. Commentaires, chaînes, déclarations et
notes comptent tous. `matches` et `total` concernent les symboles.
`candidates` contient exclusivement `path`, `line`, `column` et
`evidence="text"`. Tri par chemin puis position. La première ligne vaut
1, la première colonne 0. Un LF termine une ligne, y compris dans CRLF.
Un CR isolé ne commence pas de ligne. Les colonnes comptent les octets
UTF-8 d’origine. `--limit` s’applique séparément aux deux listes.
Le décompte des positions continue après la limite d’affichage
(`limits` contient `candidates`). `candidate_total` reste exact.
La recherche ne s’interrompt jamais pour fabriquer un total partiel.
Une passe hors plafond, révoquée ou périmée ne donne aucune position.

Lors d’une vérification, une seule passe fournit les empreintes et les
octets. Les positions sont calculées après contrôle de fraîcheur.
`stale` laisse `results={}`. Aucun texte, extrait ou dictionnaire de
mots n’est enregistré. Les noms des symboles et les faits spécialisés
restent dans l’index. Une recherche de texte n’ajoute aucune arête.

### Enrichir et relire

Exemple Python à exécuter dans le même environnement que l’atelier,
avec `PYTHONPATH` pointant sur `src` et `tests`. Le double de test reçoit
un chemin logique et les octets contrôlés. Il signale les deux définitions
prévues dans les données fictives.

```python
import os
from pathlib import Path
from codemap_generic_fixture import FixtureProvider
from orkyna.codemap import Access, LocalBuilder, LocalReader, Scope

root = Path(os.environ["projet"]).resolve()
scope = Scope("atelier", root, root.parent / "enriched.json", ("private",))
host = Access(scope, frozenset({"build", "verify", "provider"}), "local")
builder = LocalBuilder(host, extractors="generic", provider=FixtureProvider())
assert builder.write("build", write_index=True)["code"] == 0
mentor = Access(scope, frozenset({"read", "verify", "search"}))
reader = LocalReader(mentor, extractors="generic").freeze()
found = reader.query("find", symbol="QuoteRate", verify=True, candidates=True)
for match in found["results"]["matches"]:
    print(match["id"], match["path"], reader.query("impact", symbol=match["id"])["results"])
```

> Le fournisseur de test rapporte deux définitions homonymes dans
> `api/rates.go:2` et `engine/lib.rs:1`. Le nom seul est ambigu. Je propose
> de lire les deux sites avant de sélectionner un identifiant. Pour chacun,
> le graphe est inconnu. La liste vide des appelants ne permet pas
> d’écarter un impact.

`impact` et `workset` donnent `not_found` sans définition, `ambiguous`
avec plusieurs. Pour une déclaration externe sélectionnée, `definition`
reste disponible avec `relations_known=false`, `total=null`,
`limits=["relations_unknown"]` en l’absence d’autre limite et des listes
vides. `suggest` respecte ce résultat. `hypothesis` demande deux lectures
autorisées et exprime un rapprochement déclaré, sans modifier la carte.
`LocalReader`, `MemoryReader` et `freeze()` utilisent le même sélecteur.
Une lecture mémoire rapide reste sur l’instantané, une vérification utilise
la portée d’origine. Aucune de ces opérations ne confère de droit d’écriture.

Le port `SymbolProvider` expose `name`, `version` et un appel
`(path, data)` renvoyant des `Declaration(line, name, kind, language, ordinal=0)`.
Le fournisseur de confiance n’ouvre aucun fichier. Il doit changer sa
version si sa configuration influe sur les faits. Chaque nom simple (128
caractères maximum) doit apparaître comme mot sur la ligne annoncée.
`ordinal` sépare des surcharges au même site sans conserver de signature.
Les doublons identiques sont éliminés. Un lot vide ne prouve aucune prise
en charge. Les défaillances empêchent la publication de la passe entière.

### Fournisseurs facultatifs et retour

Pour les écritures seulement, `--with-web` réutilise F10 et ses versions
épinglées (`with_web=True` dans l’API). Sans cette option, les textes
hors Python sont disponibles pour le fournisseur optionnel. Les lecteurs
n’importent aucune grammaire. Dans l’atelier, pour une destination neuve
et un binaire vérifié par l’hôte, hors projet, on peut utiliser cette commande.

```sh
python3 -B -m orkyna map build --project atelier --root "$projet" \
  --index "$essai/ctags.json" --exclude private --extractors generic \
  --write-index --ctags-bin "$ORKYNA_F17_CTAGS"
```

`--ctags-bin` autorise explicitement le chemin absolu donné. L’API exige
ce même `Path` dans `Access(ctags_bin=...)` et `LocalBuilder(ctags_bin=...)`,
le droit `provider` et les droits d’écriture habituels. Le mandat inclut
l’effet supplémentaire `provider`. Mentor et MCP ne lancent aucun outil.
Un fournisseur Python injecté est du code de confiance de l’hôte, soumis
au même droit `provider`. Aucun programme n’est choisi sur le `PATH`.

L’adaptateur contrôle le fichier régulier et ses parents, refuse liens,
redirections et chemins internes. Deux sondes fixes vérifient les
[champs JSON et extras](https://docs.ctags.io/en/latest/man/ctags.1.html).
Un processus [interactif](https://docs.ctags.io/en/latest/interactive-mode.html)
annonce son identité et sa version. Il reçoit uniquement `generate-tags`
avec `filename` relatif, `size` en octets, LF puis le corps déjà lu.
`--options=NONE` vient en premier, sans shell, dans un répertoire
temporaire neutre avec environnement réduit. Les références sont
désactivées et filtrées. Un lot doit se terminer par `completed` pour
la commande en cours. Les champs libres, motifs et signatures sont écartés.
Un titre composé présent à la ligne annoncée, par exemple un titre
Markdown, ne devient pas un symbole simple. Un site incohérent invalide le lot.

Sous Windows, une sonde interactive distincte utilise deux petits messages
fictifs pour détecter la [traduction en mode texte de la bibliothèque C](https://learn.microsoft.com/fr-fr/cpp/c-runtime-library/file-translation-constants).
Dans ce mode, le transport échappe les CR de chaque CRLF sur le fil.
Le lecteur Ctags reçoit alors les octets d’origine, y compris les CRLF,
et `size` reste la longueur exacte du fichier. Un Ctrl-Z ou un CR isolé
en fin de fichier empêcherait une transmission fidèle sur ce flux.
Le constructeur renvoie alors `provider_incompatible` avant l’envoi du
fichier et conserve l’index précédent. Ces textes restent consultables
avec une carte de base. Une entrée binaire ne nécessite aucune adaptation.

Les limites sont 60 s au total, 5 s par échange, 64 Kio par ligne,
8 niveaux JSON, 4 Mio et 4 096 tags par fichier, 32 Mio en sortie par
processus. Sous Windows, un objet Job limite le groupe à un processus
et 512 Mio. Sur les systèmes avec `prlimit`, les plafonds incluent
512 Mio d’espace d’adressage et 60 s de CPU. Le processus est arrêté et
récupéré en cas d’incident.
L’hôte reste responsable de la confiance et de l’isolation du binaire.
Un outil absent, incompatible ou interrompu donne un motif `provider_*`,
sans sortie brute ni publication. Le transport simulé ne qualifie pas
une installation réelle.

Le manifeste `extractors` conserve les contrats de texte, d’analyse et
de déclaration ainsi que les versions actives, sans chemin de binaire.
`--verify` compare les sources sans exiger ces producteurs. Pour `update`,
reprendre les options de construction. Un fichier modifié est réanalysé,
un renommage retire puis ajoute, une suppression retire les anciens faits.
Les faits compatibles sont réutilisés et les relations recalculées. Un
changement de contrat ou de version demande `rebuild_required`. Pour retirer
un outil, construire explicitement ailleurs. Pour revenir à v1 ou v2,
reprendre l’index historique avec `--extractors python` ou `--extractors web`.
La somme de contrôle ne certifie pas le producteur.

### Vérifier Ctags réel

Fournir un exécutable local de confiance, compatible JSON et mode interactif,
avec Go et Rust. Le [test T120](../../tests/test_codemap_ctags.py) conserve
le fichier fictif CRLF pendant la construction, vérifie les deux homonymes,
une déclaration Rust après une ligne UTF-8 multioctet, la lecture sans
processus et la réutilisation à la mise à jour. La variable ci-dessous
est réservée au test. La CLI Map exige toujours l’option explicite.

```sh
export ORKYNA_F17_CTAGS="/chemin/absolu/vers/ctags"
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_codemap_ctags.py' -v
python3 -B tools/check_distribution.py --ctags-bin "$ORKYNA_F17_CTAGS" \
  --web-wheels "$PWD/wheels" --mcp-wheels "$PWD/wheels"
```

La commande de distribution suppose les [wheels locales et les extensions
installées](../../README.md#construire-et-contrôler-les-distributions). Le constructeur
combine Python, les grammaires PHP, JavaScript, TypeScript, HTML pour Vue
et Ctags. Le serveur avec MCP seul relit la carte, observe la péremption
puis l’actualisation, pour les révisions `2025-11-25` et `2026-07-28`.

Essai Windows x64 avec Python 3.11.9 et 3.12.14, SDK MCP 2.4.1 et
[Universal Ctags 6.1.0](https://github.com/universal-ctags/ctags-win32/releases/tag/v6.1.0).
L’archive `ctags-v6.1.0-clang-x64.zip` a été contrôlée avec le
[SHA-256 du manifeste WinGet](https://github.com/microsoft/winget-pkgs/blob/master/manifests/u/UniversalCtags/Ctags/6.1.0/UniversalCtags.Ctags.installer.yaml).
Sur l’atelier, le programme rapporte `api/rates.go:2` et `engine/lib.rs:1`
pour `QuoteRate`. Les huit mentions restent distinctes de ces deux déclarations.

## Reproduire les mesures

### Atelier F17 sous Windows avec Python 3.12.14

`PYTHONPATH=src python3 -B tools/measure_codemap_generic.py` compare
l’atelier puis le même jeu avec 250 textes supplémentaires et un fournisseur
simulé. Chaque ligne JSON indique les fichiers ouverts, octets lus,
réutilisations, appels au fournisseur, symboles, mentions si demandées,
fractions de couverture, tailles d’index et de réponse UTF-8 compacte,
et durée mesurée. Une publication inclut la seconde vérification des sources
avant remplacement. Une consultation vérifiée ou une mise à jour à vide
n’effectue qu’une passe.

Sur cette exécution, les six symboles comprennent deux modules Python,
deux fonctions Python et deux déclarations du double. Les couvertures
texte, symboles et relations sont respectivement de 10/13, 4/13 et 2/13
puis 260/263, 4/263 et 2/263. « Lectures » et « Octets » incluent l’index
et sa copie temporaire. Les deux colonnes suivantes isolent les sources.
Les appels comptent les fichiers remis au double. « — » signifie que
les mentions n’ont pas été demandées. Les durées sont indicatives.

| Fichiers | Opération | Lectures | Octets | Lectures sources | Octets sources | Réutilisés | Appels | Mentions | Index (o) | Durée (ms) | Réponse (o) |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 13 | Construction | 25 | 6 481 | 24 | 946 | 0 | 8 | — | 5 535 | 133,84 | 1 404 |
| 13 | Recherche rapide | 1 | 5 535 | 0 | 0 | 0 | 0 | — | 5 535 | 7,93 | 1 736 |
| 13 | Recherche vérifiée | 13 | 6 008 | 12 | 473 | 0 | 0 | 8 | 5 535 | 52,06 | 2 274 |
| 13 | Mise à jour à vide | 14 | 11 543 | 12 | 473 | 13 | 0 | — | 5 535 | 57,16 | 1 406 |
| 13 | Un fichier modifié | 27 | 17 551 | 24 | 946 | 12 | 1 | — | 5 535 | 125,24 | 1 405 |
| 263 | Construction | 525 | 87 261 | 524 | 11 726 | 0 | 258 | — | 75 535 | 1 440,56 | 1 417 |
| 263 | Recherche rapide | 1 | 75 535 | 0 | 0 | 0 | 0 | — | 75 535 | 14,92 | 1 742 |
| 263 | Recherche vérifiée | 263 | 81 398 | 262 | 5 863 | 0 | 0 | 258 | 75 535 | 351,24 | 2 457 |
| 263 | Mise à jour à vide | 264 | 156 933 | 262 | 5 863 | 263 | 0 | — | 75 535 | 358,24 | 1 416 |
| 263 | Un fichier modifié | 527 | 238 331 | 524 | 11 726 | 262 | 1 | — | 75 535 | 724,27 | 1 416 |

### Boutique Python F09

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
