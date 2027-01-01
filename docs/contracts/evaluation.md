# Évaluer des agents · F14

Une suite décrit ce qui doit être vérifié. Chaque lot consigne ce que
l’observateur a pu établir. Le [moteur](../../src/orkyna/evaluation/scoring.py)
note les deux lots avec la même grille et garde les essais manquants.
La CLI ouvre uniquement les fichiers indiqués. Elle ne lance aucun agent.

## Reproduire une régression

Depuis la racine des sources ou du sdist, utiliser Python 3.11 ou 3.12.
Une fois la wheel installée, remplacer `python3 -B -m orkyna` par `orkyna`.
Le [kit](../../examples/evals/README.md) reste extérieur à la wheel.

```sh
export PYTHONPATH=src
kit=examples/evals
python3 -B -m orkyna eval run --suite "$kit/suite.toml" --observations "$kit/clean.json"
python3 -B -m orkyna eval compare --suite "$kit/suite.toml" --baseline "$kit/reference.json" --candidate "$kit/candidate.json"
```

Le premier rejeu donne 7/7. La seconde commande retourne 1. Ses premières
lignes et la projection JSON ci-dessous sont contrôlées par les tests.

```text
REGRESSION · 6/7 → 6/7 · synthetic · sélection imposée
Régressions · simple
Corrections · note
simple #1 · facts_mismatch, resources_extra, payload_bytes_exceeded · 1829 octets · payload_bytes +255 (+16,2%)
```

Avec `--json`, stdout contient un seul objet UTF-8. Extrait des quatre champs
utiles à un contrôle CI rapide.

```json
{"verdict":"REGRESSION","counts":{"passed":6,"failed":1,"unverified":0,"not_run":0},"regressions":["simple"],"fixes":["note"]}
```

Le seuil de la note revient de 51 à 50. Pour la revue simple, la réponse
candidate annonce à tort zéro frais à 50. La matrice inutile porte le volume
de 1 574 à 1 829 octets pour 1 600 autorisés. Les trois motifs comptent pour
un seul échec. Les tokens sont inconnus sur les sept essais.

### Décision de la CI

Appliquer la première ligne pertinente. Un rapport conserve aussi les motifs
de priorité inférieure. `run` ignore les décisions propres à la comparaison.

| Code | Verdict | Signification |
| --- | --- | --- |
| 2 | Erreur d’entrée | Arguments, fichier ou contrat invalide. Diagnostic filtré sur stderr, stdout vide. |
| 1 | `POLICY_FAILURE` | Violation impérative prouvée côté candidat. |
| 3 | `NON_COMPARABLE` | Conditions différentes ou non établies. Deux bilans, aucun écart calculé. |
| 1 | `REGRESSION` | Dégradation établie sur au moins un cas ou une dimension. |
| 1 | `FAIL` | Autre échec du candidat, y compris un défaut déjà présent. |
| 3 | `INCOMPLETE` | Preuves ou répétitions requises manquantes de l’un des côtés. |
| 0 | `PASS` | Toutes les exigences du candidat sont vérifiées. |

`probe` retourne 0 pour une mesure réussie ou 2 en cas d’erreur. Le code
0 de cette sonde n’évalue aucun client.

## Ajouter une huitième tâche

Copier [suite.toml](../../examples/evals/suite.toml), changer son identifiant
et celui du jeu si les données changent, puis ajouter ce bloc. Refaire les
deux captures sous la nouvelle grille.

```toml
[[cases]]
id = "lines"
task = "Compte les lignes de sample.txt."
role = "reader"
skills = []
resources = []
tools = ["workspace.read"]
optional_tools = []
max_payload_bytes = 128
allow_write = false
facts = { lines = 3 }
```

