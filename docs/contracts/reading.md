# Lire un ticket · F03

## Trois commandes, une permission

Chaque commande refait les [contrôles v1](v1.md) pour le projet, le
mandat de triage en mode Mentor et le lecteur sélectionné. Un refus
précède la construction du lecteur, la consultation de toute preuve et
l’ouverture du JSON. Aucune commande ne tente l’autre lecteur.

| Commande | Lecture de la réponse | Résultat |
| --- | --- | --- |
| [`doctor`](doctor.md) | Aucune | Prérequis et autorisation. Le rapport v1 conserve `executed: false`. |
| `inspect-issue` | Une | Observation complète ou partielle du ticket exact. |
| `triage` | Une | Ticket complet. Exactement `key`, `kind`, `title`, `source` et `write_allowed`. |

Une consultation ou un triage réussi écrit un objet JSON sur stdout et
rend le code 0. Un refus rend le code 2, laisse stdout vide et donne
sur stderr un motif stable et une explication sans charge utile, chemin
absolu ni pile d’appels. Les [essais du README](../../README.md) sont
indépendants. La CLI ne garde rien entre deux appels.

## Rapport de consultation v1

Exemple pour le témoin direct avec un instant de lecture fictif.

```json
{
  "schema_version": 1,
  "operation": "issue.read",
  "project": "sample",
  "reader": "direct",
  "source_kind": "local_file",
  "read_at": "2026-12-31T10:00:00+00:00",
  "observed_at": null,
  "key": "DEMO-42",
  "kind": "Bug",
  "type_resolution": "label",
  "kind_confirmed": false,
  "title": "Le filtre perd sa sélection",
  "state": "complete",
  "missing_fields": [],
  "write_allowed": false
}
```

Le rapport ne reprend que les champs normalisés. `reader` désigne le
lecteur effectif et correspond à `source` dans le triage. `read_at`
vient de l’horloge injectée. L’attribut facultatif `observed_at` du
ticket principal fournit l’instant amont. Le format accepté est
`AAAA-MM-JJTHH:MM:SS` suivi de `Z` ou d’un décalage `±HH:MM` (heures de
00 à 23, minutes de 00 à 59). Une fraction de seconde de 1 à 6 chiffres
après un point est admise avant le fuseau. Le lecteur vérifie la syntaxe,
le calendrier et l’heure avant la conversion en UTC. Un décalage
`+00:60` ou un séparateur différent de `T` donne `invalid_date`. Une date
absente reste `null`. La date du fichier ne sert jamais de substitut.

Si le titre ou le type utilisable manque, le champ normalisé vaut `null`,
`state` vaut `partial` et `missing_fields` contient `kind`, `title` ou
les deux dans cet ordre. Ainsi, `{"key":"DEMO-42","type_id":"T9","summary":"Bug"}`
donne `type_resolution` égal à `unknown_id` et `missing_fields` égal à
`["kind"]`. Le mot « Bug » dans le titre ne résout rien. Le triage échoue
avec `incomplete_issue`. Une valeur textuelle présente doit être une
chaîne Unicode valide et non vide après examen des espaces. Aucune
conversion d’un nombre, d’un booléen ou de `null` en texte.

## Formats synthétiques acceptés

Les [adaptateurs](../../src/orkyna/adapters.py) décodent uniquement les
emplacements ci-dessous. Le nom de version concerne la réponse JSON.
Le TOML historique J0 et le schéma de projet v1 restent inchangés.

| Réponse | Ticket principal | Clé | Type | Titre |
| --- | --- | --- | --- | --- |
| [Direct historique](../../examples/sample/direct.json) ou [avec ID](../../examples/sample/direct-id.json) | Objet racine sans version | `key` | `type`, `type_id` ou les deux | `summary` |
| [Enveloppe historique](../../examples/sample/envelope.json) | Unique objet de la liste `data`, sans version à la racine | `ref` | `category` | `title` |
| [Enveloppe v2](../../examples/sample/envelope-v2.json) | Même liste, entier `version` égal à 2 et `ok` égal à `true` à la racine | `ref` | `category_id`, avec `category` facultatif | `title` |

- Tout doublon JSON, nombre non fini, JSON illisible ou champ textuel
  invalide provoque `invalid_response`.
- Avant l’extraction, toute présence de `error` (même `null`) ou le
  booléen `ok` à `false` signale `application_error`. Cela vaut à la racine
  et sur le ticket de l’enveloppe. Ailleurs que sur la racine v2, `ok`
  est facultatif. Seul le booléen `true` marque le succès. Une valeur
  mal typée ou son omission en v2 produit `invalid_success`.
- Toute version explicite hors de l’entier 2 de l’enveloppe est refusée
  (`invalid_response_version`). Un `category_id` exige la v2. En v2,
  un libellé isolé donne `invalid_type`. Sans aucun des deux champs de
  type, seule la consultation partielle reste possible. Aucun repli sur
  le format historique.
