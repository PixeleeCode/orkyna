# Diagnostic de lecture · v1

Depuis la racine, exécuter les [commandes du README](../../README.md).
La sortie humaine résume les observations et les corrections utiles.
Avec `--json`, une fois les arguments analysés, la CLI écrit un objet JSON
sur la sortie standard et laisse la sortie d’erreur vide.

| Code | Signification |
| --- | --- |
| 0 | Lecture permise et prérequis obligatoires satisfaits. Une ressource facultative peut manquer. |
| 2 | Refus ou erreur de configuration. En cas de syntaxe CLI incorrecte, `argparse` peut écrire son propre message sur la sortie d’erreur. |

## Lire le rapport

- `schema_version` est l’entier 1, même pour un projet J0 ou invalide.
  `project` et `reader` désignent la portée demandée. Un identifiant invalide
  est remplacé par `null`. `operation` vaut `issue.read`.
- `resources` recense `config`, `mission`, la réponse du lecteur demandé
  s’il est connu et les autres réponses examinées. `required` indique si l’action en dépend.
  `present` vaut `true` si l’entrée existe, `false` si elle manque et `null`
  si son état est indéterminé ou si le contrôle s’est arrêté avant de l’examiner.
  Un problème de ressource précise son `reason`, l’`action` touchée, par
  exemple `issue.read/envelope`, et la correction suggérée dans `fix`.
- `discovered` concerne uniquement le `client` observé, ici `local-cli`.
  Il vaut `true` si le client a trouvé la déclaration du lecteur approuvé,
  `false` si le lecteur est inconnu ou non déclaré, `null` si le contrôle
  s’est arrêté avant de pouvoir conclure. Une déclaration peut viser un
  fichier absent. La présence d’un fichier ne prouve aucune découverte
  par un autre client.
- Le diagnostic ne consulte ni `profiles.toml` ni les candidats générés.
  Leur absence ou leur dérive n'affecte pas le verdict. Pour comparer les
  candidats aux sources, utiliser [`render --check`](profiles.md).
- `allowed` est le verdict effectif des [contrats v1](v1.md). `reason` est le
  code stable à utiliser dans les tests. `message` est destiné aux personnes.
  `checks` énumère les contrôles dans l’ordre jusqu’à la décision.
  `limits` restreint l’opération à une lecture locale.
- `executed` vaut toujours `false`. Le diagnostic ne construit aucun lecteur,
  ne lit aucun ticket et ne contacte aucun service. [`inspect-issue` et
  `triage`](reading.md) refont la vérification avant d’ouvrir la réponse.
  Par exemple, un fichier présent avec `ok` à `false` peut satisfaire les
  prérequis. Les deux commandes de lecture refusent ensuite son contenu
  avec le motif `application_error`.

## Exemples de sortie

Pour `sample` via `direct`, le code est 0.

```json
{
  "schema_version": 1,
  "project": "sample",
  "reader": "direct",
  "client": "local-cli",
  "operation": "issue.read",
  "discovered": true,
  "allowed": true,
  "reason": "allowed",
  "message": "Prérequis satisfaits.",
  "checks": ["identifiers", "configuration", "paths", "mission", "responses", "policy",
             "client", "central", "project", "role", "mode", "mandate", "adapter", "resources"],
  "limits": ["local_only", "read_only"],
  "resources": {
    "config": {"present": true, "required": true},
    "mission": {"present": true, "required": true},
    "direct": {"present": true, "required": true},
    "envelope": {"present": true, "required": false}
  },
  "executed": false
}
```

Avec `schema_version = 999` à la place de la version 1 sur une copie, le code est 2.

```json
{
  "schema_version": 1,
  "project": "sample",
  "reader": "direct",
  "client": "local-cli",
  "operation": "issue.read",
  "discovered": null,
  "allowed": false,
  "reason": "invalid_version",
  "message": "Utiliser la version entière 1 du schéma.",
  "checks": ["identifiers", "configuration"],
  "limits": ["local_only", "read_only"],
  "resources": {
    "config": {"present": true, "required": true},
    "mission": {"present": null, "required": true},
    "direct": {"present": null, "required": true}
  },
  "executed": false
}
```

## Codes de motif

| Code | Interprétation et action |
| --- | --- |
| `allowed` | Lecture permise. Consulter aussi les éventuelles alertes des ressources facultatives. |
| `invalid_project` | Corriger le nom du projet. |
| `invalid_toml`, `invalid_version`, `unknown_field` | Corriger la syntaxe ou les doublons, la version déclarée ou les champs non admis. |
| `invalid_role`, `mission_empty` | Déclarer le rôle `triage` et renseigner sa mission. |
| `invalid_readers`, `unknown_adapter`, `reader_undeclared` | Fournir une table non vide et déclarer le lecteur approuvé demandé. |
| `invalid_filename`, `ambiguous_response`, `ambiguous_reference` | Utiliser des noms locaux valides et des fichiers distincts. |
| `outside_scope`, `unverified_path` | Rétablir les emplacements autorisés et supprimer les liens sortants ou cycliques. |
| `resource_missing`, `not_regular`, `resource_unavailable`, `unreadable_text` | Restaurer le fichier indiqué, vérifier son type, ses droits d’accès et l’UTF-8 des textes. |
| `invalid_policy` | Limiter la table locale aux deux clés et aux valeurs booléennes prévues. |
| `enforced_override`, `local_grant` | Retirer une dérogation à une interdiction imposée ou un octroi sans permission centrale. |
| `permission_unknown` | Une permission centrale nécessaire n’est pas établie. La lecture reste bloquée. |
| `client_denied`, `central_denied`, `project_denied`, `role_denied`, `mode_denied`, `mandate_denied` | L’origine indiquée interdit l’opération. Vérifier le périmètre de la demande. |
| `adapter_denied` | L’adaptateur préparé ne correspond pas au lecteur demandé. |
