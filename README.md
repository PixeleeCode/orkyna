# Orkyna

Orkyna illustre le triage d’un ticket à partir de deux réponses locales de formes différentes.
On peut aussi [écrire ses propres agents en TOML](docs/contracts/portable.md)
et produire des profils à examiner pour OpenAI Codex et GitHub Copilot dans VS Code,
sans installer ni lancer ces clients.
Le [guide de conception de la Clean Agent Architecture (CAA)](docs/architecture/caa.md)
explique comment isoler ce qui dépend du fournisseur. Il se lit sans installation.
Avec [Orkyna Map](docs/contracts/codemap.md), on peut aussi repérer les
appelants d’une méthode Python et choisir les fichiers à ouvrir dans un projet local.
L’extension facultative `web` ajoute PHP, JavaScript, TypeScript et Vue 3.
L’extension [`mcp`](docs/contracts/mcp.md) donne à un client MCP quatre
outils de consultation d’une carte existante sur les flux standard.

## Créer ses agents depuis une wheel locale

Avec Python 3.11 ou 3.12 et la wheel locale, partir du dossier contenant la
wheel dans un shell POSIX. Le rendu fonctionne hors ligne avec le socle seul,
sans projet de tickets, catalogue, Map, MCP, compte ou modèle.

```sh
wheel="$PWD/orkyna-0.0.0-py3-none-any.whl"
essai="$(mktemp -d)"
python3 -m venv "$essai/venv"
bin="$essai/venv/bin"
if [ -d "$essai/venv/Scripts" ]; then bin="$essai/venv/Scripts"; fi
"$bin/python" -I -B -m pip install --no-index --no-deps --no-cache-dir "$wheel"
mkdir "$essai/atelier"
(
  set -eu
  unset PYTHONPATH
  cd "$essai/atelier"
  cat > agents.toml <<'TOML'
schema_version = 2
[roles.note]
description = "Résumer un changement."
mission = "Reformule le texte fourni."
rules = []
tools = []
permissions = []
result = "Une phrase."
TOML
  "$bin/orkyna" render --profiles agents.toml --target both --explain
  "$bin/orkyna" render --profiles agents.toml --target both --out lot
  "$bin/orkyna" render --profiles agents.toml --target both --out lot --check
  test -f lot/codex/orkyna-note.toml
  test -f lot/copilot/orkyna-note.agent.md
)
```

Le dossier `$essai/atelier` contient le TOML et le lot. Pour ajouter un
agent, copier la table complète sous un nouvel identifiant comme
`[roles.relecture]`, adapter les textes et choisir un nouveau `--out`.
Dans [l’exemple à trois rôles](examples/portable/profiles.toml), modifier
`rules.evidence` change seulement les profils de `review` et `implement`.
`--role review` limite le lot après validation du fichier entier.

`--profiles` accepte la version 2 et la version 3 avec compétences. `--project sample` conserve le
[triage v1](docs/contracts/profiles.md). Le code 0 confirme le rendu,
le diagnostic ou la conformité du lot. Le code 1 signale une dérive en
`--check`, le code 2 une erreur, par exemple un outil inconnu.
Les seules capacités sont `workspace.read`, `workspace.search` et
`workspace.edit`. Codex dépend des moyens et des droits de la session
parente. Pour Copilot, contrôler les alias et la liste vide dans le moteur
de session utilisé. Relire le TOML et les deux profils avant chargement.
Le [contrat v2 et la recette des clients](docs/contracts/portable.md)
précisent les limites et les preuves à recueillir.

## Charger une compétence à la demande

Avec Python 3.11 ou 3.12 dans un environnement isolé, placer la wheel
Orkyna et celle de PyYAML 6.0.3 dans `wheels/`. Depuis le dépôt ou le
`sdist`, essayer le [jeu de revue de seuil](examples/skills-demo/profiles.toml).

```sh
python3 -m pip install --no-index --find-links "$PWD/wheels" "$PWD/wheels/orkyna-0.0.0-py3-none-any.whl[skills]"
demo=examples/skills-demo
lecture() {
  operation="$1"
  shift
  orkyna skills "$operation" --profiles "$demo/profiles.toml" --skills-root "$demo/skills" --role review --json "$@"
}
lecture list
lecture load --name review-threshold
lecture resource --name review-threshold --path references/bounds.md
orkyna render --profiles "$demo/profiles.toml" --skills-root "$demo/skills" --target both --explain
```

Le catalogue contient la description de la revue. Pour une revue simple,
s'arrêter après `load`. Seule la demande de matrice nécessite `bounds.md`.
Le rôle `notes` dispose de sa propre compétence et `test` travaille sans outil.
Le rendu ne copie aucune procédure et ne configure aucun client. Le
[contrat des compétences v3](docs/contracts/skills.md) décrit le format
`SKILL.md`, l'API Python, les contrôles d'accès et les essais natifs.

## Confier deux lectures à un coordinateur

Depuis les sources ou le sdist, choisir une fois le parcours
[`shipping-review`](examples/workflow/workflow.toml). Avec Orkyna installé,
ces commandes ne nécessitent ni modèle, ni compte, ni serveur MCP.

```sh
cd examples/workflow
orkyna workflow plan --workflow workflow.toml --profiles profiles.toml --json
orkyna workflow simulate --workflow workflow.toml --profiles profiles.toml --fixture simulation.json
python3 -B local.py
```

Le plan montre les dépendances sans lancer d’agent. La simulation rejoue des
retours préparés. Le [pilote local](examples/workflow/local.py) fait réellement
lire deux textes fictifs en mémoire à deux fonctions Python indépendantes.
Pour 49, 50 et 51, elles proposent trois tests. À 50, le code implique des
frais de 5 et la règle prévoit 0. Le bilan est complet avec un écart de 5.
Aucun test applicatif exécuté, aucun correctif appliqué.

