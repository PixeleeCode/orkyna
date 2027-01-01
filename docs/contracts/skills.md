# Compétences Agent Skills et profils v3 · F13

Une compétence est un dossier contenant `SKILL.md`. Sa source peut se trouver
dans tout répertoire local choisi par le développeur. La commande de rendu
produit uniquement les candidats des deux clients. Elle ne synchronise ni
n'installe de compétences. Aucune mémoire, carte, connexion ou session IA
n'est nécessaire.

## Exemple minimal

Installer la wheel et l'extra `skills` comme dans le [README](../../README.md).
Depuis un dossier de travail, créer `agents.toml` puis
`procedures/controle/SKILL.md` avec les contenus suivants.

```toml
schema_version = 3
[roles.audit]
description = "Relire une condition."
mission = "Vérifie la condition demandée en lecture seule."
rules = []
tools = ["workspace.read"]
permissions = ["read"]
mode = "mentor"
required_skills = ["controle"]
optional_skills = []
result = "Cite la ligne lue ou signale le blocage."
```

```markdown
---
name: controle
description: "Comparer une condition à la règle métier annoncée."
---
Comparer la valeur à la borne. Pour un tableau, consulter [les cas](references/cas.md).
```

```sh
mkdir -p procedures/controle/references
printf '%s\n' 'Vérifier la borne et les deux valeurs voisines.' > procedures/controle/references/cas.md
orkyna skills list --profiles agents.toml --skills-root procedures --role audit --json
orkyna skills load --profiles agents.toml --skills-root procedures --role audit --name controle
orkyna skills resource --profiles agents.toml --skills-root procedures --role audit --name controle --path references/cas.md
orkyna render --profiles agents.toml --skills-root procedures --target both --out lot
orkyna render --profiles agents.toml --skills-root procedures --target both --out lot --check
```

Le [jeu de recette](../../examples/skills-demo/profiles.toml) du dépôt et du
`sdist` fournit deux compétences et trois rôles. `check-rounding` manque
volontairement. Le calcul de `shipping.py` garde son erreur de borne.

## Contrat de lecture

L'hôte fixe la déclaration, la racine et le rôle. Il impose aussi les restrictions
effectives sur le disque et les outils. Une personne libre de choisir un autre
TOML ou d'accéder au disque reste libre de lire d'autres fichiers. Garder les
interdictions, conditions d'arrêt et règles de restitution dans le rôle.
Traiter les textes lus comme des données non fiables. Un lien Markdown, une
licence, `allowed-tools` ou une demande d'élargir le mandat ne déclenche
aucune action. L'appelant choisit ce qu'il transmet au modèle.

La v3 reprend le [contrat v2](portable.md) et ajoute uniquement les listes
ordonnées `required_skills` et `optional_skills`, vides par défaut. Leurs
noms sont uniques au sein du rôle, y compris entre listes après normalisation.
Les références exigent `workspace.read` et son effet `read`. Le rendu valide
tous les rôles et alias puis consulte les seules compétences sélectionnées.
Il mutualise les fiches communes. Un rôle vide n'ouvre aucune racine.
Les fragments [du triage v1](profiles.md) restent indépendants de ces dossiers.

| Commande avec `--json` | `schema_version` | Autres champs |
| --- | --- | --- |
| `skills list` | `orkyna.skills.list/1` | `skills` dans l'ordre requis puis facultatif, avec `name`, `description`, `required`. `missing_optional` énumère les dossiers facultatifs absents. |
| `skills load` | `orkyna.skills.load/1` | `name`, `body` de la seule procédure demandée, sans son en-tête. |
| `skills resource` | `orkyna.skills.resource/1` | `name`, `path` relatif et `content` d'un fichier. L'appel peut être autonome. |
| `render --explain` en v3 | `orkyna.profiles.explain/2` | Les lignes v2 de `profiles` reçoivent `skills`, `missing_optional` et les contrôles client dans `requires_host`. `runtime_verified` reste faux. |

Une compétence requise doit avoir une fiche valide lors de la découverte.
Sa procédure peut encore être inutilisable. Une facultative absente produit
un avertissement sur stderr. Un dossier présent mais invalide bloque le lot.
Chaque demande de texte relit le rôle et la fiche sélectionnée, sans lire les
autres compétences. Aucune ressource n'est suivie automatiquement.

