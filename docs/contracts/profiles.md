# Profils de triage · v1

Pour créer librement des rôles à partir d’un seul TOML avec `--profiles`,
consulter les [profils autonomes v2 et la recette des clients](portable.md).

La commande `render --project sample --target codex|copilot|both --out CHEMIN [--check]`
construit des fichiers à relire. La [recette](../../README.md) part de la
racine du dépôt. Le projet, ses déclarations et le catalogue doivent être
présents sous cette racine. Aucune découverte de plugin ni lecture des
réglages personnels n'entre dans la composition.

## Deux déclarations indépendantes

[orkyna.toml](../../examples/sample/orkyna.toml) conserve son
[contrat J0 ou v1](v1.md). Le chargement commun contrôle les lecteurs
déclarés, leurs chemins et les ambiguïtés entre fichiers. Il peut consulter
leurs métadonnées. Le contenu et la présence des réponses JSON n'interviennent
pas dans les instructions. Aucun lecteur n'est construit, aucun ticket n'est
ouvert et aucun triage n'est exécuté.

Le [rôle](../../src/orkyna/policy.py) reste `triage`. Pour chacune de ses
opérations requises, ici `issue.read`, la construction vérifie les restrictions
du mandat de la CLI locale en mode Mentor. Par exemple, `"issue.read" = false`
dans la politique du projet bloque les deux candidats avec `project_denied`.
La vérification s'arrête aux restrictions du mandat. Seules les commandes
de lecture ont un lecteur à vérifier. Les cibles de rendu ne deviennent pas
des clients autorisés. Écrire les candidats est une opération de construction
demandée explicitement, sans effet sur les droits de ce mandat.

Seul `render` charge [profiles.toml](../../examples/sample/profiles.toml).
La version de ce fichier est indépendante de celle du projet. Les tables
et les champs ci-dessous sont obligatoires, même pour une seule cible.
Les autres champs, les doublons TOML et les autres rôles sont refusés.

| Emplacement | Contrat |
| --- | --- |
| Racine | `schema_version` est l'entier 1. `roles` contient uniquement `triage`. |
| `roles.triage.description` | Texte non vide commun aux deux clients. |
| `before`, `after` | Listes ordonnées de règles obligatoires. L'identifiant `court` désigne `catalog/rules/court.md`. |
| `required_skills`, `optional_skills` | Listes ordonnées de compétences. L'identifiant `resume` désigne `catalog/skills/resume.md`. |
| `result_fields` | Liste exacte et ordonnée de J0, `key`, `kind`, `title`, `source`, `write_allowed`. |
| `roles.triage.codex.name` | Alias ASCII commençant par une lettre ou un chiffre, puis lettres, chiffres, `_` ou `-`. Le fichier s'appelle `<name>.toml`. Les noms intégrés `default`, `explorer` et `worker` sont réservés, quelle que soit la casse. |
| `roles.triage.copilot.name` | Nom public alphanumérique Unicode. Espaces intérieurs, `_` et `-` admis après le premier caractère. |
| `roles.triage.copilot.filename` | Un radical local suivi de `.agent.md`. Modifier le nom affiché ne déplace pas le fichier. |

Les identifiants de ressources et radicaux de fichiers suivent
`[a-zA-Z0-9_-]+`. Les périphériques Windows et les noms de fichier de plus
de 255 caractères sont exclus. Les alias et chemins doivent être uniques
par cible après `casefold()`. Les deux listes de règles partagent un espace
de noms, les deux listes de compétences un autre. Une référence répétée
dans le même espace est une erreur, même avec une autre casse.

## Composition commune

Une compétence fournit des instructions. Une capacité désigne une opération.
Aucune des deux ne confère une permission. Les [contrôles de chemins](../../src/orkyna/project.py)
maintiennent chaque texte dans sa racine fixe. Les textes doivent être des
fichiers ordinaires UTF-8 non vides, sans redirection ni lien physique multiple.
Il n'y a pas de recherche dans d'autres répertoires. Une ressource requise
absente empêche le rendu. Une compétence facultative absente ou illisible
est omise avec une alerte sur stderr. Si une liste référence une ressource,
sa racine doit être un répertoire lorsqu'elle existe. Un fichier à la place
de `catalog/skills` provoque donc `not_directory`, même pour une compétence
facultative. Un chemin invalide, un répertoire à la place du fichier ou un
fragment vide reste une erreur.

[La composition](../../src/orkyna/profiles.py) respecte l'ordre suivant.

1. Insérer les règles `before` dans l'ordre déclaré.
2. Insérer une fois [la mission](../../catalog/roles/triage.md).
3. Insérer les règles `after` dans l'ordre déclaré.
4. Ajouter les compétences requises puis les facultatives disponibles, dans l'ordre des listes.
5. Ajouter la restitution JSON des cinq champs. `write_allowed` reste le booléen `false`.

CRLF et CR deviennent LF. Seuls les LF aux extrémités des fragments sont
retirés. Deux LF séparent les blocs et un LF termine le corps. Les espaces,
l'indentation et les lignes internes sont conservés. Deux blocs identiques
après cette normalisation sont refusés. Un changement intentionnel du témoin
requiert une revue des [deux références](../../tests/fixtures) et leur mise
à jour explicite. Les tests les lisent sans les régénérer.