- La liste doit contenir exactement un objet. Les champs principaux
  des deux formats ne se combinent pas. Une clé extérieure à `data`,
  une seconde identité principale ou une forme hybride donnent
  `ambiguous_ticket`. Les relations et sous-tâches sont ignorées.
  La clé du principal doit être présente (`missing_key`). Les deux cas
  d’usage la comparent à l’identique, espaces et casse compris
  (`key_mismatch`), même avec un lecteur injecté. Si la clé diffère
  et que le titre ou le type manque, les deux commandes donnent la
  priorité à `key_mismatch`. Une erreur applicative reste prioritaire.
- Le JSON ne choisit ni projet, ni lecteur, ni autorité, ni opération.
  `source`, `read_at`, `write_allowed` et tout statut allégué sont sans
  effet. Une date amont mal formée ou sans fuseau produit `invalid_date`.

### Résolution du type

La [CLI](../../src/orkyna/cli.py) fournit uniquement à `sample` la
correspondance fictive de `T1` avec `Bug`. Le constructeur de chaque
lecteur accepte un catalogue distinct. La mission et le cœur ignorent
ces correspondances.

| `type_resolution` | Vérification | Triage si le reste est complet |
| --- | --- | --- |
| `label` | Libellé historique valide. Sa syntaxe suffit à le présenter. | Oui |
| `catalog` | ID résolu dans le catalogue du projet. | Oui |
| `catalog_and_label` | ID résolu et libellé strictement identique. | Oui |
| `missing` | Aucun champ de type. | Non |
| `unknown_id` | ID inconnu, même si un libellé est fourni. | Non |

Seules les deux résolutions par catalogue établissent `kind_confirmed`.
Un libellé qui contredit un ID connu bloque les deux commandes avec
`type_conflict`. Aucun type n’accorde de droit d’écriture.

## Décisions en mémoire

Le [cœur](../../src/orkyna/core.py) conserve les lacunes dans une
`Observation` immuable. Le lecteur strict ne construit un `Issue` qu’à
partir d’une lecture locale complète. `IssueReader.read(key)` et
`triage(key, reader)` conservent leur contrat. Une observation manuelle
garde sa nature `manual` et ne devient pas une lecture locale.

Après la décision de politique, `inspect_issue` et la CLI de triage
vérifient la cible du lecteur injecté. Sa méthode `local_source()` renvoie
un `LocalSource` avec le projet, le nom du lecteur et le chemin configuré,
sans ouvrir le fichier ni consulter le disque. Si la cible manque ou
diffère de celle autorisée, `invalid_provenance` précède toute réutilisation
et tout appel à `observe` ou `read`. Après une redirection dans le TOML,
il faut donc construire le lecteur associé à la nouvelle décision.
La cible annoncée ne constitue pas une preuve de lecture.

Les [décisions](../../src/orkyna/evidence.py) portent sur des objets déjà
disponibles. Elles ne créent ni cache, ni journal, ni fichier temporaire.

- **Lecture locale.** Après autorisation, `inspect_issue` peut recevoir
  une observation précédente, un instant et une durée maximale.
  `reusable` exige la même opération `issue.read`, le même projet,
  la même clé, le lecteur autorisé, la nature `local_file` et les
  champs requis pour l’usage. L’origine doit correspondre au fichier
  résolu sous la racine autorisée. Changer de racine ou rediriger le
  lecteur vers un autre fichier dans le TOML impose une nouvelle lecture.
  Seul l’accès au fichier établit cette origine. Normaliser du texte
  seul ne suffit pas. Les chemins restent internes et la comparaison
  ne consulte pas le disque. Une preuve partielle peut suffire à la
  consultation. Le triage exige une preuve complète. En cas de réutilisation,
  le même objet est rendu sans ouvrir de ticket. Sinon, `observe` est
  appelé une seule fois. La consultation contrôle encore la clé et
  la provenance de l’observation reçue.
- **Fraîcheur.** L’origine est `observed_at` si cet instant est connu,
  sinon `read_at` pour la lecture locale. Il faut
  `origine ≤ read_at ≤ maintenant` et `maintenant − origine < durée maximale`.
  L’expiration exacte suffit à refuser. Réexaminer la preuve ne renouvelle
  aucune date.
- **Statut courant.** `current_status` qualifie uniquement une preuve
  hypothétique `issue.status.current` avec statut, projet et clé exacts,
  source amont habilitée explicitement, date amont connue et fraîcheur
  valide. Aucun fichier local, même relu à l’instant, ne suffit.
- **Préparation.** `missing_for_write` inventorie les lacunes, y compris
  le défaut de confirmation d’un libellé historique. Une liste vide
  ne délivre aucun mandat.
- **Stockage.** `context.store` exige sa propre décision. La
  [politique centrale](../../src/orkyna/policy.py) ne lui accorde aucun
  droit, ni à `issue.status.current`. Mentor exclut tout effet d’écriture.
  `issue.write` reste explicitement interdit.

Les [tests de décision](../../tests/test_evidence.py) utilisent une
horloge fixe et des doubles en mémoire. Les [tests de lecteurs](../../tests/test_readers.py)
et [essais CLI hors ligne](../../tests/test_reading.py) vérifient les
deux traductions, les flux et les ouvertures de fichiers. Ces contrôles
ne valident ni service de tickets ni client IA réel.
