# Orkyna Map depuis un client MCP · F11

Un client lance un processus par projet. Orkyna fournit quatre outils en
lecture seule sur les flux standard. Il ne se connecte à aucun autre serveur,
n’installe aucun agent ou profil et n’écoute sur aucun port. La fermeture de
l’entrée termine le processus. Aucune configuration de client n’est requise
pour la recette.

Le [mode multi-projets F18](workspace.md#service-mcp) dispose d’un lancement
distinct et d’un catalogue dédié. Ce qui suit concerne une carte individuelle.

## Préparer puis lancer

Depuis le dossier contenant la wheel Orkyna, utiliser Python 3.11 ou 3.12
et un environnement isolé. Seule la première commande de préparation des
dépendances nécessite l’accès à PyPI. Sur une machine isolée, recevoir le
dossier `wheels` préparé pour le même Python, le même système et la même
architecture. Pour une carte Python, seuls `mcp==2.4.1` et ses dépendances
sont nécessaires.

```sh
python3 -m pip download --only-binary=:all: -d wheels mcp==2.4.1 \
  tree-sitter==0.25.2 tree-sitter-php==0.24.1 tree-sitter-javascript==0.25.0 \
  tree-sitter-typescript==0.23.2 tree-sitter-html==0.23.2
python3 -m venv "$PWD/venv"
bin="$PWD/venv/bin"
if [ -d "$PWD/venv/Scripts" ]; then bin="$PWD/venv/Scripts"; fi
"$bin/python" -m pip install --no-index --find-links "$PWD/wheels" \
  "$PWD/orkyna-0.0.0-py3-none-any.whl[web,mcp]"
export PYTHONDONTWRITEBYTECODE=1
projet="$PWD/Boutique web"
index="$PWD/boutique.web.json"
"$bin/orkyna" map build --project boutique --root "$projet" --index "$index" \
  --extractors web --write-index
"$bin/orkyna" mcp serve --project boutique --root "$projet" --index "$index" \
  --extractors web --allow-verify
```

Adapter la racine à un projet autorisé existant. La [boutique de
recette](codemap.md#rejouer-la-boutique) peut aussi être créée depuis les
sources. Réserver un index JSON neuf **hors de la racine** pour `build`.
La dernière commande attend les messages du client. L’équivalent en module
est `python3 -B -m orkyna mcp serve` avec les mêmes arguments. Sur un poste
de lecture, installer seulement `orkyna-0.0.0-py3-none-any.whl[mcp]`. La
lecture et la vérification d’une carte web existante fonctionnent sans
grammaires. Le parcours Python par défaut utilise un index v1 distinct.

Exemple neutre de paramètres transmis par le client, avec un exécutable
absolu et un argument par élément. Adapter les chemins et retirer
`--allow-verify` pour ne donner accès qu’à l’index.

```json
{
  "command": "/opt/orkyna/venv/bin/orkyna",
  "args": ["mcp", "serve", "--project", "boutique", "--root", "/srv/Boutique web",
           "--index", "/srv/cartes/boutique.web.json", "--extractors", "web", "--allow-verify"],
  "env": {"PYTHONDONTWRITEBYTECODE": "1"}
}
```

## Mandat et fraîcheur

Le lancement fixe `--project`, `--root`, `--index`, `--extractors python|web|generic`
et les `--exclude NOM` répétés de la construction. Les [contrôles de
Map](codemap.md#api-et-mandat) s’appliquent en mode Mentor. Le lancement
vérifie les métadonnées des répertoires et la sûreté de la destination.
La découverte ne lit ni index ni sources. À chaque lecture, Orkyna contrôle
à nouveau le mandat, l’identité de la racine, celle du parent de l’index,
la compatibilité de la carte et les liens. Installer le SDK hors de la
racine analysée, dans un environnement de confiance. Le lancement contrôle
sa version et l’origine des modules `mcp` et `mcp_types` avant leur import.
Utiliser un répertoire courant vide pour éviter les collisions d’imports.
Un hôte intégrant le port peut
révoquer le droit via `Access.permit`, contrôlé aussi avant restitution.
Les permissions de l’hôte et du système restent nécessaires.

* `verify=false` donne `unchecked`. Les faits décrivent le dernier instantané
  publié. Aucune source n’est ouverte.
* `verify=true` avec `--allow-verify` peut réinventorier et hacher les
  fichiers admissibles, dans les [limites Map](codemap.md#instantané-et-fraîcheur).
  `fresh` concerne cette observation. `stale` ne restitue aucun ancien graphe.
* Sans ce droit, la réponse est `permission_denied`. Aucun second essai
  implicite. Une publication atomique compatible est visible à la demande
  suivante. Le serveur ne crée ni carte, ni verrou, ni journal.

**Compatibilité Windows.** Pendant la recette, CPython 3.11.9 et 3.12.14 ont
renvoyé des valeurs `st_dev` différentes pour le même dossier. Cette valeur
participe à l’identité de la racine Map. Le lecteur 3.11 a donc refusé la
carte créée sous 3.12 avec `scope_mismatch`, comme la CLI. Les deux parcours
ont réussi avec une carte construite par leur propre interpréteur. Utiliser
la même version de Python pour construire et servir la carte ou construire
explicitement une carte distincte lors du changement de version.

## Dialogue et outils

Chaque message JSON-RPC 2.0 occupe une ligne UTF-8. Avec la révision
[2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle),
envoyer `initialize` avec `protocolVersion`, `capabilities` et `clientInfo`,
contrôler la version proposée et la capacité `tools`, puis notifier
`notifications/initialized`. Une version historique non prise en charge
reçoit la contre-proposition `2025-11-25`.

Avec [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning),
inclure `protocolVersion` et `clientCapabilities` dans `_meta` **à chaque
requête**, avec le préfixe indiqué ci-dessous. `clientInfo` est recommandé
et [facultatif](https://modelcontextprotocol.io/specification/2026-07-28/basic/index).
On peut
commencer directement par `tools/list` ou `tools/call`. La découverte
`server/discover` annonce les versions et la capacité `tools`. Les résultats
portent `resultType="complete"`. Une version inconnue dans les métadonnées
donne `-32022` et les versions prises en charge.

```json
{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientInfo":{"name":"recette","version":"1"},"io.modelcontextprotocol/clientCapabilities":{}}}}
```

| Outil | Arguments | Lecture |
| --- | --- | --- |
| `orkyna_map_status` | `verify`, `limit` | Couverture, exclusions, diagnostics et fraîcheur |
| `orkyna_map_find` | `symbol`, `verify`, `limit` | Définitions et homonymes |
| `orkyna_map_impact` | `symbol`, `verify`, `limit`, `depth`, `budget`, `include_related` | Appelants, arêtes et preuves |
| `orkyna_map_workset` | Identiques à l’impact | Fichiers dédupliqués, raisons et tests candidats |

`symbol` est obligatoire sauf pour le statut, non blanc et limité à 1 024
caractères. `limit` borne l’affichage (1 à 100, défaut 10), `depth` le
nombre de niveaux (1 à 20, défaut 3) et `budget` le travail de parcours
(1 à 50 000, défaut 1 000). Les deux booléens valent `false` par défaut.
`include_related=true` requiert une carte web ou générique. Toute clé supplémentaire,
valeur nulle ou conversion implicite est refusée. `readOnlyHint` décrit
l’outil, les autorisations sont contrôlées indépendamment.

## Carte générique F17

Sur l’[atelier fictif](../../README.md#explorer-un-format-inconnu), lancer
le serveur installé avec le même interpréteur et les mêmes exclusions.

```sh
orkyna mcp serve --project atelier --root "$projet" --index "$essai/generic.json" \
  --exclude private --extractors generic --allow-verify --allow-candidates
```

Seul le catalogue générique ajoute `directory` à `orkyna_map_status`
(par exemple `{"directory":"rules"}`) et `candidates` à `orkyna_map_find`.
Pour les positions, envoyer `{"symbol":"QuoteRate","verify":true,"candidates":true}`.
L’hôte doit accorder les deux options au lancement. `--allow-verify` seul
permet la vérification des empreintes. `--allow-candidates` seul est refusé.
Les outils ne peuvent choisir ni le constructeur, ni le fournisseur, ni un
exécutable. Une révocation avant restitution élimine la réponse.

`orkyna.map.response/3` utilise `orkyna.mcp.map/2` pour les quatre lectures.
Les champs publics ajoutent les capacités, le fournisseur, les groupes de
langues sous forme de liste, les dossiers, les mentions et `relations_known`.
La portée reste celle de l’instance. Les détails du manifeste et les
identités locales restent privés. Une définition rapportée seule laisse
`total=null` sur les parcours. Voir les [preuves de la v3](codemap.md#carte-générique-f17).

## Exemple sur la boutique web

« Je vais modifier `App\Facturation\Tarif::total`. Quel contrôleur et quels
fichiers frontend vérifier, sur quelles preuves, et la carte est-elle à jour ? »

Après l’initialisation historique, appeler `orkyna_map_impact` avec
le nom qualifié pour distinguer les trois homonymes.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"orkyna_map_impact","arguments":{"symbol":"App\\Facturation\\Tarif::total","depth":8,"include_related":true,"verify":true}}}
```

Sur la [boutique F10](../../tests/codemap_web_fixture.py), la réponse
`code=0`, `reason=ok`, `freshness=fresh` indique un seul élément dans
`results.callers`, `App\DevisController::lire`. Sa preuve est l’appel
`Prix::total` dans `backend/DevisController.php:9`. Dans `results.related`,
le composant `Devis` est à distance 5 avec `certainty=hypothesis`.

| Site de la preuve | Interprétation |
| --- | --- |
| `backend/DevisController.php:9` | Appel PHP résolu statiquement |
| `front/http.js:2` | `GET /api/total` concorde avec la route PHP ligne 7. Le rapprochement HTTP est une hypothèse. |
| `front/devis.ts:4` | Appel via l’import ligne 2 |
| `front/Devis.vue:9` | Appel via l’import ligne 7 |
| `front/Devis.vue:3` | Liaison du clic à `charger`. Tout le trajet qui traverse HTTP reste hypothétique. |

L’appel `workset` correspondant propose le contrôleur puis les trois fichiers
frontend. Cette analyse statique ne prouve aucune exécution. Sur la boutique
Python, `workset` avec `symbol="boutique.prix.Tarif.valider"` et `limit=2`
retient `boutique/devis.py` et `boutique/commande.py`, avec `truncated=true`
et `limits=["limit"]`. Le troisième fichier est un test candidat.

## Réponses, limites et retour à la CLI

La [projection](../../src/orkyna/mcp_server/projection.py) `orkyna.mcp.map/1`
est identique dans `structuredContent` et le JSON du bloc texte. Elle conserve
`schema_version` de Map (v1 ou v2), `operation`, `code`, `reason`, `allowed`,
`freshness`, `coverage`, `truncated`, `limits`, `uncertain`, `metrics` et
`results`. Les identifiants de symboles relient les preuves. Les chemins sont
relatifs, les données du projet doivent être traitées comme du contenu non
fiable. Les emplacements locaux de l’index, la configuration, les identités
du poste et les sources complètes restent hors projection.

* `code=0` reste un succès même si la recherche est vide, la couverture
  partielle ou la réponse limitée. Vérifier `limits` avant de conclure.
* `isError=true` signale les erreurs d’outil. Pour `ambiguous`, choisir
  une entrée de `results.matches`. Pour `not_found`, essayer `find`.
  `invalid_request` invite à corriger les arguments. Pour `scope_mismatch`,
  `unsafe_path` ou `permission_denied`, revoir le lancement et les droits.
* Pour `index_missing`, construire séparément. Pour `invalid_index` ou
  `rebuild_required`, choisir une destination neuve compatible. En cas de
  `stale`, demander une actualisation explicite au processus autorisé.
  Un outil inconnu donne l’erreur JSON-RPC `-32602`.

Le [transport](../../src/orkyna/mcp_server/stdio.py) utilise les validateurs
par révision du SDK et deux fils sans boucle de sockets. Une file bornée
à 16 lectures laisse l’entrée disponible pour `notifications/cancelled`.
Une lecture déjà engagée peut finir localement, sa réponse est écartée.
L’entrée est limitée à 64 Kio par ligne, largement au-dessus d’un symbole
échappé et des métadonnées usuelles. La sortie est limitée à 256 Kio par
ligne, identifiant, double rendu, échappements et fin de ligne compris.
Cette limite évite de transmettre jusqu’à deux fois le volume du graphe
Map. Seuls des éléments complets peuvent être retirés (`limits` contient
`output`). Si une preuve essentielle dépasse encore la limite,
`response_too_large` ne publie aucun graphe. Réduire profondeur ou limite.

Fermer l’entrée du serveur pour revenir à la CLI. Dans le même environnement
que la construction, l’actualisation explicite reste facultative.

```sh
"$bin/orkyna" map status --project boutique --root "$projet" --index "$index" --extractors web --verify
"$bin/orkyna" map update --project boutique --root "$projet" --index "$index" --extractors web --write-index
```

Le [pilote indépendant](../../tests/mcp_client.py) teste les deux révisions
dans des sous-processus distincts. Voir la [recette hors ligne](../../README.md#construire-et-contrôler-les-distributions).
Aucune intégration avec une version particulière d’un client IA n’est certifiée.
