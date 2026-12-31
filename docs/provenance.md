# Provenance d’Orkyna

## F00 · Démonstration initiale

| Élément | Origine et usage |
| --- | --- |
| Tickets, formats et résultats attendus | Exemples synthétiques fournis dans la demande F00. Les variantes et les erreurs sont fabriquées localement pour les tests. |
| Guide CAA, rôle, README et configuration | Rédigés pour Orkyna à partir du scénario et des situations fictives de la demande. |
| Cœur, triage, adaptateurs, CLI et tests | Implémentation écrite pour ce lot. Aucun ticket réel, client tiers ou profil personnel n’est utilisé. |
| Exécution et tests | Python 3.11 ou supérieur et sa bibliothèque standard, dont `tomllib`, `json` et `unittest`. Aucune dépendance d’exécution externe. |
| Construction facultative | Le projet Python `setuptools` (version 77.0.3 ou supérieure) construit le paquet. L’exemple d’installation locale utilise `pip`. |
| Intégration continue | Workflow propre au dépôt. Les actions GitHub `actions/checkout` et `actions/setup-python` préparent le dépôt et l’interpréteur sur Ubuntu. |
| Licence | Le fichier [LICENSE](../LICENSE) reprend le [texte officiel publié par l’Apache Software Foundation](https://www.apache.org/licenses/LICENSE-2.0.txt). |

## F01 · Configuration et autorisations

| Élément | Origine et usage |
| --- | --- |
| [Contrats v1](contracts/v1.md), [diagnostic](contracts/doctor.md) et README | Rédigés pour J1 à partir des exigences F01. Les exemples de décision proviennent du projet fictif `sample`. |
| Configuration et politique | Exemple v1 fourni dans la demande F01. Le format J0 des tests reprend le TOML initial. Règles de lecture seule et variantes locales fictives propres à Orkyna. |
| Vérification, décision et CLI | Code écrit pour Orkyna avec la bibliothèque standard. La CLI réutilise le cœur, les adaptateurs et le triage de F00. Aucun service externe ni profil client. |
| Recette | Variantes synthétiques de la configuration, des fichiers et des droits dans des copies temporaires. Doubles de lecteurs et crochets d’audit locaux. |

## F02 · Une mission et deux candidats

| Élément | Origine et usage |
| --- | --- |
| [Mission commune](../catalog/roles/triage.md) et [déclaration de rendu](../examples/sample/profiles.toml) | Mission F00 précisée pour les données fournies. Alias et exemple de schéma tirés de la demande F02. Restitution fondée sur les cinq champs de J0. |
| [Contrat des profils](contracts/profiles.md) | Formats décrits à partir des références officielles OpenAI, Microsoft et GitHub citées dans le contrat, consultées le 28 décembre 2026. Aucun fichier client importé. |
| Construction, comparaison et tests | Code propre à Orkyna en Python standard. Les vérifications réutilisent les contrats F01. Les [témoins](../tests/fixtures) sont synthétiques et conservés hors des dossiers de découverte. |
| Portée de la recette | Candidats locaux et copies temporaires. Aucun essai dans un client réel, aucune modification de réglages personnels, aucune donnée de ticket utilisée pour composer les consignes. |

## F03 · Lecture et provenance du ticket

| Élément | Origine et usage |
| --- | --- |
| [Direct avec ID](../examples/sample/direct-id.json) et [enveloppe v2](../examples/sample/envelope-v2.json) | Variantes fictives de `DEMO-42` fournies dans la demande F03. La table de démonstration `T1` vers `Bug` est injectée par la CLI pour `sample`. Les deux témoins F00 restent inchangés. |
| [Contrat de lecture](contracts/reading.md), lecteurs et consultation | Code et documentation propres à Orkyna. Les champs, dates de test, catalogues secondaires et cas de refus sont synthétiques. Aucun contrat d’un fournisseur externe n’est revendiqué. |
| Portée des vérifications | Les tests locaux contrôlent les décisions en mémoire, les fichiers temporaires et la CLI Python. Les observations amont des tests ne proviennent d’aucun service. Aucun statut courant, droit d’intervention ou comportement d’un client IA réel n’est attesté. |

## F04 · Memory

| Élément | Origine et usage |
| --- | --- |
| [Contrat Memory](contracts/memory.md) et [module Python](../src/orkyna/memory/) | Ajoutés ensemble dans la révision Git `a4baf1ef93df28e7dc544e36f3488860352305a5`. Le service gère les portées de rappel, les archives et les reçus de consolidation. Le magasin est en mémoire. |
| [Tests du service](../tests/test_memory.py), [statuts](../tests/test_memory_status.py) et [magasin](../tests/test_memory_store.py) | Même révision. Témoins locaux, observations de lecture et interruptions simulées. L’historique disponible ne permet pas d’attribuer séparément le texte de la demande d’origine ni d’établir une provenance externe des scénarios. |

## F05 · History

| Élément | Origine et usage |
| --- | --- |
| [Contrat History](contracts/history.md), [format v1 et stockage local](../src/orkyna/history/) | Introduits dans la révision Git `4c1484941dc6c1ccce432041131f1cc6d708f421`. Le service capture des fichiers sélectionnés et vérifie les points avant une restauration confirmée. |
| [Essais de capture et restauration](../tests/test_history.py) et [contrat de stockage](../tests/test_history_store.py) | Même révision. Arbres temporaires et modifications fabriquées pour les essais. L’origine amont de la spécification et des exemples au-delà des fichiers de ce commit reste à établir. |

## F06 · Coordination simulée

| Élément | Origine et usage |
| --- | --- |
| [Contrat du workflow](contracts/workflow.md), [API et simulateur](../src/orkyna/workflow/) | Implémentation Python standard pour les exigences F06, F06a et F06b de la fiche J06 v1.2. Les rôles, mandats, acteurs, versions locales et réponses de la recette sont fictifs. |
| [Démonstration](../src/orkyna/workflow/demo.py) | Les trois parcours de `DEMO-42` utilisent des observations préparées en mémoire. Les points et les preuves de la démo sont synthétiques. Aucun modèle, service, profil ou agent tiers n’intervient. |
| [Intégration locale](../tests/test_workflow_integration.py) | Réutilisation des contrats Orkyna de [lecture](contracts/reading.md), [Memory](contracts/memory.md) et [History](contracts/history.md). Tests sur les exemples du dépôt, un magasin éphémère et des arbres jetables. |

## F07 · Restitution et reprise en mémoire

| Élément | Origine et usage |
| --- | --- |
| [Rapport et reprise](contracts/recovery.md) | Code Python standard et contrat rédigés pour la fiche J07 v1.2. Les statuts traduits dans les tests sont fictifs. Aucun vocabulaire de projet consommateur n’est fourni. |
| [Cinq simulations](../src/orkyna/workflow/recovery_demo.py) | Les faits, les points, les acteurs et l’horloge viennent du scénario F06. Les pertes d’accusé, les variations de la suite et les observations contradictoires sont synthétiques. |
| [Intégration locale](../tests/test_workflow_recovery_local.py) | Les tests réutilisent les doubles d’autorisation F04 et F05, un magasin mémoire éphémère et un arbre jetable. Les vérifications locales ne démontrent aucune intégration à un client distant. |

## F08 · Essai hors dépôt

| Élément | Origine et usage |
| --- | --- |
| [Commande sample](../src/orkyna/sample.py) et [tests](../tests/test_sample.py) | Développés pour le lot J08 du plan v1.3, sur la base de F07 (`19196df`). La création réutilise les contrôles de destination de F02 et la bibliothèque standard. |
| [Conditionnement](../pyproject.toml) et [manifeste](../MANIFEST.in) | La wheel reprend la mission commune et les six fichiers du projet fictif des lots F00 à F03. L’archive source ajoute notamment les contrats et les deux témoins F02. Aucun fichier de réglage personnel n’est requis. |
| [Recette](../tools/check_distribution.py) | Les sentinelles et les modifications de test sont fabriquées en répertoires temporaires. Les résultats de référence viennent des sources testées. Setuptools construit les archives, `venv` et `pip` isolent les essais. La préparation des outils en CI précède la recette hors ligne. |

## F09 · Cartographie locale

| Élément | Origine et usage |
| --- | --- |
| [Map](../src/orkyna/codemap/) et [contrat](contracts/codemap.md) | Développés pour la fiche J09 F09 v1.3, sur la référence F08 `8dc18ac4`. L’analyse repose sur `ast` et la bibliothèque standard. Le stockage reprend les contrôles de répertoires de `output.py`. |
| [Boutique](../tests/codemap_fixture.py) et [mesure](../tools/measure_codemap.py) | Sources fictives fournies avec la fiche. Les fichiers supplémentaires, mutations et références Git de test sont synthétiques. Aucun code de projet consommateur ni donnée réelle n’entre dans les archives. |
| [Distribution](../tools/check_distribution.py) | Même fabrique pour les deux installations. La carte locale est retirée avant les essais historiques. Aucun index préconstruit ni profil installé. |

## F10 · Cartographie web

Les [adaptateurs Map](../src/orkyna/codemap/), la résolution, les tests et
les contrôles de distribution prolongent F09 (`72c49dee`). Les dix fichiers
de la [boutique web](../tests/codemap_web_fixture.py) viennent de la fiche J10
v1.4. Les variations et le corpus de charge sont synthétiques. L’analyse
des [composants Vue](https://vuejs.org/api/sfc-spec.html) combine la structure
HTML avec l’analyse séparée des scripts et des expressions.

Versions de l’extra `web` vérifiées sur les wheels Windows x86-64 pour
CPython 3.11.9 et 3.12.14. Les licences proviennent des métadonnées et des
fichiers de licence des distributions tierces. Orkyna ne redistribue aucune
de ces bibliothèques dans ses archives.

| Distribution | Licence | Interface utilisée |
| --- | --- | --- |
| [tree-sitter 0.25.2](https://pypi.org/project/tree-sitter/0.25.2/) | MIT | `Parser(Language(...))`, analyse en mémoire et positions en octets |
| [tree-sitter-php 0.24.1](https://pypi.org/project/tree-sitter-php/0.24.1/) | MIT | `language_php()`, ABI 15, pages mixtes |
| [tree-sitter-javascript 0.25.0](https://pypi.org/project/tree-sitter-javascript/0.25.0/) | MIT | `language()`, ABI 15 |
| [tree-sitter-typescript 0.23.2](https://pypi.org/project/tree-sitter-typescript/0.23.2/) | MIT | `language_typescript()`, ABI 14 |
| [tree-sitter-html 0.23.2](https://pypi.org/project/tree-sitter-html/0.23.2/) | MIT | `language()`, ABI 14, structure SFC |

## F11 · Serveur MCP local

L’[adaptateur](../src/orkyna/mcp_server/) et le [pilote de recette](../tests/mcp_client.py)
prolongent F10 (`2255ebcc`) à partir de la fiche J11 v1.5 et des deux
boutiques synthétiques. Le pilote reprend les assertions de la fiche et
contrôle le protocole sans importer le SDK. Références utilisées pour les
deux révisions de MCP, en complément des schémas de la distribution installée.

| Révision | Références et interfaces |
| --- | --- |
| 2025-11-25 | [Initialisation](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) et [outils](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) |
| 2026-07-28 | [Versions](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning), [découverte](https://modelcontextprotocol.io/specification/2026-07-28/server/discover), [stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio) et [outils](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) |

L’extra `mcp` utilise le [SDK Python officiel 2.4.1](https://pypi.org/project/mcp/2.4.1/)
et ses [types 2.4.1](https://pypi.org/project/mcp-types/2.4.1/) sous licence
MIT. `mcp.types.methods` valide les messages pour chaque révision. Le cadrage
local permet de borner les octets avant le décodage et après la sérialisation
sans créer de paire de sockets. Aucune bibliothèque tierce n’est incluse
dans les archives Orkyna.

Licences relevées dans les métadonnées des wheels installées par cet extra
sous Windows x86-64, Python 3.11.9 et 3.12.14. Les dépendances transitives
peuvent varier lors d’une autre préparation.

| Licence déclarée | Distributions transitives |
| --- | --- |
| MIT | annotated-types, anyio, attrs, h11, jsonschema, jsonschema-specifications, mcp-types, pydantic, pydantic-core, PyJWT, referencing, rpds-py, truststore, typing-inspection |
| MIT-0 | cffi |
| BSD-3-Clause | click, httpcore2, idna, pycparser, sse-starlette, starlette, uvicorn |
| BSD-3-Clause AND MIT | httpx2 |
| Apache-2.0 | opentelemetry-api, python-multipart |
| Apache-2.0 OR BSD-3-Clause | cryptography |
| PSF, PSF-2.0 | pywin32 (Windows), typing-extensions respectivement |

Les contributions propres à Orkyna sont distribuées sous licence Apache 2.0
(`Apache-2.0`). Les outils et services tiers conservent leurs conditions
respectives. Ce relevé ne certifie pas les droits de diffusion de contenus tiers.
