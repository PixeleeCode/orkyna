# Orkyna

[![Licence Apache 2.0](https://img.shields.io/badge/Licence-Apache%202.0-blue.svg)](LICENSE)

Orkyna illustre le triage d’un ticket à partir de deux réponses locales de formes différentes.
La même [mission](catalog/roles/triage.md) produit aussi deux profils à examiner
pour Codex et GitHub Copilot dans VS Code, sans installer ni lancer ces clients.
Le [guide de conception de la Clean Agent Architecture (CAA)](docs/architecture/caa.md)
explique comment isoler ce qui dépend du fournisseur. Il se lit sans installation.

## Essayer depuis les sources

Depuis la racine du dépôt, dans un shell POSIX, Python 3.11 ou supérieur suffit.
La démo et les tests utilisent la bibliothèque standard, sans réseau, serveur,
modèle, compte ni identifiant. Les tickets sont fictifs.

### Coordonner des tâches avec des preuves

La [recette F06](docs/contracts/workflow.md) montre comment le coordinateur
choisit une tâche, contrôle le mandat et attend la preuve de son exécution.
Elle est indépendante des quatre commandes de la CLI.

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

`render` travaille sur les instructions du projet. Il ne demande ni lecteur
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

Pour ajouter un troisième format local, décrire la cible du lecteur sans
accès disque avec [`IssueObserver.local_source()`](docs/contracts/reading.md),
implémenter `IssueReader.read(key)` et `IssueObserver.observe(key)` avec la même normalisation,
inscrire le lecteur dans `READERS`, déclarer sa réponse fictive dans le projet
et lui appliquer les mêmes tests de contrat. Le rôle et le cas d’usage restent
identiques.

## Tester hors ligne

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
```

Les tests bloquent les opérations réseau Python par un crochet d’audit, y
compris dans les sous-processus. Dans les processus qui exécutent la CLI,
ils interdisent le lancement de commandes. Les écritures et créations de
répertoires sont bloquées pour `doctor`, `inspect-issue`, `triage` et
`render --check`. Seuls les essais de génération peuvent écrire dans un
espace de construction isolé.
Les tests de diagnostic, de refus préalable et de rendu interdisent aussi
l’ouverture des réponses JSON. Les tests de lecture comptent les ouvertures.
Ces contrôles sont propres aux tests. Ceux-ci modifient uniquement des
copies temporaires, avec un répertoire
personnel vide. L’option `-B` empêche l’écriture de bytecode.
La [CI Linux](.github/workflows/tests.yml) prépare le dépôt et Python 3.11
et 3.12 avec les actions GitHub, puis exécute les tests hors ligne.

## Utiliser la commande après installation locale

L’installation est facultative. Dans un environnement virtuel actif disposant
déjà de `pip` et de `setuptools>=77.0.3`, cette installation utilise uniquement
le projet local. La version minimale de `setuptools` indiquée dans
[pyproject.toml](pyproject.toml) concerne uniquement la construction du paquet.

```sh
python3 -m pip install --no-index --no-build-isolation --no-deps .
orkyna doctor --project sample --reader direct --json
orkyna inspect-issue --project sample --reader direct --key DEMO-42
orkyna triage --project sample --reader direct --key DEMO-42
```

La commande installée et `python3 -m orkyna` appellent toutes deux
`orkyna.cli:main`. Dans les deux cas, rester à la racine du dépôt pour accéder
au catalogue et au projet d’exemple. La documentation n’est jamais chargée.

## Licence

Orkyna est distribué sous [licence Apache 2.0](LICENSE) (`Apache-2.0`).
Elle couvre le code, la documentation, les rôles, les configurations,
les exemples et les tests du projet.

Le [registre de provenance](docs/provenance.md) précise l’origine des composants.
