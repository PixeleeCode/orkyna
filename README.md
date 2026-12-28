# Orkyna

[![Licence Apache 2.0](https://img.shields.io/badge/Licence-Apache%202.0-blue.svg)](LICENSE)

Orkyna illustre le triage d’un ticket à partir de deux réponses locales de formes différentes.
Le [guide de conception de la Clean Agent Architecture (CAA)](docs/architecture/caa.md)
explique comment isoler ce qui dépend du fournisseur. Il se lit sans installation.

## Essayer depuis les sources

Depuis la racine du dépôt, dans un shell POSIX, Python 3.11 ou supérieur suffit.
La démo et les tests utilisent la bibliothèque standard, sans réseau, serveur,
modèle, compte ni identifiant. Les tickets sont fictifs.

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

### Lire le ticket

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

## Comment la lecture est autorisée

1. La [CLI](src/orkyna/cli.py) lance la [même vérification](src/orkyna/project.py)
   à chaque commande. Elle part du répertoire courant, valide
   [orkyna.toml](examples/sample/orkyna.toml), les chemins résolus et la
   [mission commune](catalog/roles/triage.md). Le projet témoin déclare
   `schema_version = 1`. Le format historique J0 reste accepté sans réécriture.
2. La [décision](src/orkyna/policy.py) vérifie que le client, la politique
   centrale, le projet, le rôle, le mode Mentor et le mandat permettent
   `issue.read`. Le projet peut restreindre cette permission. La mission et
   le ticket restent du texte sans autorité. Les [quatre contrats v1](docs/contracts/v1.md)
   décrivent le schéma et donnent des exemples de règles locales.
3. Après autorisation, seul `triage` construit le lecteur demandé dans le
   registre explicite `READERS`. La perte du fichier de l’autre lecteur est
   signalée par `doctor`. Il n’y a aucune substitution automatique. Les
   [adaptateurs](src/orkyna/adapters.py) traduisent soit les champs
   `key/type/summary` de [direct](examples/sample/direct.json), soit
   `ref/category/title` de l’unique élément de `data` dans
   [envelope](examples/sample/envelope.json).
4. Le [cœur](src/orkyna/core.py) exige des champs textuels non vides.
   Le [cas d’usage](src/orkyna/triage.py) demande une clé exacte au lecteur
   injecté et la compare à la clé reçue. Il conserve la provenance et décide
   `write_allowed: false`. Cette politique est interne à Orkyna. Elle ne
   garantit aucune isolation du système ou d’outils externes.

Pour ajouter un troisième format local, implémenter `IssueReader.read(key)`,
inscrire le lecteur dans `READERS`, déclarer sa réponse fictive dans le projet
et lui appliquer les mêmes tests de contrat. Le rôle et le cas d’usage restent
identiques.

## Tester hors ligne

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
```

Les tests bloquent les opérations réseau Python par un crochet d’audit, y
compris dans les sous-processus. Dans les processus qui exécutent la CLI,
ils interceptent aussi les tentatives d’écriture de fichiers, de création
de répertoires et de lancement de commandes. Les tests de diagnostic et de
refus interdisent aussi l’ouverture des réponses JSON. Ces contrôles sont propres aux
tests. Ceux-ci modifient uniquement des copies temporaires, avec un répertoire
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