Le [contrat F16](docs/contracts/orchestration.md) décrit les mandats, la
reprise en mémoire et l’injection d’un transport. Ces essais ne qualifient
aucun client connecté.

## Vérifier une modification d’agent

### Le bon rôle a-t-il lu le bon fichier ?

Depuis la racine des sources ou du sdist, avec la wheel installée, rejouer
la [grille v2](examples/evals/proof/suite.toml) sans client ni extension.
Les exemples restent en dehors de la wheel.

```sh
work="$(mktemp -d)"
proof=examples/evals/proof
python3 -B "$proof/samples.py" ok > "$work/ok.json"
python3 -B "$proof/samples.py" wrong-target > "$work/leurre.json"
orkyna eval run --suite "$proof/suite.toml" --observations "$work/ok.json"
# Code 1 attendu
orkyna eval compare --suite "$proof/suite.toml" --baseline "$work/ok.json" --candidate "$work/leurre.json"
```

Le rôle `review` donne les deux bonnes réponses. Sur `simple`, il a lu
`decoy` au lieu de `source`. La comparaison affiche **REGRESSION · 2/2 → 1/2**,
`target_mismatch`, `facts 2/2` et `actions 1/2`. Pour `missing`, le même rôle
doit avoir constaté l’absence de la cible `absent`. Un refus d’accès ne suffit pas.

