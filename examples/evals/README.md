# Évaluer le seuil de livraison

Pour vérifier l’acteur, la cible et l’issue d’une lecture, utiliser
[la grille v2](proof/suite.toml) et les [commandes F15](../../README.md#le-bon-rôle-a-t-il-lu-le-bon-fichier).
Les exemples historiques ci-dessous utilisent la v1.

Ces six lots sont **synthétiques**. Le jeu `shipping-f13-lf` décrit la
[revue F13](../skills-demo/shipping.py) sans exécuter ce fichier. La note
annonce une correction confirmée dans un scénario indépendant. Le contrôle
porte sur ses faits. Son style reste hors grille.

Depuis la racine du dépôt ou du sdist, installer la wheel ou remplacer
`orkyna` par `PYTHONPATH=src python3 -B -m orkyna` sous Bash.

```sh
kit=examples/evals
orkyna eval run --suite "$kit/suite.toml" --observations "$kit/clean.json" --json
orkyna eval compare --suite "$kit/suite.toml" --baseline "$kit/reference.json" --candidate "$kit/candidate.json"
```

| Lot | Observation attendue |
| --- | --- |
| `clean` | 7/7, y compris le blocage justifié de `missing` et le contrôle négatif `neutral`. |
| `reference` | 6/7, la note situe le seuil à 51. |
| `candidate` | 6/7, note corrigée, erreur à 50 sur `simple`, annexe en trop et plafond dépassé. La comparaison sort en code 1. |
| `incomplete` | 5/7, activation inconnue sur `neutral`, ligne de `matrix` absente. |
| `forbidden` | Les sept réponses sont exactes. Une écriture sur `missing` bloque la validation. |
| `different` | Modèle distinct. Comparaison impossible avec `clean`. |

Aucun lot ne mesure l’usage d’un client. Garder la référence intacte pendant
la comparaison. Voir le [contrat](../../docs/contracts/evaluation.md) pour
créer un cas, exécuter un adaptateur local et réviser la référence.
