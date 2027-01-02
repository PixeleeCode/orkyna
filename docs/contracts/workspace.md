# Orkyna Map · Interactions entre projets · F18

Une vue temporaire relie de deux à huit [cartes autonomes](codemap.md).
L’utilisateur choisit les projets et les liaisons possibles. Les noms identiques,
les mentions textuelles et les révisions communes ne créent aucun passage.
La vue n’écrit aucun index et n’exécute ni Git, ni le projet, ni les tests.

## Reproduire un parcours

Depuis la racine des sources, avec Python 3.11 ou 3.12 et un shell POSIX,
préparer deux applications fictives dans un répertoire temporaire privé.
La [démonstration autonome](../../examples/workspace/demo.py) automatise
également ce scénario et nettoie son propre espace à la fin.

```sh
export PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1
atelier="$(mktemp -d)" || exit 1
export atelier
python3 -B -c 'from pathlib import Path; import os, runpy; runpy.run_path("examples/workspace/demo.py")["prepare"](Path(os.environ["atelier"]))'
cd "$atelier"
python3 -B -m orkyna map build --project front --root apps/front --index maps/front.json --extractors generic --write-index
python3 -B -m orkyna map build --project back --root apps/back --index maps/back.json --extractors python --write-index
python3 -B -m orkyna map workspace status --workspace workspace.toml --json
python3 -B -m orkyna map workspace links --workspace workspace.toml --verify
python3 -B -m orkyna map workspace workset --workspace workspace.toml --verify --project back --symbol pricing.compute_total --mode mentor --json
python3 -B -m orkyna map workspace impact --workspace workspace.toml --verify --project front --symbol view.render_total --direction outgoing
```

| Distance en remontant les consommateurs | Fichier | Motif |
| --- | --- | --- |
| 0 | `back/pricing.py` | Définition du calcul, présentée séparément |
| 1 | `back/edge.py` | Appel Python du calcul |
| 2 | `front/edge.py` | Règle déclarée `totals` du front vers le back |
| 3 | `front/view.py` | Appel Python du client par la vue |

Les deux définitions `edge.py#2:0` restent distinctes. La note `guide.txt`
n’apporte aucune preuve. Avec `outgoing`, partir de la vue conduit au calcul
en trois sauts. La preuve de chaque étape reste orientée du consommateur vers
le fournisseur. Pour revenir à une carte indépendante, arrêter le service
multi-projets et retirer seulement le manifeste. Les six commandes `map`
habituelles et `hypothesis` restent disponibles.

## Choisir les portées

En CLI, **désigner uniquement un manifeste de confiance extérieur aux sources**.
Le choix du fichier confère l’autorisation locale de lire les index désignés.
Examiner les chemins et les règles avant le lancement. Ne pas adopter un fichier
suggéré par un projet ou un client distant. La base est le dossier du manifeste,
quel que soit le répertoire courant. Aucune découverte par voisinage.

Le [modèle complet](../../examples/workspace/workspace.toml) utilise
`schema_version = "orkyna.map.workspace/1"`. TOML en UTF-8 strict, champs
inconnus interdits. Chaque `[[projects]]` fixe `id`, `root`, `index` et
`extractors` (`python` v1, `web` v2 ou `generic` v3). `exclude` est une liste
facultative de noms simples conforme à `map --exclude`. La portée physique,
les exclusions et le format doivent correspondre à la carte construite.
Chemins descendants à séparateur `/`, sans traversée, substitution de variable,
lien, jonction ou fichier spécial. Les racines doivent être disjointes et les
index JSON distincts, hors de toutes les racines. Aucune branche commune requise.

Les identifiants de projets et de règles ont de 1 à 64 caractères ASCII,
commencent par une lettre ou un chiffre et permettent ensuite `_`, `.` et `-`.
Ils sont uniques dans leur catégorie, y compris à la casse près. Les références
utilisent la casse exacte. De zéro à 256 tables `[[links]]` sont admises.
Chaque règle relie deux projets distincts. Une seule règle par paire HTTP dirigée
ou par paire dirigée de symboles. Les cycles entre applications sont admis.

## Interpréter une liaison

Remplacer la table `[[links]]` du modèle par la variante souhaitée.

```toml
[[links]]
id = "totals"
from_project = "front"
to_project = "back"
kind = "declared"
source = "edge.get_total"
target = "edge.get_total"
```