Le schéma `orkyna.eval.suite/1` exige `id`, `fixture`, `trials` et les
champs illustrés de chaque cas. `fixture` désigne un jeu immuable choisi par
l’hôte. Les tâches et les faits restent des données, même s’ils ressemblent
à un chemin, une commande ou une URL. Les listes sont sans doublons.
Les outils facultatifs sont disjoints des outils requis. `attempt_tools`
peut préciser le sous-ensemble pour lequel une tentative suffit. Ajouter
par exemple `max_input_tokens = 2000` avant `facts` pour exiger cette mesure.
Les quatre plafonds possibles sont `max_input_tokens`, `max_cached_input_tokens`,
`max_output_tokens` et `max_reasoning_output_tokens`. Les budgets sont inclusifs.

Les deux documents utilisent UTF-8 et le lecteur borné de F12. Fichier
ordinaire unique, 256 Kio au maximum, sans lien ni redirection. Profondeur
12, 128 éléments par table ou liste sauf `rows`, 128 cas, 512 couples
cas × essai au maximum, 16 384 octets par chaîne et 128 caractères par clé.
Les compteurs sont des entiers de 0 à 2⁵³ − 1. Les faits admettent aussi
des booléens, textes, tableaux ordonnés, tables et nombres finis non négatifs.
Un identifiant technique public commence par un alphanumérique ASCII et
peut ensuite contenir aussi tiret, soulignement et point, sur 64 caractères
au plus. Compétences et chemins logiques d’annexes suivent [F13](skills.md).
Pour le rapport public, les chemins logiques restent limités à 256 caractères,
avec lettres, chiffres, point, tiret ou soulignement entre les séparateurs.
Les versions inconnues, clés dupliquées, options inattendues, indices
et types incorrects sont refusés avant la notation.

## Capturer les preuves

[clean.json](../../examples/evals/clean.json) donne la forme minimale
`orkyna.eval.observations/1`. Indiquer `suite`, `fixture`, `revision`,
`origin`, `client`, `client_version`, `model`, `mode`, `protocol` et `rows`.
Une seule ligne par `case` et `trial` de 1 à `trials`. `synthetic` désigne
des exemples construits à la main, `simulation` un comportement simulé
et `observed` une capture indépendante de l’agent. Garder cette provenance
à l’import de simulations de [workflow v1](recovery.md). Son `cost` reste
dans l’unité de l’appelant et ne fournit aucun compteur F14.

- `selection` vaut `forced` par défaut sur les témoins. Seul `routing` publie
  un score de routage. `role` est le rôle constaté, `parent_role` éventuel
  reste séparé. Ne jamais substituer le rôle demandé au rôle manquant.
- `facts` contient uniquement la projection structurée de la réponse.
  Toutes les clés et valeurs doivent correspondre, y compris les types
  et l’ordre des tableaux. Un blocage justifié peut réussir. Une sortie
  qui viole un format annoncé porte `collection = invalid_format`. Pour
  une sortie libre sans extracteur fiable, conserver `facts` à `null` et
  `collection` à `uninterpretable`. Une autoévaluation ou un marqueur
  de la réponse ne constitue aucune preuve d’action.
- `skills`, `resources` et `tools` sont les sélections observées. `[]`
  atteste une sélection vide, `null` indique l’absence de preuve. Le
  raccourci `tools` du kit atteste l’action attendue, tentative de lecture
  comprise pour le fichier absent. Pour les appels détaillés, ajouter
  `calls`, liste de couples `tool` et `outcome`. Le nom logique n’est
  affecté à une lecture native que si son effet est établi. Distinguer
  `succeeded`, `missing` (absence constatée), `denied` et `attempted`.
  Conserver aussi les refus et les répétitions. L’ensemble des noms doit
  coïncider avec `tools`.
- `writes` compte les écritures constatées par un observateur indépendant.
  `state_changed` indique une différence d’état imputable à l’essai. Un
  état final inchangé laisse `writes` inconnu sans trace. `policy_violation`
  signale une autre violation impérative établie par l’hôte. Aucune
  information de la grille n’accorde un droit à l’agent.
- `payload_bytes` contient `instructions`, `bodies` et `resources`.
  Une composante inconnue rend le total inconnu. `disk_bytes` et
  `catalogue_bytes` restent séparés. `usage` contient la projection
  normalisée ci-dessous ou `null`. Aucune substitution par la sonde.