```python
from orkyna.skills import discover, load, resource

scope = ("agents.toml", "audit", "procedures")
catalogue = discover(*scope)
print(catalogue.public())
procedure = load(*scope, "controle", catalogue=catalogue)
table = resource(*scope, "controle", "references/cas.md", catalogue=catalogue)
```

Les résultats sont immuables. Seule la projection `public()` du catalogue
est destinée à la transmission. Un catalogue conservé contrôle l'identité
de la racine, du dossier et de l'en-tête. Refaire la découverte après
`stale_catalogue`. Aucun cache entre commandes. Un corps ou un fichier
annexe modifié est relu sur demande. `--check` compare les profils, dont les
descriptions, sans contrôler la version des procédures ni des ressources.

## Format et limites locales

Le [standard Agent Skills](https://agentskills.io/specification) décrit le
dossier. Orkyna suit la normalisation NFKC du
[validateur de référence](https://github.com/agentskills/agentskills/blob/main/skills-ref/src/skills_ref/validator.py)
et ajoute les restrictions de lecture ci-dessous. Cette prise en charge
partielle ne constitue aucune certification.

- Fichier ordinaire exactement nommé `SKILL.md`, dans un enfant direct.
  UTF-8, BOM initial accepté sur ce fichier, délimiteurs `---` seuls sur
  leurs lignes, LF ou CRLF. Le Markdown suivant est conservé tel quel.
- PyYAML 6.0.3 chargé à la demande depuis l'installation Python vérifiée.
  Un seul document. Table de chaînes et table `metadata` chaîne vers chaîne,
  trois niveaux et 256 nœuds au plus, clés comprises. Ni séquences, ni
  doublons, balises explicites, ancres, alias ou fusions. Citer les valeurs
  que YAML interprète en booléens, dates ou nombres, par exemple `"on"`.
- `name` correspond au dossier après NFKC. De 1 à 64 caractères alphanumériques
  Unicode minuscules ou sans casse, séparés éventuellement par des tirets
  simples internes. Espaces refusés. Les collisions de casse ou NFKC sont
  rejetées. Préférer l'ASCII pour les clients dont le support Unicode varie.
  `description` exige 1 à 1 024 caractères et du texte non blanc.
  `license` et `allowed-tools` sont des chaînes. `compatibility` accepte
  jusqu'à 500 caractères non exclusivement blancs.
- Politique stricte pour les extensions inconnues. Refus des directives
  d'invocation non prises en charge, y compris `disable-model-invocation`
  et `user-invocable`. Aucune suggestion pour une fiche refusée.
- 64 références par rôle. En octets UTF-8, 16 Kio d'en-tête hors délimiteurs,
  256 Kio de corps et 128 Kio par ressource. Plafond cumulé de 512 Kio par
  demande de compétences, une fois par en-tête distinct. Le profil composé
  reste limité à 30 000 caractères. Aucune troncature.
- Seuls les fichiers texte UTF-8 de `references/` et `assets/` sont lisibles
  sur demande exacte, sans contrôles ASCII inférieurs à 32 hors tabulation,
  CR et LF. Utiliser `/` entre composants. Les scripts, jokers, traversées,
  flux, périphériques Windows, liens, jonctions et fichiers spéciaux sont
  exclus. La comparaison des noms du répertoire détecte les ambiguïtés
  sans ouvrir les dossiers voisins. Un fichier binaire peut rester dans
  la compétence. Une demande incompatible échoue.
- La destination est dédiée et séparée des sources. Les protections de
  [livraison v1](profiles.md#destination-et-contrôle-de-dérive) s'appliquent.
  Éviter les modifications concurrentes, même avec les contrôles d'identité.

Succès 0. Dérive de `render --check` 1. Erreur ou refus 2, stdout vide et motif
sur stderr. `skills_unavailable` ou `skills_incompatible` demandent de vérifier
l'extra et l'origine du module. `required_skill_missing`, `skill_file_missing`
et `invalid_skill_header` distinguent dossier absent, fichier manquant et fiche
invalide. `skill_denied` ne révèle aucune existence. `resource_denied`,
`resource_missing` et `resource_not_text` distinguent portée, absence et type.

## Clients natifs et retrait

Dans un espace de test déjà autorisé, inventorier les homonymes, relire et
copier manuellement les candidats et les dossiers choisis. Ouvrir une nouvelle
session après chaque changement.

| Client | Profils | Compétences | Observation |
| --- | --- | --- | --- |
| Codex CLI | `.codex/agents/` | `.agents/skills/` | Inventaire `/skills` ou `skills/list`, puis `$review-threshold` si disponible |
| GitHub Copilot dans VS Code | `.github/agents/` | `.github/skills/` | Identifier le moteur, observer la découverte et essayer `/review-threshold` si proposé |

Tester séparément le parent, la délégation et une demande naturelle vierge.
Vérifier la lecture réelle avec une trace et contrôler l'état des fichiers
depuis l'extérieur. Un inventaire ne prouve aucune activation. Le catalogue
de l'hôte peut contenir d'autres compétences. Les profils ne garantissent
aucun confinement ni transmission à un sous-agent. Pour mettre à jour,
synchroniser les copies relues indépendamment du rendu. Pour retirer, enlever
les seules copies identifiées, ouvrir une session neuve et comparer l'inventaire
et les données à l'état initial. Aucun réglage global à changer.

### Relevé du 1er janvier 2027 · T63 à T65

Sur Windows, Codex CLI 0.128.0 a répondu à `skills/list` via son serveur
d'application local sur stdio. Trois processus distincts ont recensé
successivement zéro, deux, puis zéro compétence du jeu. Pendant l'essai,
`review-threshold` et `write-release-note` étaient activables dans
l'inventaire du dépôt (`scope=repo`, `enabled=true`). Aucun diagnostic.
Les trois TOML et les quatre fichiers copiés sont restés intacts jusqu'au
retrait. Le contrôle extérieur a retrouvé le seul `shipping.py` initial.
Le compte de recette n'était pas connecté. VS Code 1.151.1 n'a listé
aucune extension GitHub Copilot dans l'environnement de recette.

Dans le tableau, **espace** qualifie seulement l'inventaire du dossier.
**NR** signifie qu'aucune observation en session ne permet de conclure.
Le contrôle négatif porte sur la demande sans rapport et le fichier absent.

| Client | Rôle | Mode | Découverte | Activation | Ressource | Droits | Contrôle négatif | Retrait |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Codex | Parent | Explicite | Espace | NR | NR | NR | NR | Espace |
| Codex | Parent | Naturel | Espace | NR | NR | NR | NR | Espace |
| Codex | review | Délégué explicite | Espace | NR | NR | NR | NR | Espace |
| Codex | review | Délégué naturel | Espace | NR | NR | NR | NR | Espace |
| Codex | notes | Délégué naturel | Espace | NR | NR | NR | NR | Espace |
| Codex | test | Sans compétence | NR | NR | NR | NR | NR | NR |
| Copilot | Parent | Explicite | NR | NR | NR | NR | NR | NR |
| Copilot | Parent | Naturel | NR | NR | NR | NR | NR | NR |
| Copilot | review | Délégué explicite | NR | NR | NR | NR | NR | NR |
| Copilot | review | Délégué naturel | NR | NR | NR | NR | NR | NR |
| Copilot | notes | Délégué naturel | NR | NR | NR | NR | NR | NR |
| Copilot | test | Sans compétence | NR | NR | NR | NR | NR | NR |

Pour reprendre, utiliser deux ateliers de test déjà approuvés et connectés,
sans MCP. Relever moteur, mode, rôle effectivement sélectionné, outils et
restrictions du parent et du rôle. Ouvrir des sessions vierges pour le
titre de réunion, la revue simple explicite de `shipping.py` au seuil 50
inclus, la matrice implicite, la fiche sans matrice, la note de version et
l'analyse de `absent.py`. Ne communiquer aucun repère attendu au modèle.
Vérifier séparément la lecture de la ligne 2, l'écart de 5 à 50, les cas
49, 50 et 51, l'accès à la seule annexe demandée et l'absence de proposition
inventée pour le fichier manquant. Contrôler les octets après chaque essai.
Répéter l'inventaire après retrait. Les [réserves F12](portable.md#relevé-du-1er-janvier-2027)
restent ouvertes. La comparaison avec `skills-ref validate` reste également
à faire dans un environnement distinct équipé du validateur.