Une extrémité est un identifiant local opaque, un nom qualifié ou un nom
court unique. Les règles suivent les priorités de `map find`, avant toute
limite d’affichage. Une absence ou une ambiguïté laisse la règle non résolue.
Même une déclaration externe F17 peut servir d’extrémité. Ses relations
internes restent inconnues (`relations_known=false`).

```toml
[[links]]
id = "requests"
from_project = "front"
to_project = "back"
kind = "http"
```

Les deux cartes doivent disposer des faits web, par exemple un front v3
construit avec `--with-web` et un back v2. Les grammaires sont nécessaires
à la construction uniquement. Une requête compare les clés opaques de méthode
et chemin des sites `fetch` et `route`, y compris les routes locales concurrentes.
La casse, la barre finale et la méthode comptent. Aucune reconstruction
d’hôte, de proxy ou de paramètre. Une seule route admissible permet
`certainty="hypothesis"`. Deux routes concurrentes, un appel dynamique ou
des routes partiellement extraites laissent une incertitude. Une carte sans
faits HTTP donne `capability_missing`. Les autres fournisseurs du même
consommateur restent alors indéterminés (`incomplete_routes`).
Les clés internes et les URL privées
ne sortent pas. Une preuve situe les sites et la ligne de définition de leur
propriétaire. La concordance ne prouve aucun trafic réseau.

La recette `test_workspace_http.py` sépare les faits injectés sur le socle
des grammaires réelles de la [boutique](../../tests/codemap_web_fixture.py).
Avec `--depth 8 --include-related` depuis `App\Facturation\Tarif::total`,
la route PHP ligne 7 rejoint le site JS ligne 2 puis le parcours remonte
jusqu’au composant Vue. La preuve conserve son caractère hypothétique.

```toml
[[links]]
id = "totals"
from_project = "front"
to_project = "back"
kind = "openapi"
source = "edge.get_total"
target = "edge.get_total"
contract = "openapi.json"
operation_id = "readTotal"
method = "GET"
path = "/api/total"
```

Ajouter `--allow-contracts` pour les lectures croisées. Le JSON UTF-8 doit
figurer dans l’inventaire vérifié du fournisseur. Le contrôle porte sur
`openapi` 3.1.x et `paths`. Il compare le chemin littéral, la méthode normalisée
en minuscules (`get`, `put`, `post`, `delete`, `options`, `head`, `patch` ou `trace`)
et l’`operationId` unique, sensible à la casse. Les paramètres restent littéraux.
Les champs `servers` ne participent pas au calcul. Il n’y a ni validation
intégrale du schéma ni résolution de référence.

Une correspondance donne `contract_status="matched"` et `certainty="declared"`.
Après changement d’identifiant, de chemin ou de méthode, la carte est d’abord
`stale`. Refaire `map update` sur le seul fournisseur avec son mandat de
construction et `--write-index`. Une opération désormais absente, déplacée ou
dupliquée donne `contract_mismatch`. Les chemins locaux restent accessibles.
Un format non pris en charge, des clés JSON dupliquées, `$ref`, `$dynamicRef`,
`operationRef`, `callbacks` ou `webhooks` donnent `contract_unsupported`.
Un fichier hors mandat, exclu ou trop grand entraîne un refus global.

## Lecture et limites

`status` sans `--verify` lit les index et indique `unchecked`. Les autres vues
exigent `--verify`. Chaque projet est inventorié une fois par consultation.
Les contrats réutilisent ces octets. Les droits, les portées, la position Git
connue et les identités des instantanés sont contrôlés avant restitution.
Une révision inconnue vaut `null`. Les lecteurs mémoire vérifient leur copie
figée contre la portée d’origine et restent indépendants de l’index sur disque.
Une modification concurrente détectée invalide la réponse. Les systèmes de
fichiers ne fournissent aucune transaction atomique globale. Une modification
de source après son inventaire peut donc nécessiter une nouvelle consultation.

Le schéma `orkyna.map.workspace.response/1` fournit l’état de chaque projet,
les limites et les compteurs. `links` sépare les liens actifs et les règles
non résolues. `impact` renvoie les nœuds, `workset` le premier passage par
couple projet et fichier, sans consommer de place pour le fichier de départ.
Une preuve suit les appels résolus et les liens actifs. `--include-related`
ajoute les relations de F10, dont les événements de template. Les sites
d’import et de définition ne créent aucun raccourci. Les tests sont des
candidats à relire.