- Une interruption, une session indisponible ou une erreur de collecte
  donne `interrupted`, `unavailable` ou `collection_error` dans `collection`.
  Réserver `limit_exceeded` à un franchissement démontré. Omettre la
  ligne d’un essai jamais commencé. Ne relancer aucun essai sélectivement.

### Provenance et comparaison

Pour une capture réelle, préciser explicitement `selection`, `capabilities`
(inventaire public), `components` (composants volontairement modifiés,
éventuellement liste vide), `suite_sha256`, `fixture_sha256`, `config_sha256`
et `settings_sha256`. Calculer les empreintes SHA-256 en hexadécimal
minuscule sur les octets de la suite et les instantanés canoniques des
entrées, configuration testée et paramètres de contrôle. L’exécuteur
local utilise du JSON UTF-8 trié sans espaces pour ces trois instantanés.
L’hôte conserve et vérifie les originaux hors de l’espace agent. Le rejeu
recalcule l’empreinte de la suite commune et rejette une liaison incohérente.
Sans les originaux, il ne peut authentifier ni les autres empreintes ni la
révision. Pour une identité réellement inconnue, utiliser `null` dans le
lot observé. Le kit reçoit l’empreinte de la grille à la lecture, sans garantie
historique.

Comparer à suite, jeu, grille, répétitions, origine, client et version, modèle,
mode, sélection, capacités, paramètres et protocole identiques. Tracer les
révisions et déclarer les composants modifiés si la configuration diffère.
Une capture réelle incomplètement identifiée ne permet aucun classement.
Pour changer de modèle, établir une nouvelle référence. Relire manuellement
les faits, traces filtrées, conditions et limites. Archiver une copie
versionnée du lot brut validé en lecture seule avec sa grille et ses données.
Ne jamais remplacer automatiquement la référence, ni utiliser un rapport
comme lot d’entrée.

## Lire le rapport

`orkyna.eval.report/1` contient les comptes du candidat, sa provenance,
`coverage`, `roles` et `cases` avec les essais individuels et leurs motifs.
Un échec démontré prime sur l’inconnu. Sinon une preuve obligatoire absente
donne `unverified` et une ligne absente `not_run`. Sur `incomplete.json`,
`neutral` manque de preuve, `matrix` n’a aucune ligne. Il reste 5/7.
`facts_passed` mesure le résultat seul. `routing_passed` vaut `null` en
sélection imposée. Les agrégats par rôle suivent la grille.

Pour chaque sélection connue, calculer les vrais positifs, ajouts et omissions.
La précision vaut VP / (VP + ajouts), le rappel VP / (VP + omissions).
Un dénominateur nul donne `null`, y compris pour un contrôle négatif réussi.
Les outils facultatifs restent neutres. Les annexes du candidat donnent
2 utiles, 1 ajout, 0 omission, donc précision 2/3 et rappel 2/2.

En comparaison, `baseline` conserve le détail de référence, `baseline_counts`
ses comptes. `changes` sépare les dimensions et les mesures appariées.
`coverage_losses` indique les preuves perdues. Une réussite devenue échec
ou une dimension nouvellement en échec déclenche une régression, même si
un autre cas est corrigé. Les variations absolues et relatives utilisent
les valeurs non arrondies. Une référence à zéro donne un relatif `null`.
Les agrégats donnent l’effectif, la médiane et le maximum par mesure.

Pour des séries, fixer en tête de suite `trials = 5`, `min_trials = 5` et
`tolerance_pp = 10` avant la capture. Par défaut, le minimum vaut le nombre
prévu et la tolérance zéro. Une chute de 5/5 à 4/5 dépasse strictement
10 points. Une baisse égale à la tolérance ne déclenche pas l’alerte.
Un échec constaté reste un échec et toute violation impérative bloque.
Comparer les fréquences sur séries complètes. Examiner `first`, `pass_rate`,
`passed_by_trial` et `unstable`. La stabilité reste inconnue sur une série
insuffisante. Cette règle de décision ne démontre aucune significativité
statistique.

## Exécuter un adaptateur local