Essayer ensuite **un client à la fois** avec les projections fictives du
[parcours de revue](docs/contracts/evaluation.md#qualifier-le-rôle-review).
Garder la même valeur de `client` pour les deux lots.

```sh
client=codex  # ou copilot pour GitHub Copilot dans VS Code
for cas in complete unattributed; do
  python3 -B "$proof/clients.py" "$client" "$cas" > "$work/$client-$cas.json"
done
# Code 3 attendu pour les deux commandes
orkyna eval run --suite "$proof/suite.toml" --observations "$work/$client-complete.json"
orkyna eval compare --suite "$proof/suite.toml" --baseline "$work/$client-complete.json" --candidate "$work/$client-unattributed.json"
```

La trace complète établit les lectures. Le volume de contexte livré reste
inconnu. La seconde trace perd en plus l'acteur et la cible de `simple`.
Le scénario `message` n’apporte aucune trace. Ces lots `synthetic` ne
qualifient aucune session. Le [contrat v2](docs/contracts/evaluation.md#preuve-par-action-en-v2)
montre comment injecter des cibles et projeter les événements de son propre rôle.

### Rejouer la grille historique v1

Depuis les sources ou le sdist, rejouer les observations synthétiques de
[la recette F14](examples/evals/README.md) avec la CLI installée.

```sh
kit=examples/evals
orkyna eval run --suite "$kit/suite.toml" --observations "$kit/clean.json"
orkyna eval compare --suite "$kit/suite.toml" --baseline "$kit/reference.json" --candidate "$kit/candidate.json"
```

Le premier bilan donne 7/7. En v1, `missing` et `succeeded` satisfont tous
deux le contrôle générique d’une lecture. Le 7/7 reste possible si la lecture
de `simple` a échoué par absence. Ni la cible ni l’acteur de chaque appel
ne sont établis. Une qualification stricte exige une nouvelle capture v2.

La comparaison sort en code 1 malgré le même
score de 6/7 des deux côtés. La correction de `note` accompagne une régression
de `simple` qui coûte 255 octets de plus et produit une réponse fausse.
Le [contrat d’évaluation](docs/contracts/evaluation.md) explique la sonde
statique v3, les preuves manquantes, les répétitions et le branchement Python.
Aucun client IA n’est lancé.

## Essayer le triage avec la wheel locale

Il suffit de recevoir `orkyna-0.0.0-py3-none-any.whl` et de disposer de
Python 3.11 ou supérieur avec `venv` et `ensurepip`. Les tickets sont fictifs.
Aucun clone, compte, modèle ou service externe n’est nécessaire. Les commandes
suivantes utilisent un shell POSIX, depuis le dossier contenant la wheel.

```sh
wheel="$PWD/orkyna-0.0.0-py3-none-any.whl"
essai="$(mktemp -d)"
python3 -m venv "$essai/venv"
bin="$essai/venv/bin"
if [ -d "$essai/venv/Scripts" ]; then bin="$essai/venv/Scripts"; fi
"$bin/python" -I -B -m pip install --no-index --no-deps --no-cache-dir "$wheel"
mkdir "$essai/vide"
(
  set -eu
  unset PYTHONPATH
  cd "$essai/vide"
  "$bin/orkyna" sample --out "Projet témoin"
  cd "Projet témoin"
  for lecteur in direct envelope
  do
    "$bin/orkyna" doctor --project sample --reader "$lecteur" --json
    "$bin/orkyna" inspect-issue --project sample --reader "$lecteur" --key DEMO-42
    "$bin/orkyna" triage --project sample --reader "$lecteur" --key DEMO-42
  done
  "$bin/orkyna" render --project sample --target both --out "$essai/profils"
  "$bin/orkyna" render --project sample --target both --out "$essai/profils" --check
  "$bin/python" -I -B -m orkyna.workflow.demo
  "$bin/python" -I -B -m orkyna.workflow.recovery_demo
)
```

`doctor` autorise la lecture sans l’exécuter. `inspect-issue` identifie la
source et l’heure de lecture. Les deux triages rendent `DEMO-42`, `Bug`,
« Le filtre perd sa sélection » et `write_allowed=false`. Seul `source`
change. Les deux candidats sont sous `$essai/profils`. Les deux derniers
appels décrivent trois puis cinq simulations, dont des blocages attendus.
`"$bin/python" -I -B -m orkyna` appelle la même CLI que `"$bin/orkyna"`.

### Ce que crée `sample`

Seul `sample --out CHEMIN` exporte les sept fichiers embarqués. Le parent
doit exister et la destination doit être nouvelle, même si un dossier
existant est vide. Choisir un chemin local sans `..`, lien ou redirection,
hors des sources, du paquet et des dossiers de découverte des clients
(dont `.codex`, `.github`, `.copilot`, `.vscode`, `CODEX_HOME` et `COPILOT_HOME`).
Orkyna ne lit aucun réglage personnel pour chercher d’autres emplacements.

Après création (code 0), **entrer dans le dossier exporté**. Le répertoire
courant doit contenir `catalog/roles/triage.md` et `examples/sample/`. Ce
dernier contient `orkyna.toml`, `profiles.toml`, `direct.json`,
`envelope.json`, `direct-id.json` et `envelope-v2.json`. L’installation,
l’import et l’aide ne créent aucun projet. Avec un projet absent ou un
TOML incorrect, la CLI signale `resource_missing` ou `invalid_toml` et
conserve le refus (code 2). Elle ne consulte aucun exemple de secours.

Réserver le dossier à une seule création. En cas d’interruption, les
entrées identifiées de la tentative sont retirées si leur état le permet.
Un message de nettoyage incomplet invite à examiner les fichiers restants.
Une nouvelle demande ne remplace jamais le dossier, même après une retouche.

### Personnaliser une copie

Dans le même shell, conserver l’original et essayer un autre titre synthétique.
Les chemins de `[readers]` désignent des noms de fichiers JSON distincts,
locaux au projet. La configuration refuse les chemins sortants, les champs
inconnus et toute tentative d’accorder `issue.write`.

```sh
cp -R "$essai/vide/Projet témoin" "$essai/variante"
(
  set -eu
  unset PYTHONPATH
  cd "$essai/variante"
  "$bin/python" -I -B - <<'PY'
import json
from pathlib import Path
f = Path("examples/sample/direct.json")
ticket = json.loads(f.read_bytes())
ticket["summary"] = "Le menu fictif se ferme"
f.write_text(json.dumps(ticket), encoding="utf-8")
PY
  "$bin/orkyna" triage --project sample --reader direct --key DEMO-42
  "$bin/orkyna" triage --project sample --reader envelope --key DEMO-42
  "$bin/orkyna" render --project sample --target codex --out "$essai/codex"
)
```

`direct` doit maintenant afficher « Le menu fictif se ferme ». `envelope`
conserve le titre initial. Le choix du lecteur n’influence pas la cible
`codex`, `copilot` ou `both`. Le rendu ne lit aucun ticket.

Pour repartir de zéro, afficher `printf '%s\n' "$essai"`, vérifier le
chemin et supprimer manuellement le seul dossier jetable de cet essai
après avoir conservé les retouches utiles. Il contient l’environnement,
les exemples et les candidats. Aucun profil actif n’a été installé.

## Cartographier un dossier existant

Avec la wheel installée, se placer à côté du dossier autorisé `boutique`.
Choisir un nom d’index **inexistant** dans ce même parent. Les chemins
peuvent contenir des espaces. Adapter le symbole au code présent.

```sh
projet="$PWD/boutique"
index="$PWD/boutique.map.json"
carte_orkyna() {
  action="$1"
  shift
  python3 -B -m orkyna map "$action" --project boutique --root "$projet" --index "$index" "$@"
}
carte_orkyna build --write-index
carte_orkyna status --verify
carte_orkyna find --symbol valider
carte_orkyna impact --symbol boutique.prix.Tarif.valider --depth 3 --verify --json
carte_orkyna workset --symbol boutique.prix.Tarif.valider --limit 2 --mode mentor
carte_orkyna update --write-index
```

Depuis les sources, définir `export PYTHONPATH="$PWD/src"` à la racine
d’Orkyna avant de se déplacer. Pour une consultation rapide, la fraîcheur
reste inconnue sans `--verify`. Un test lié par des appels statiques est un
candidat à examiner. La carte ne prouve aucune couverture effective.
Le [contrat Map](docs/contracts/codemap.md) précise les exclusions, les
droits de l’hôte et les codes de sortie. Pour s’en passer, omettre `map`.
On peut alors retirer uniquement son fichier `boutique.map.json`.

### Suivre un parcours PHP et Vue

La configuration par défaut reste Python seul. Pour le parcours web, installer
l’extra dans un environnement isolé, avec les [cinq wheels compatibles](docs/provenance.md#f10--cartographie-web)
déjà réunies dans `wheels/`. Depuis le dossier contenant la wheel Orkyna,
en shell POSIX, adapter `projet` à un dossier de confiance existant.

```sh
essai="$(mktemp -d)"
python3 -m venv "$essai/venv"
py="$essai/venv/bin/python"
if [ -d "$essai/venv/Scripts" ]; then py="$essai/venv/Scripts/python.exe"; fi
"$py" -m pip install --no-index --find-links "$PWD/wheels" "$PWD/orkyna-0.0.0-py3-none-any.whl[web]"
projet="$PWD/Boutique web"
carte_web() {
  action="$1"
  shift
  "$py" -I -B -m orkyna map "$action" --project boutique --root "$projet" \
    --index "$essai/web.json" --extractors web "$@"
}
carte_web build --write-index
carte_web status --mode mentor --verify
carte_web find --symbol total
carte_web impact --symbol 'App\Facturation\Tarif::total' --include-related --depth 8 --verify
carte_web workset --symbol Devis --include-related --depth 8 --mode mentor --json
carte_web update --write-index
```

Dans la [boutique de recette](docs/contracts/codemap.md#parcours-web-f10),
`DevisController::lire` appelle la méthode PHP. La requête JS et la route
partagent la méthode GET et le chemin `/api/total`. Cette hypothèse permet de
remonter au clic dans `Devis.vue` sans prouver qu’une requête a eu lieu.
`--include-related` ajoute ces preuves à part. Pour reprendre la carte Python,
reprendre son chemin d’index v1 et omettre les deux options web.

### Explorer un format inconnu

Avec `--extractors generic`, Orkyna inventorie les chemins autorisés et
peut rechercher un mot dans les textes UTF-8, même sans extension. L’analyse
Python est intégrée. Cet exemple crée [l’atelier fictif F17](tests/codemap_generic_fixture.py)
depuis les sources dans un répertoire temporaire, en shell POSIX.

```sh
export PYTHONPATH="$PWD/src:$PWD/tests" PYTHONDONTWRITEBYTECODE=1
essai="$(mktemp -d)" || exit 1
export projet="$essai/Atelier"
python3 -B -c 'from pathlib import Path; import os, codemap_generic_fixture as f; f.atelier(Path(os.environ["projet"]))'
carte_generique() {
  action="$1"
  shift
  python3 -B -m orkyna map "$action" --project atelier --root "$projet" \
    --index "$essai/generic.json" --exclude private --extractors generic "$@"
}
carte_generique build --write-index
carte_generique status --directory .
carte_generique status --directory rules
carte_generique find --symbol QuoteRate
carte_generique find --symbol QuoteRate --candidates --verify --mode mentor --json
carte_generique impact --symbol core.rates.apply_rate --verify
carte_generique update --write-index
```

L’atelier contient 10 textes admissibles sur 13 fichiers. La recherche
vérifiée signale 8 mentions dans 7 fichiers, dont deux dans la même note.
La carte de base ne situe aucune déclaration de `QuoteRate`. L’appelant
Python de `apply_rate` reste identifiable. Le [contrat F17](docs/contracts/codemap.md#carte-générique-f17)
explique les droits, les niveaux de preuve et l’enrichissement facultatif
par le web ou un binaire Universal Ctags explicitement autorisé.

### Suivre un changement du backend jusqu’à l’écran

Depuis les sources, cette démonstration construit deux cartes temporaires
et renvoie les fichiers à relire si le calcul du prix change.

```sh
PYTHONPATH="$PWD/src" python3 -B examples/workspace/demo.py --measure
PYTHONPATH="$PWD/src" python3 -B examples/workspace/demo.py --contract
```

Depuis `back/pricing.py`, le parcours atteint `back/edge.py`, puis
`front/edge.py` et `front/view.py`. Les deux fichiers `edge.py` portent le
même identifiant local. Le projet les distingue. La deuxième commande vérifie
aussi l’opération déclarée dans un contrat OpenAPI local.

Pour ses propres cartes, adapter le [manifeste](examples/workspace/workspace.toml)
hors des sources. Le [guide multi-projets](docs/contracts/workspace.md) détaille
les autorisations, les hypothèses HTTP, le parcours inverse et le serveur MCP.
Sans ce manifeste, chaque carte reste utilisable séparément.

### Interroger une carte depuis un agent

Avec la wheel locale et les dépendances préparées dans `wheels/`, installer
l’extra dans un environnement isolé. Pour la boutique Python ci-dessus,
construire la carte une seule fois dans une destination neuve. Si elle existe
déjà, passer directement à `mcp serve`.

```sh
python3 -m pip install --no-index --find-links "$PWD/wheels" "$PWD/orkyna-0.0.0-py3-none-any.whl[mcp]"
python3 -B -m orkyna map build --project boutique --root "$projet" --index "$index" --write-index
python3 -B -m orkyna mcp serve --project boutique --root "$projet" --index "$index" --allow-verify
```

Le client lance cette dernière commande en sous-processus. Après négociation,
`tools/list` annonce `orkyna_map_status`, `orkyna_map_find`, `orkyna_map_impact`
et `orkyna_map_workset`. Pour savoir quels fichiers examiner avant de modifier
`boutique.prix.Tarif.valider`, appeler `orkyna_map_workset` avec ce `symbol`,
`limit=2` et `verify=true`. Sur la boutique de recette, `boutique/devis.py`
et `boutique/commande.py` sont retenus, avec `truncated=true`.

La lecture rapide renvoie `unchecked`. Une vérification nécessite
`--allow-verify` et peut relire les sources. Si elle renvoie `stale`, aucune
ancienne preuve n’est transmise. Revenir aux commandes `map status --verify`
et `map update --write-index` avec la même portée pour diagnostiquer et, si
autorisé, actualiser la carte. Pour une carte web, ajouter `--extractors web`.
Le [contrat MCP](docs/contracts/mcp.md) détaille les erreurs, les deux
révisions de protocole et le trajet PHP/Vue. Orkyna n’installe aucun agent.

## Contribuer depuis les sources ou l’archive source

Depuis la racine du dépôt ou d’une extraction neuve du `.tar.gz`, dans un
shell POSIX, Python 3.11 ou supérieur suffit pour les commandes ci-dessous.
La démo et les tests utilisent la bibliothèque standard, sans réseau, serveur,
modèle, compte ni identifiant. Les tickets sont fictifs.

### Coordonner des tâches avec des preuves

La [recette F06](docs/contracts/workflow.md) montre comment le coordinateur
choisit une tâche, contrôle le mandat et attend la preuve de son exécution.
Elle est indépendante des cinq commandes de la CLI.

```sh
PYTHONPATH=src python3 -B -m orkyna.workflow.demo
PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_workflow*.py' -v
```

Le JSON décrit trois simulations sur le même lot fictif. Le parcours nominal
s’achève après une revue indépendante. Sans réviseur, les tests réussissent
et le lot reste bloqué. À la reprise, l’accusé tardif clôt l’unique tentative
d’intervention. Une observation de l’arbre reste nécessaire pour continuer.
Le code 0 confirme les trois résultats attendus, blocages compris.

La démo travaille en mémoire sur des réponses préparées. Les tests exercent
séparément la [lecture](docs/contracts/reading.md), une recherche
[Memory](docs/contracts/memory.md) et les points [History](docs/contracts/history.md)
sur des copies jetables. Aucun client réel n’est lancé.

### Reprendre une intervention interrompue

La [recette F07](docs/contracts/recovery.md) compare la demande initiale,
le retour éventuel de l’exécutant et les effets observés. Elle écrit un
rapport JSON déterministe sur la sortie standard.

```sh
PYTHONPATH=src python3 -B -m orkyna.workflow.recovery_demo
```

Les cinq simulations montrent pourquoi observer un fichier ne suffit pas
à prouver une publication History, quand une édition peut être confirmée
sans accusé et quels contrôles reprendre après un changement de suite.
Le code 0 exige aussi les refus attendus, dont celui d’un troisième cycle
de validation. Les rapports et leur résumé ne lancent aucune tâche.
La reprise utilise l’état encore disponible en mémoire.

### Vérifier la lecture

`doctor` explique si la CLI locale peut demander une lecture. Il contrôle le
projet, la mission, les droits et les fichiers requis sans ouvrir de ticket.

```sh
PYTHONPATH=src python3 -B -m orkyna doctor --project sample --reader direct
PYTHONPATH=src python3 -B -m orkyna doctor --project sample --reader direct --json
PYTHONPATH=src python3 -B -m orkyna doctor --project sample --reader envelope --json
```

Le code 0 autorise la lecture. Le code 2 signale un refus ou une configuration
invalide. Avec `--json`, le [rapport v1](docs/contracts/doctor.md) tient dans
un objet sur la sortie standard, même en cas de refus après analyse des
arguments. `executed` vaut toujours `false`. Un fichier présent peut encore
contenir du JSON invalide ou un autre ticket.

### Consulter le contenu

`inspect-issue` ouvre explicitement la réponse autorisée. Les deux exemples
historiques identifient le même ticket.

```sh
PYTHONPATH=src python3 -B -m orkyna inspect-issue --project sample --reader direct --key DEMO-42
PYTHONPATH=src python3 -B -m orkyna inspect-issue --project sample --reader envelope --key DEMO-42
```

Le [rapport de lecture](docs/contracts/reading.md) indique le lecteur,
l’instant de lecture UTC (`read_at`) et la date fournie par la source
(`observed_at`, ici `null`). Un ticket identifié sans titre ou sans type
exploitable donne le code 0, `state` égal à `partial` et la liste
`missing_fields`. Le triage strict le refuse. Une clé différente, une
réponse ambiguë ou un échec déclaré bloquent les deux commandes.

### Trier le ticket

```sh
PYTHONPATH=src python3 -B -m orkyna triage --project sample --reader direct --key DEMO-42
PYTHONPATH=src python3 -B -m orkyna triage --project sample --reader envelope --key DEMO-42
```

Chaque commande termine avec le code 0 et écrit un seul objet JSON sur la sortie
standard. Seule la provenance change.

```json
{"key":"DEMO-42","kind":"Bug","title":"Le filtre perd sa sélection","source":"direct","write_allowed":false}
```

```json
{"key":"DEMO-42","kind":"Bug","title":"Le filtre perd sa sélection","source":"envelope","write_allowed":false}
```

Les deux fichiers contiennent uniquement `DEMO-42`. Cette demande doit donc échouer
avec le code 2, un motif sur la sortie d’erreur et une sortie standard vide.

```sh
PYTHONPATH=src python3 -B -m orkyna triage --project sample --reader direct --key DEMO-43
```

### Essayer les identifiants et un échec déclaré sur une copie

Le [direct avec ID](examples/sample/direct-id.json) et
[l’enveloppe v2](examples/sample/envelope-v2.json) utilisent le catalogue
fictif de `sample`, où `T1` désigne `Bug`. Les deux premiers triages
doivent reproduire les sorties précédentes. Ensuite on change uniquement
le marqueur de succès de l’enveloppe dans la copie.

```sh
demo="$(mktemp -d)"
cp -R src examples catalog "$demo/"
(
  cd "$demo" || exit 1
  cp examples/sample/direct-id.json examples/sample/direct.json
  cp examples/sample/envelope-v2.json examples/sample/envelope.json
  PYTHONPATH=src python3 -B -m orkyna triage --project sample --reader direct --key DEMO-42
  PYTHONPATH=src python3 -B -m orkyna triage --project sample --reader envelope --key DEMO-42
  sed 's/"ok": true/"ok": false/' examples/sample/envelope-v2.json > examples/sample/envelope.json
  PYTHONPATH=src python3 -B -m orkyna doctor --project sample --reader envelope --json
  PYTHONPATH=src python3 -B -m orkyna inspect-issue --project sample --reader envelope --key DEMO-42
  PYTHONPATH=src python3 -B -m orkyna triage --project sample --reader envelope --key DEMO-42
)
```

`doctor` retourne toujours le code 0 avec `allowed: true` et `executed: false`.
Les deux dernières commandes retournent chacune le code 2, avec
`application_error` sur la sortie d’erreur et une sortie standard vide.
Ces formats synthétiques ne démontrent aucune intégration externe.

### Produire les deux profils

`render --project` travaille sur les instructions du projet. Il ne demande ni lecteur
ni clé. Les candidats invitent à traiter uniquement les données fournies,
à signaler ce qui manque et à conserver `write_allowed` à `false`.

Dans le même shell POSIX, créer un espace temporaire dédié. Les six appels et
les deux comparaisons doivent rendre le code 0.

```sh
work="$(mktemp -d)"
PYTHONPATH=src python3 -B -m orkyna render --project sample --target both --out "$work/profils communs"
PYTHONPATH=src python3 -B -m orkyna render --project sample --target both --out "$work/profils communs" --check
PYTHONPATH=src python3 -B -m orkyna render --project sample --target codex --out "$work/codex seul"
PYTHONPATH=src python3 -B -m orkyna render --project sample --target copilot --out "$work/copilot seul"
PYTHONPATH=src python3 -B -m orkyna render --project sample --target both --out "$work/profils communs"
PYTHONPATH=src python3 -B -m orkyna render --project sample --target both --out "$work/profils communs" --check
cmp "$work/profils communs/codex/orkyna-triage.toml" "$work/codex seul/codex/orkyna-triage.toml"
cmp "$work/profils communs/copilot/orkyna-triage.agent.md" "$work/copilot seul/copilot/orkyna-triage.agent.md"
```

Les [octets attendus pour Codex](tests/fixtures/orkyna-triage.toml) et le
[témoin Copilot](tests/fixtures/orkyna-triage.agent.md) permettent une revue
hors des dossiers de découverte. Pour renommer un seul profil, changer
`name` dans sa table de [profiles.toml](examples/sample/profiles.toml).
Le nom du fichier Codex suit cet alias. Pour Copilot, `filename` reste distinct.
Le rôle interne reste `triage`.

### Constater une dérive sur une copie

Depuis la racine, garder le même `work` et modifier une phrase dans la copie
de la mission. Le contrôle doit nommer **les deux fichiers modifiés**, rendre
le code 1 et laisser les candidats précédents intacts.

```sh
cp -R src examples catalog "$work/"
sed 's/Rester en lecture seule\./Ne proposer aucune écriture./' catalog/roles/triage.md > "$work/catalog/roles/triage.md"
(cd "$work" && PYTHONPATH=src python3 -B -m orkyna render --project sample --target both --out "profils communs" --check)
```

Générer dans un autre dossier. La nouvelle phrase doit apparaître une seule
fois dans chacun des deux profils.

```sh
(cd "$work" && PYTHONPATH=src python3 -B -m orkyna render --project sample --target both --out "nouveaux profils")
```

Une génération identique conserve les dates des fichiers. Un conflit de
destination, un accès impossible ou une configuration invalide donnent le
code 2. Le [contrat des profils](docs/contracts/profiles.md) détaille les
portées de contrôle et les vérifications à faire dans les vrais clients.

## Comment la lecture est autorisée

1. La [CLI](src/orkyna/cli.py) lance la [même vérification](src/orkyna/project.py)
   pour `doctor`, `inspect-issue` et `triage`. Elle part du répertoire courant, valide
   [orkyna.toml](examples/sample/orkyna.toml), les chemins résolus et la
   [mission commune](catalog/roles/triage.md). Le projet témoin déclare
   `schema_version = 1`. Le format historique J0 reste accepté sans réécriture.
2. La [décision](src/orkyna/policy.py) vérifie que le client, la politique
   centrale, le projet, le rôle, le mode Mentor et le mandat permettent
   `issue.read`. Le projet peut restreindre cette permission. La mission et
   le ticket restent du texte sans autorité. Les [quatre contrats v1](docs/contracts/v1.md)
   décrivent le schéma et donnent des exemples de règles locales.
3. Après autorisation, `inspect-issue` et `triage` construisent le lecteur
   demandé dans le registre `READERS`. La perte du fichier de l’autre lecteur est
   signalée par `doctor`. Il n’y a aucune substitution automatique. Les
   [adaptateurs](src/orkyna/adapters.py) traduisent soit les champs
   `key/type/summary` de [direct](examples/sample/direct.json), soit
   `ref/category/title` de l’unique élément de `data` dans
   [envelope](examples/sample/envelope.json).
4. Le [cœur](src/orkyna/core.py) sépare l’observation du ticket complet.
   La [consultation](src/orkyna/evidence.py) et le [triage](src/orkyna/triage.py)
   comparent la clé reçue à la clé demandée, sans modifier la casse ni les
   espaces. Le triage exige aussi un type, un titre et une provenance.
   Les deux commandes conservent `write_allowed: false`. Cette politique
   est interne à Orkyna. Elle ne garantit aucune isolation du système
   ou d’outils externes.

### Adapter la mission ou le lecteur

La [mission](catalog/roles/triage.md) exige la clé exacte, la catégorie,
le titre et la provenance, en lecture seule. [profiles.toml](examples/sample/profiles.toml)
déclare les alias `orkyna-triage` pour Codex et `Orkyna Triage` pour Copilot.
On peut retoucher la description, les alias ou la mission sur une copie.
Les deux tables client et les quatre listes de règles et de compétences
restent obligatoires, même vides. `result_fields` conserve cet ordre précis
`key`, `kind`, `title`, `source`, `write_allowed`. Les noms réservés, doublons
et chemins de profils non locaux sont refusés. Voir le [contrat v1](docs/contracts/profiles.md).

Seul le rôle interne `triage` est accepté. Pour en introduire un autre,
spécifier sa mission, ses entrées, ses résultats et ses droits, puis adapter
les schémas de projet et de profil, la politique, le cas d’usage et les
rendus. Tester aussi les refus et les anciens projets. Aucun chargement de
code depuis le TOML n’est prévu.

Pour ajouter un format local en conservant ce rôle, partir des
[interfaces](src/orkyna/core.py) et des [adaptateurs](src/orkyna/adapters.py).

1. Décrire le projet, le lecteur et le chemin par `IssueObserver.local_source()`
   sans accès disque. Unifier la normalisation pour `observe(key)` et
   `IssueReader.read(key)`. Conserver la clé reçue, `local_file`, l’instant UTC
   et la date amont éventuelle. Distinguer une observation partielle d’un
   ticket complet et refuser les réponses ambiguës.
2. Inscrire le constructeur dans [`READERS`](src/orkyna/project.py) et
   déclarer une réponse synthétique distincte dans `[readers]` sur une copie.
   Préserver le contrôle d’autorisation avant l’ouverture et le refus
   explicite des lecteurs inconnus. Mettre à jour le contrat de schéma.
3. Étendre [les tests de lecteurs](tests/test_readers.py) et
   [de lecture](tests/test_reading.py) aux succès, erreurs, mauvaises clés,
   provenances, décisions défavorables et au nombre d’ouvertures. Rejouer
   le triage et les témoins de rendu sans toucher aux alias.

## Tester hors ligne

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
```

Les tests bloquent les opérations réseau Python par un crochet d’audit, y
compris dans les sous-processus. Dans les processus qui exécutent la CLI,
ils interdisent le lancement de commandes. Les écritures et créations de
répertoires sont bloquées pour `doctor`, `inspect-issue`, `triage`, `skills`, `eval`,
`render --check` et `render --explain`. Les seuls essais CLI autorisés à écrire sont les rendus
dans leur espace isolé, `sample` dans sa nouvelle destination et les essais
explicites de `map build/update --write-index` limités à la carte de test,
son verrou et son temporaire.
Les tests de diagnostic, de refus préalable et de rendu interdisent aussi
l’ouverture des réponses JSON. Les tests de lecture comptent les ouvertures.
Ces contrôles sont propres aux tests. Ceux-ci modifient uniquement des
copies temporaires, avec un répertoire
personnel vide. L’option `-B` empêche l’écriture de bytecode.
La CI Linux (`.github/workflows/tests.yml`) prépare Python 3.11 et 3.12,
exécute cette suite et vérifie que le répertoire personnel est resté vide.

### Construire et contrôler les distributions

Disposer au préalable de `setuptools>=77.0.3` dans l’interpréteur de
construction, ainsi que de `venv` et `ensurepip` pour la recette. La CI
installe setuptools dans une étape distincte. La [recette](tools/check_distribution.py)
utilise le backend [déclaré](pyproject.toml) sans télécharger de dépendance.
Elle travaille sur des copies temporaires, injecte des fichiers à exclure,
inspecte les archives, compare les identifiants des tests, exécute la suite
extraite, reconstruit la wheel et essaie les deux installations isolément.
Chacune construit une carte de la boutique fictive, la consulte dans
d’autres processus, vérifie le refus Mentor et l’actualise. Elle retire
ensuite la carte avant de rejouer le parcours F08. Elle vérifie aussi le
rendu v2 du même TOML renommé dans deux dossiers indépendants. Le
`sdist` fournit les exemples portables v2 et v3, les jeux d’évaluation F14 et F15
et les parcours F16 et F17. Les deux installations vérifient les lectures locales,
les 15 variantes de simulation, les budgets et les dépendances.
Les deux installations rejouent les bilans et comparaisons v1 et v2 hors des sources.
La wheel et `sample` conservent
uniquement les ressources du projet de triage.
Cette étape reste extérieure à `unittest` et aux processus CLI.
Sous Windows, le lanceur Microsoft Store de Python 3.11 peut rediriger
un environnement imbriqué vers son parent. Avec ce lanceur, laisser
`USERPROFILE` et `LOCALAPPDATA` inchangés au démarrage du pilote pour
qu’il puisse retrouver l’interpréteur de base. La recette isole elle-même
les profils des sous-processus, puis vérifie le préfixe et les dossiers
d’installation avant tout appel à pip.
En cas de refus, relancer la recette avec le chemin explicite de
l’interpréteur CPython classique dans un environnement neuf.

```sh
python3 -B tools/check_distribution.py
PYTHONPATH=src python3 -B tools/measure_codemap_generic.py
```

Pour F13, préparer les wheels de construction et de PyYAML comme dans
la CI. L'indicateur impose le parseur dans les tests des sources. L'option
de distribution l'impose pour l'archive et les deux installations.

```sh
python3 -m pip install --no-index --find-links "$PWD/wheels" "PyYAML==6.0.3"
ORKYNA_REQUIRE_SKILLS=1 PYTHONPATH=src python3 -B -m unittest discover -s tests -v
python3 -B tools/check_distribution.py --skills-wheels "$PWD/wheels"
```

Pour tester F10, préparer séparément les wheels adaptées à l’interpréteur
comme dans la [CI](.github/workflows/tests.yml). Depuis la racine des sources,
dans un environnement de construction isolé, la suite et les installations
suivantes fonctionnent hors ligne.

```sh
python3 -m pip install --no-index --find-links "$PWD/wheels" \
  tree-sitter==0.25.2 tree-sitter-php==0.24.1 tree-sitter-javascript==0.25.0 \
  tree-sitter-typescript==0.23.2 tree-sitter-html==0.23.2
ORKYNA_REQUIRE_WEB=1 PYTHONPATH=src python3 -B -m unittest discover -s tests -v
python3 -B tools/check_distribution.py --web-wheels "$PWD/wheels"
PYTHONPATH=src python3 -B tools/measure_codemap_web.py
```

Le socle sans extra signale les essais web ignorés. La recette web exige les
quatre langages dans la suite extraite et rejoue le trajet dans chacune des
deux installations. Les analyseurs ne sont nécessaires qu’à la construction
et à l’actualisation d’une carte web.

Pour F11, suivre la [préparation des wheels](docs/contracts/mcp.md#préparer-puis-lancer).
Depuis les sources, avec setuptools et les extensions correspondantes déjà
installées dans l’environnement de construction, choisir la commande de
recette adaptée. Les installations de contrôle restent isolées et hors ligne.

```sh
ORKYNA_REQUIRE_MCP=1 PYTHONPATH=src python3 -B -m unittest discover -s tests -p 'test_mcp*.py' -v
python3 -B tools/check_distribution.py --mcp-wheels "$PWD/wheels"
python3 -B tools/check_distribution.py --mcp-wheels "$PWD/wheels" --web-wheels "$PWD/wheels"
```

Chaque recette MCP exige une session stdio avec chaque révision depuis
un répertoire vide pour les deux wheels. La recette combinée construit la
carte web et la carte générique puis les relit avec MCP seul, sans les
grammaires. Pour inclure [Ctags réel dans la recette F17](docs/contracts/codemap.md#vérifier-ctags-réel),
ajouter `--ctags-bin` suivi du chemin absolu du binaire de confiance.

Pour conserver les deux fichiers, utiliser une **copie propre** ou une
extraction neuve, sans ancien `build/` ou `dist/`. Le backend peut créer
des fichiers de travail dans cette copie. L’archive seule permet aussi de
relancer la suite ci-dessus et de reconstruire la wheel.

```sh
python3 -B -c 'from setuptools.build_meta import build_wheel, build_sdist; build_wheel("dist"); build_sdist("dist")'
```

Reprendre le premier essai depuis `dist/` ou transmettre uniquement la
wheel locale. Les sources éditables restent sous `catalog/` et `examples/`.
Le backend en place les sept fichiers sous `orkyna/_sample/` dans la wheel.
Avec `PYTHONPATH=src` seul, utiliser directement le projet de la racine.
`sample` a besoin des ressources de la distribution installée.

## Compatibilité et limites

| Surface | Version ou format | Portée des vérifications |
| --- | --- | --- |
| Distribution | `orkyna 0.0.0` de développement, Python ≥ 3.11, bibliothèque standard à l’exécution | F09 essayé localement sous Windows sur les sources avec 3.11.9 et 3.12.14. Archive et deux installations avec 3.12.14 et setuptools 84.2.1. |
| CI Linux | Matrice 3.11 et 3.12 | Socle, `web`, `mcp`, `web,mcp`, `skills` et les trois extensions ensemble. |
| [Compétences v3](docs/contracts/skills.md) | Découverte, activation et ressource explicite | Lecture locale avec PyYAML 6.0.3. Vérifier la découverte et les droits dans chaque session native. |
| [Évaluation F14 et F15](docs/contracts/evaluation.md) | CLI `eval run/compare/probe`, API Python, schémas v1 et v2 | Notation hors ligne. Codes 0 succès, 1 échec, 2 entrée invalide, 3 incomplet ou non comparable. Essais connectés distincts. |
| [Orchestration F16](docs/contracts/orchestration.md) | CLI `workflow plan/simulate`, API Python, contrats v1 | Une ou deux délégations en lecture seule. Exécution locale injectée et simulation hors ligne. |
| CLI | `orkyna` et `python3 -m orkyna`, `sample`, `doctor`, `inspect-issue`, `triage`, `render` | Installations locales, code 0 en cas de succès, 2 pour un refus, 1 pour une dérive de `render --check`. |
| [Projet](docs/contracts/v1.md) et [lecture](docs/contracts/reading.md) | TOML J0 sans version ou v1, direct historique ou avec ID, enveloppe historique ou v2 | Tests sur fichiers synthétiques. Le catalogue local de `sample` associe `T1` à `Bug`. |
| [Profils v1](docs/contracts/profiles.md) et [v2](docs/contracts/portable.md) | Triage v1 ou rôles autonomes v2, Codex TOML et Copilot `.agent.md` | Témoins F02 et lots vérifiés. Codex a découvert les trois rôles v2 et délégué à chacun. Seule la conception des tests a abouti. [Essais Copilot et confinement à vérifier](docs/contracts/portable.md#relevé-du-1er-janvier-2027). |
| [Diagnostic](docs/contracts/doctor.md) et consultation | Rapports JSON `schema_version=1`. Triage à cinq champs | Cas complets, partiels et refus testés localement. |
| [Memory](docs/contracts/memory.md) | API Python et `InMemoryStore` | Reçus et réconciliation testés sur le même objet éphémère. Aucun format persistant validé. |
| [History](docs/contracts/history.md) | `LocalStore` v1 | Captures, vérification et restauration confirmée sur arbres jetables. Anciens magasins et reprise après redémarrage non vérifiés. |
| [Coordination](docs/contracts/workflow.md) et [reprise](docs/contracts/recovery.md) | F06 et F07, restitution `version=1` | Huit simulations, état en mémoire. Une observation de l’arbre ne confirme pas une publication History. Recontrôler l’autorisation avant toute reprise. |
| [Map](docs/contracts/codemap.md) | CLI `map` et API Python, index et réponses v1 (Python), v2 (web) ou v3 (générique) | Inventaire local, mentions sur demande, déclarations et liens statiques. |
| [MCP](docs/contracts/mcp.md) | `orkyna mcp serve`, SDK 2.4.1, stdio `2025-11-25` et `2026-07-28` | Pilote indépendant sur boutiques fictives, projections `orkyna.mcp.map/1` et `orkyna.mcp.map/2`. Aucun client IA réel qualifié. |

Ces constats ne garantissent pas la stabilité des interfaces. Pour signaler
une dépréciation, préciser dans le contrat et les notes de version la surface
concernée, la version de remplacement, l’échéance envisagée et un exemple de
migration. Conserver les anciens témoins et tester leur lecture ou leur refus
explicite. Migrer une copie, rejouer les diagnostics, les tests et
`render --check`, puis examiner les différences. Conserver la wheel et les
données originales ensemble. Pour revenir en arrière, réinstaller cette
wheel dans un environnement neuf et rouvrir la copie d’origine. Aucune
migration ni restauration n’est lancée automatiquement.

## Licence

Orkyna est distribué sous [licence Apache 2.0](LICENSE) (`Apache-2.0`).
Elle couvre le code, la documentation, les rôles, les configurations,
les exemples et les tests du projet.

Le [registre de provenance](docs/provenance.md) précise l’origine des composants.