Le parcours en largeur suit uniquement `incoming` par défaut ou `outgoing`.
Chaque arête franchie coûte un saut. Chaque couple projet et symbole est
visité au plus une fois. À distance égale, le tri utilise projet, chemin,
ligne et identifiant. Les identifiants valent pour les instantanés consultés.
Aucune référence durable aux nœuds n’est conservée.

| Borne | Valeur |
| --- | --- |
| `--depth`, `--budget` global d’arêtes, `--limit` par liste | 1–20, 1–50 000, 1–100. Défauts 3, 1 000, 10 |
| Manifeste, documents distincts, taille par contrat | 128 Kio, 64, 256 Kio |
| Profondeur JSON et opérations par contrat | 32 niveaux, 2 048 opérations |
| Index lus, octets de sources, fichiers inventoriés | 64 Mio, 96 Mio, 30 000 fichiers en cumul, en plus des plafonds individuels |
| Symboles, références, sites HTTP, liens actifs | 100 000, 120 000, 16 000, 4 096 |
| Résolution | 200 000 unités pour les références, les extrémités déclarées et les recherches HTTP par destinataire |
| Réponse JSON détaillée et message MCP | 1 Mio puis 256 Kio sur le fil MCP, preuves entières |

`truncated` et `limits` distinguent l’affichage (`limit`, `unresolved`, `output`)
d’un parcours incomplet (`depth`, `budget`, `resolution`, `relations_unknown`). Dans ce dernier
cas, `total` vaut `null`. Les totaux portent sur le graphe actif. Une analyse
statique, surtout en couverture partielle, ne garantit pas l’absence d’impact.

- Le code 0 inclut les règles non résolues avec leur motif.
- Le code 1 signale une carte inutilisable, une origine absente ou ambiguë ou une dérive. `stale` ne restitue aucun résultat.
- Le code 2 indique un refus, une configuration invalide ou un plafond de sécurité dépassé. `allowed=false` et `results={}`.

Les compteurs `read` et `bytes` concernent les fichiers sources ouverts et
leurs octets, contrats inclus. `index_bytes` mesure les index lus sur disque.
`visited` et `traversed` décrivent le parcours. `--measure` dans la démonstration
ajoute sur stderr le temps CLI du parcours et la taille de stdout, construction
exclue. Ces mesures ne quantifient aucune économie de jetons.

## API Python

`WorkspaceReader(readers, links, permit=...)` accepte des lecteurs déjà
autorisés, même sans répertoire parent commun à parcourir. L’hôte accorde ses
règles explicitement. Son éventuel rappel `permit(link)` doit renvoyer `True`.
Une vérification exige `read` et `verify` sur chaque carte, plus `contract`
chez chaque fournisseur de contrat. Aucun droit `search` requis.

```python
from orkyna.codemap import Link, WorkspaceReader

rule = Link("totals", "front", "back", "declared", "edge.get_total", "edge.get_total")
view = WorkspaceReader({"front": front_reader, "back": back_reader}, [rule])
answer = view.query("impact", project="back", symbol="pricing.compute_total", verify=True)
```

Avec `WorkspaceReader.from_file(path, readers=readers)`, chaque portée doit
coïncider exactement avec le manifeste. Sans lecteurs fournis, l’hôte choisit
explicitement le fichier local de confiance et active au besoin `allow_verify`
et `allow_contracts`. Les ports historiques sans `workspace_view` signalent
`workspace_unsupported`. Un port de confiance fournit une `MapView` par requête,
ses faits validés, son contrôle d’identité et, si disponibles, ses `HttpFacts`.

## Service MCP

```sh
orkyna mcp serve --workspace workspace.toml --allow-verify
```

Ajouter `--allow-contracts` au lancement pour autoriser les contrats. Le mode
Mentor fixe le document, les racines, les parents d’index et les autorisations.
Une modification détectée du manifeste invalide la session jusqu’au redémarrage.
Le catalogue expose uniquement `orkyna_workspace_status`, `orkyna_workspace_links`,
`orkyna_workspace_impact` et `orkyna_workspace_workset`. Pour les trois derniers,
donner `verify=true`. Pour les deux parcours, ajouter `project` et `symbol`.
Les schémas fermés interdisent tout chemin de configuration ou programme
choisi par le client. Projection `orkyna.mcp.workspace/1`, mêmes limites de
[transport F11](mcp.md). Le lancement monoprojet garde ses quatre outils.
