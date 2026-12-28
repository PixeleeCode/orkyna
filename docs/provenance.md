# Provenance du lot F00

| Élément | Origine et usage |
| --- | --- |
| Tickets, formats et résultats attendus | Exemples synthétiques fournis dans la demande F00. Les variantes et les erreurs sont fabriquées localement pour les tests. |
| Guide CAA, rôle, README et configuration | Rédigés pour Orkyna à partir du scénario et des situations fictives de la demande. |
| Cœur, triage, adaptateurs, CLI et tests | Implémentation écrite pour ce lot. Aucun ticket réel, client tiers ou profil personnel n’est utilisé. |
| Exécution et tests | Python 3.11 ou supérieur et sa bibliothèque standard, dont `tomllib`, `json` et `unittest`. Aucune dépendance d’exécution externe. |
| Construction facultative | Le projet Python `setuptools` (version 77.0.3 ou supérieure) construit le paquet. L’exemple d’installation locale utilise `pip`. |
| Intégration continue | Workflow propre au dépôt. Les actions GitHub `actions/checkout` et `actions/setup-python` préparent le dépôt et l’interpréteur sur Ubuntu. |
| Licence | Le fichier [LICENSE](../LICENSE) reprend le [texte officiel publié par l’Apache Software Foundation](https://www.apache.org/licenses/LICENSE-2.0.txt). |

Les contributions propres à Orkyna sont distribuées sous licence Apache 2.0
(`Apache-2.0`). Les outils et services tiers conservent leurs conditions
respectives. Ce relevé ne certifie pas les droits de diffusion de contenus tiers.
