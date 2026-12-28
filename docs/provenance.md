# Provenance du lot F00

| Élément | Origine et usage |
| --- | --- |
| Tickets, formats et résultats attendus | Exemples synthétiques fournis dans la demande F00. Les variantes et les erreurs sont fabriquées localement pour les tests. |
| Guide CAA, rôle, README et configuration | Rédigés pour Orkyna à partir du scénario et des situations fictives de la demande. |
| Cœur, triage, adaptateurs, CLI et tests | Implémentation écrite pour ce lot. Aucun ticket réel, client tiers ou profil personnel n’est utilisé. |
| Exécution et tests | Python 3.11 ou supérieur et sa bibliothèque standard, dont `tomllib`, `json` et `unittest`. Aucune dépendance d’exécution externe. |
| Construction facultative | Projets Python `setuptools` et `wheel` déclarés dans `pyproject.toml`. L’exemple d’installation locale utilise `pip`. |
| Intégration continue | Workflow propre au dépôt. Les actions GitHub `actions/checkout` et `actions/setup-python` préparent le dépôt et l’interpréteur sur Ubuntu. |

Ce relevé décrit les origines connues. Il ne vaut ni choix de licence ni
vérification des droits de diffusion.