## Adaptateurs et limites des preuves

Les [deux rendus](../../src/orkyna/render.py) reçoivent le même contenu
et chacun son alias. Ils n'accèdent ni au disque ni à l'environnement.
Aucun réglage de modèle n'est accepté dans cette version.

- **Codex** reçoit `codex/orkyna-triage.toml`, avec `name`, `description`
  et `developer_instructions`. Les tests décodent le TOML avec `tomllib`.
  La session parente détermine les permissions et les approbations.
  Le candidat ne déclare pas de `sandbox_mode`. Voir
  [OpenAI, Subagents — Custom agents](https://learn.chatgpt.com/docs/agent-configuration/subagents).
- **GitHub Copilot dans VS Code** reçoit `copilot/orkyna-triage.agent.md`.
  Entre les deux lignes `---`, les seules clés sont `name`, `description`
  et `tools`. Les deux chaînes sont citées et échappées sur une ligne chacune.
  `tools: []` demande zéro outil pour travailler sur les seules données
  fournies. Omettre le champ peut laisser des outils disponibles. Le corps
  Markdown commence après le second délimiteur. Les tests décodent les
  valeurs JSON de ce sous-ensemble fixe et comparent les octets au témoin.
  Ils ne constituent pas une validation générale de YAML. Voir
  [Microsoft, Custom agent file reference](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference)
  et [GitHub, Custom agents configuration](https://docs.github.com/en/copilot/reference/custom-agents-configuration).

Ces trois références de format ont été consultées le 28 décembre 2026.
La prise en charge peut varier avec la version de VS Code, de Copilot ou
de Codex, le type de session et les réglages de découverte. Une recette
distincte dans chaque client devra relever les versions, vérifier la découverte
et le choix du bon agent, inspecter les outils et droits effectifs, puis essayer
un ticket complet, un ticket incomplet et une consigne injectée dans le titre.
Un fichier décodable ne prouve ni le comportement du modèle ni l'isolation.

## Destination et contrôle de dérive

[La livraison](../../src/orkyna/output.py) exige un dossier local dédié.
Choisir un espace de travail hors des sources et des emplacements de
découverte. La racine du dépôt, ses parents, `src`, `catalog`, `examples`,
`tests` et `docs` sont protégés. Les chemins usuels des clients, notamment
`.codex`, `.github`, `.copilot`, `.vscode`, les dossiers de prompts des profils
VS Code et les racines indiquées par `CODEX_HOME` ou `COPILOT_HOME` sont
écartés. La vérification inclut les sous-dossiers et les fichiers de chaque
cible sélectionnée, y compris avec `--check`. Désigner le parent d'une
racine client ne permet donc pas d'y déposer un candidat. Orkyna ne peut
pas identifier un dossier personnalisé de découverte
déclaré dans des réglages qu'il ne consulte pas.

Les liens symboliques et points de réanalyse de sortie sont refusés. Les
profils existants doivent être des fichiers ordinaires sans lien physique
multiple. La livraison vérifie l'identité des répertoires. Sur POSIX, les
opérations s'appuient sur des [descripteurs de répertoire](https://docs.python.org/3.11/library/os.html#dir-fd)
ouverts sans suivre les liens. Sous Windows, [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)
maintient les répertoires ouverts sans autoriser leur retrait ni leur
renommage pendant l'opération. Garder la destination dédiée à une seule
génération à la fois. Ces protections ne bloquent pas toute écriture concurrente.

Toutes les déclarations sont validées et tous les octets sélectionnés sont
calculés avant écriture. Les fichiers sont en UTF-8 sans BOM, avec fins de
ligne LF. Aucun horodatage ni chemin de la machine n'est ajouté. Un ensemble
neuf est préparé à côté de la destination puis livré par renommage. Pour
un dossier déjà vide, les sous-dossiers préparés sont déplacés un par un.
En cas d'échec, Orkyna vérifie l'identité des entrées qu'il a créées et le
contenu des profils déjà livrés avant de les retirer. Il ne supprime que
des répertoires vides. Un ajout tiers, un candidat modifié ou une erreur
de retrait peut laisser des fichiers en place. Le diagnostic
`nettoyage incomplet` et le code 2 invitent alors à examiner la destination.
Un dossier non vide doit correspondre
exactement à la génération demandée. Dans ce cas rien n'est réécrit.
En cas de conflit, choisir une destination neuve.

`--check` recalcule et compare en mémoire, sans créer de dossier ni modifier
de fichier. `both` contrôle toute la destination, y compris les entrées en
trop à la racine. Une seule cible contrôle uniquement son sous-dossier.
Les noms sont comparés avec leur casse exacte et les fichiers octet par
octet. Une entrée inattendue est signalée sans lire son contenu.

| Code | Sens |
| --- | --- |
| 0 | Candidats produits, déjà identiques ou vérification conforme. |
| 1 | `--check` constate un écart. Chaque entrée manquante, modifiée ou inattendue est nommée sur stderr. |
| 2 | Déclaration ou chemin invalide, restriction, conflit de génération ou erreur d'accès. |
