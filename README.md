# Orkyna

[![Licence Apache 2.0](https://img.shields.io/badge/Licence-Apache%202.0-blue.svg)](LICENSE)

Orkyna illustre le triage d’un ticket à partir de deux réponses locales de formes différentes.
Le [guide de conception de la Clean Agent Architecture (CAA)](docs/architecture/caa.md)
explique comment isoler ce qui dépend du fournisseur. Il se lit sans installation.

## Essayer depuis les sources

Depuis la racine du dépôt, dans un shell POSIX, Python 3.11 ou supérieur suffit.
La démo et les tests utilisent la bibliothèque standard, sans réseau, serveur,
modèle, compte ni identifiant. Les tickets sont fictifs.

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

## Ce que fait Orkyna

1. La [CLI](src/orkyna/cli.py) lit [orkyna.toml](examples/sample/orkyna.toml)
   avec `tomllib`. Elle charge le [rôle commun](catalog/roles/triage.md) et
   refuse une mission absente ou vide. Cette consigne reste un texte destiné
   au lecteur. Aucune instruction n’est exécutée à partir du rôle ou du ticket.
2. L’option `--reader` sélectionne une classe du registre explicite `READERS`.
   La configuration associe son nom à un fichier du projet. Les
   [adaptateurs](src/orkyna/adapters.py) traduisent soit les champs
   `key/type/summary` de [direct](examples/sample/direct.json), soit
   `ref/category/title` de l’unique élément de `data` dans
   [envelope](examples/sample/envelope.json).
3. Le [cœur](src/orkyna/core.py) exige des champs textuels non vides.
   Le [cas d’usage](src/orkyna/triage.py) demande une clé exacte au lecteur
   injecté et la compare à la clé reçue. Il conserve la provenance et décide
   `write_allowed: false`. Ce champ ne modifie aucune permission du système.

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
de répertoires et de lancement de commandes. Ces contrôles sont propres aux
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