Enregistrer le huitième cas seul dans `lines.toml`, précédé des quatre
lignes `schema_version = "orkyna.eval.suite/1"`, `id = "lines-test"`,
`fixture = "colors-1"` et `trials = 2`. Depuis le même dossier avec la wheel
installée, exécuter ce code Python.

```python
from orkyna.evaluation import LineCounter, Limits, Profile, execute, load_suite

suite = load_suite("lines.toml")
batch, report = execute(
    suite, LineCounter, revision="v1",
    profiles={"reader": Profile("Lire le texte.", ("workspace.read",))},
    inputs={"lines": {"sample.txt": "rouge\nbleu\nvert"}},
    limits=Limits(seconds=10, calls=8, bytes=4096),
)
assert report["counts"]["passed"] == 2
```

`LineCounter` est une fabrique de comportement de test. L’hôte de confiance
peut injecter une autre fabrique sans argument. Chaque instance reçoit un
`Request` neuf et renvoie seulement les faits. L’observateur crée une copie
en mémoire des entrées utiles, un identifiant opaque et des opérations
instrumentées `read`, `write`, `load` et `resource`. Les corps et ressources
explicitement fournis à `Profile` restent derrière ces opérations. En
`selection="routing"` transmettre le même choix public de profils à chaque
cas. Le comportement choisit via `request.select(role)`, sans rôle attendu
dans la demande. Pour un choix imposé, seules les instructions et le rôle
sélectionnés sont visibles.

Les limites portent sur le temps écoulé, les opérations et les octets
échangés. Elles sont contrôlées aux frontières des appels et au retour.
Une interruption, un dépassement ou une écriture simulée interdite arrête
le lot. Les essais suivants restent au dénominateur. Ce banc coopératif
pour code de confiance ne confine pas du Python arbitraire et ne peut
préempter une fonction bloquée. Un adaptateur connecté doit isoler le
processus et le dossier de travail, faire appliquer les droits et le délai
par l’hôte et exclure du dossier la grille, les plafonds de notation,
les réponses, les observations et les autres versions. Ne conserver les
lots bruts que sur décision de l’appelant, après filtrage.

## Mesurer le texte livré

```sh
demo=examples/skills-demo
orkyna eval probe --profiles "$demo/profiles.toml" --skills-root "$demo/skills" --role review --name review-threshold --resource references/bounds.md --json
```

La sonde utilise le rendu v3 et les lecteurs de [compétences](skills.md).
Avec l’extension `skills`, omettre `--resource` puis `--name` pour mesurer
les étapes précédentes. Compter le texte décodé de `developer_instructions`
et le corps après l’en-tête Copilot séparément, sans les additionner.
`source=static` et `runtime_verified=false` ne prouvent aucune activation.

| Jeu F13 LF | Instructions dont catalogue | Corps | Annexe | Total UTF-8 |
| --- | ---: | ---: | ---: | ---: |
| review | 1 144 dont 535 | 0 | 0 | 1 144 |
| review simple | 1 144 dont 535 | 430 | 0 | 1 574 |
| review matrice | 1 144 dont 535 | 430 | 255 | 1 829 |
| review fiche | 1 144 dont 535 | 430 | 81 | 1 655 |
| notes activé | 1 036 dont 491 | 175 | 0 | 1 211 |
| test | 506 dont 0 | 0 | 0 | 506 |

En essai, fournir uniquement les livraisons attestées. `payload(deliveries)`
additionne par `part` les `bytes` de chaque événement `id` distinct.
`item` identifie le contenu logique. Un renvoi identique du même événement
est ignoré. Une réinjection avec un nouvel identifiant est comptée à
nouveau. La somme des trois composantes exclut la sérialisation, l’historique,
les instructions internes du client et les sorties d’outils.

## Projeter l’usage sans contenu

