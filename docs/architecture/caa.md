# Clean Agent Architecture (CAA)

**Si la forme de la réponse du service de tickets change demain, quelles parties du système devraient changer avec elle ?**

Supposons que le service renvoie désormais une liste et renomme le champ du titre.
Si le rôle dit « prends le premier élément » et que chaque outil connaît le nom
du champ, il faut corriger la consigne et tous les outils. Une liste de deux
tickets risque même de produire un triage plausible sur le mauvais ticket.

## Séparer les responsabilités

- **Le rôle** décrit la mission. Pour le triage, il s’agit d’identifier le ticket
  demandé, de le présenter avec sa provenance et de rester en lecture seule.
- **Le cas d’usage** prend la décision. Il demande une clé précise, vérifie que
  la réponse correspond et refuse de conclure si l’information est insuffisante.
- **La capacité** dit ce dont cette décision a besoin. Ici, lire un ticket par
  clé doit fournir sa clé réelle, sa catégorie, son titre et sa provenance,
  ou signaler un échec.
- **L’adaptateur** connaît le fournisseur. Il vérifie que la liste contient
  exactement un ticket et traduit les champs dans les termes attendus par le cas d’usage.

Dans un petit projet, il suffit de passer une fonction de lecture au triage.
On peut lui donner une fonction qui lit un exemple local, puis une autre qui
interroge un service. Le triage leur pose la même question. Si le service
renomme un champ, il suffit d’adapter sa traduction et le test correspondant.

Changer de **fournisseur de données** remplace cette fonction et son branchement.
Changer de **client IA** touche la façon de transmettre la mission et d’exposer
les capacités disponibles. Décider qu’une catégorie particulière impose une
escalade modifie la **règle métier** dans le cas d’usage, quel que soit le client.

## Savoir ce qui a été autorisé et vérifié

« Reste en lecture seule » est une **consigne**. La **permission** est contrôlée
si l’environnement refuse effectivement les écritures, y compris via un outil
délégué. Une **preuve d’exécution** précise ce qui a été vérifié, sur quel état
et avec quel résultat. Par exemple, un test peut établir que le triage a refusé
un ticket portant une autre clé. Il ne prouve rien sur les droits d’écriture.

Voici des exemples de politiques possibles. Seul le triage est implémenté à J0.

| Situation fictive | Décision attendue |
| --- | --- |
| Triage en lecture seule | Vérifier la clé et conserver la provenance sans écrire. |
| Analyse approfondie en mode Mentor | Rester en lecture seule, sans écrire de cache ni déléguer une écriture. |
| Correction autorisée sur un fichier | Limiter les modifications à ce fichier et au mandat confié. |
| Code modifié après validation | Rejouer les seuls contrôles dont la preuve a expiré. |
| Revue indépendante exigée mais indisponible | La signaler comme non exécutée. |
| Restauration sans confirmation valable | Suspendre l’écriture et redemander une confirmation sur l’état courant. |

**Question de revue** — Si nous remplacions la source par une fonction qui fournit
les mêmes informations, quel détail du fournisseur nous obligerait encore à
modifier le rôle ou le cas d’usage ?