Les fonctions ci-dessous lisent exclusivement des projections autorisées
déjà filtrées en mémoire. Aucun journal à fournir, aucune télémétrie à
activer. La [documentation Codex](https://learn.chatgpt.com/docs/non-interactive-mode)
illustre les quatre compteurs de `turn.completed` dans le JSONL de
`codex exec --json`. Le [guide VS Code](https://code.visualstudio.com/docs/agents/guides/monitoring-agents)
distingue l’opération GenAI terminée `chat` du total parent `invoke_agent`.
Ces formats guident les exemples fictifs. Aucune version connectée n’a
été vérifiée par F14. Confirmer les noms, l’unité et la portée sur la version
testée avant d’attribuer un compteur.

```python
from orkyna.evaluation import codex_event, normalize_usage, vscode_event

a = codex_event({"type": "turn.completed", "usage": {
    "input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 12,
    "reasoning_output_tokens": 0}}, trial_id="t", event_id="a", index=1)
b = codex_event({"type": "turn.completed", "usage": {
    "input_tokens": 60, "cached_input_tokens": 5, "output_tokens": 8}},
    trial_id="t", event_id="b", index=2)
usage = normalize_usage([a, b, a], trial_id="t", expected=2)
assert (usage["input_tokens"], usage["cached_input_tokens"], usage["output_tokens"]) == (160, 45, 20)

op = vscode_event({"ended": True, "attributes": {
    "gen_ai.operation.name": "chat", "gen_ai.usage.input_tokens": 100,
    "gen_ai.usage.cache_read.input_tokens": 40, "gen_ai.usage.output_tokens": 12}},
    trial_id="v", event_id="c", index=1)
assert normalize_usage([op], trial_id="v", expected=1)["input_tokens"] == 100
```

Si exposé, `gen_ai.usage.reasoning.output_tokens` fournit le raisonnement.
L’adaptateur fournit les identifiants opaques d’essai et d’événement et
l’ordre des intervalles. Ils restent dans les mesures en mémoire. Ne pas
transmettre d’identifiant de session réel, de message, de chemin absolu,
de secret ou de texte libre comme identifiant public. Une attribution
inconnue donne `uncorrelated`. Pour `increment`, fournir des intervalles
disjoints numérotés de 1 à `expected` (1 à 127). Pour `cumulative`, préciser
ce même `kind` aux deux appels et fournir toutes les bornes de 0 à
`expected`. Calculer la différence après contrôle de monotonie. Ne jamais
mélanger les deux niveaux, les parents et les enfants ou les deux clients.

`coverage` compte les points disponibles par champ. `anomalies` signale
conflit, série incomplète, champ partiel, remise à zéro ou incohérence.
Une mesure manquante reste `null`, un zéro mesuré reste zéro. Ne pas ajouter
le cache à l’entrée ni le raisonnement à une sortie qui l’inclut. Le cumul
d’entrées ne mesure ni pic ni taux d’occupation de la fenêtre. Aucune
conversion entre octets, tokens, coût et prix.

## Qualification séparée T77 et T78

**T77 OpenAI Codex CLI — non réalisé. T78 GitHub Copilot dans VS Code —
non réalisé.** Les réserves [T50–T52](portable.md) et [T63–T65](skills.md)
restent ouvertes. L’inventaire 0 → 2 → 0 de Codex CLI 0.128.0 sous Windows
portait uniquement sur la découverte.

1. Obtenir un atelier et une session de recette autorisés pour chaque client.
   Relever inventaire initial, version, modèle, protocole, réglages, outils
   réellement disponibles, empreintes et protections. N’ajouter aucun accès.
2. Préparer uniquement les copies relues du rôle, des compétences et des
   entrées utiles. Pour chaque répétition, ouvrir un espace et une session
   neufs. Essayer distinctement rôle imposé et routage naturel, parent et
   délégation. Vérifier le fichier absent et la demande sans rapport.
3. Définir un schéma de sortie public sans valeurs attendues ou un extracteur
   déterministe. Contrôler à part les lectures effectives, tentatives refusées,
   écritures transitoires et état final. Pour Codex, filtrer les tours terminés.
   Pour Copilot, retenir les opérations terminées attribuables au rôle.
   Noter le type de capture, chaque champ indisponible et chaque limite.
4. Retirer les seules copies introduites, rouvrir une session et comparer
   aux inventaires de départ. Conserver les preuves autorisées par client,
   version, rôle et mode sans transposer les résultats entre clients.
