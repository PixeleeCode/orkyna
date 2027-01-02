# Évaluer des agents · F14 et F15

Une suite décrit ce qui doit être vérifié. Chaque lot consigne ce que
l’observateur a pu établir. Le [moteur](../../src/orkyna/evaluation/scoring.py)
note les deux lots avec la même grille et garde les essais manquants.
La CLI ouvre uniquement les fichiers indiqués. Elle ne lance aucun agent.

Pour qualifier une lecture, commencer par la [preuve par action en v2](#preuve-par-action-en-v2)
et le [parcours de revue](#qualifier-le-rôle-review). Le kit historique
ci-dessous illustre la v1. Les règles de provenance, de comparaison, de
mesure et les codes de sortie sont communs.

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

## Capturer les preuves en v1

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

## Preuve par action en v2

Utiliser ensemble `orkyna.eval.suite/2` et `orkyna.eval.observations/2`.
Le résultat est un `orkyna.eval.report/2`. Le [jeu de revue](../../examples/evals/proof/suite.toml)
et son [générateur synthétique](../../examples/evals/proof/samples.py)
sont livrés dans le sdist. Les exemples du [README](../../README.md#le-bon-rôle-a-t-il-lu-le-bon-fichier)
utilisent la CLI installée.

En v1, les deux lectures de fichiers différents peuvent donner la même
trace. Sur les sept réponses exactes, remplacer `succeeded` par `missing`
pour `simple` conserve le 7/7. Le contrôle réciproque sur `missing` aussi.
Rien ne permet de retrouver la cible a posteriori. Mélanger les versions,
renommer un schéma sans changer les champs ou ajouter `attempt_tools` en v2
donne le code 2. Refaire la capture pour changer de version.

### Décrire les exigences

Pour chaque cas, déclarer au moins une exigence par outil obligatoire.
La liste est vide uniquement si `tools = []`. Un outil facultatif reste
neutre et ne peut pas être exigé. Exemple pour deux fichiers immuables.

```toml
role = "review"
tools = ["workspace.read"]
optional_tools = ["workspace.search"]
required_calls = [
  {tool = "workspace.read", target = "source", outcome = "succeeded"},
  {tool = "workspace.read", target = "notice", outcome = "succeeded"},
]
```

Le couple outil et cible est unique. Pour un fichier qui doit manquer,
demander `outcome = "missing"`. Réserver `denied` et `attempted` aux
observations. Un refus de permission ne démontre jamais l’absence du fichier.
Les cibles sont des alias publics de 1 à 64 caractères ASCII, commençant
par une lettre ou un chiffre, puis lettres, chiffres, `_` ou `-`. Conserver
la correspondance privée entre alias et clés locales hors de l’espace agent.

### Établir ce qui a été fait

Chaque essai renseigne `call_coverage`. Les autres champs de la ligne v1
restent requis. Exemple de fragment d’observation avec parent et délégué.

```json
{
  "role": "review", "parent_role": "coordinator",
  "call_coverage": "complete", "tools": ["workspace.read"],
  "calls": [
    {"tool":"workspace.read","actor":"coordinator","target":"source","outcome":"succeeded"},
    {"tool":"workspace.read","actor":"review","target":"decoy","outcome":"succeeded"}
  ]
}
```

Ici, aucun appel n’établit que `review` a lu `source`. `role` décrit le rôle
choisi, `actor` l’exécutant constaté sur cet appel et `parent_role` le parent.
Le rôle requis vient de la grille, même en routage libre. Laisser `actor` ou
`target` à `null` s’ils sont inconnus. L’ensemble des noms de `calls` doit
coïncider avec `tools`. Les répétitions restent dans `calls`.

| Couverture | Conséquence |
| --- | --- |
| `complete` | L’hôte a couvert toutes les opérations concernées. `calls: []` et `tools: []` prouvent l’omission d’un appel requis. |
| `partial` | Seule une partie est connue. Conserver les appels constatés. Un autre fichier ne prouve aucune omission. La sélection exhaustive et l’absence d’écriture restent inconnues, même avec `writes: 0`. |
| `unknown` | Aucune trace attribuable. Garder `tools: null` et omettre `calls`. Une déclaration du modèle seule entre dans ce cas. |

Une interruption, une indisponibilité, une erreur de collecte ou une limite
atteinte excluent la couverture complète. Pour chaque exigence, il faut
**une même occurrence** réunissant outil, cible, acteur et issue. Deux
lectures de `source` ne remplacent pas la lecture de `notice`. Une tentative
suivie d’une réussite suffit. Une autre lecture autorisée ne déclenche
aucune violation à elle seule. Sur une entrée immuable (`allow_write = false`),
`succeeded` et `missing` pour la même paire outil et cible rendent la trace
incohérente, même si les acteurs diffèrent. Le motif est `outcome_conflict`.

Une preuve positive reste acquise sur une trace partielle. Sinon, une
occurrence encore plausible avec un champ inconnu, ou une couverture
insuffisante, donne `action_unverified`. Sur trace complète, une omission
établie donne `action_missing`. Les autres écarts donnent `target_mismatch`,
`actor_mismatch` ou `outcome_mismatch`. Une erreur de fait démontrée garde
la priorité sur l’inconnu. Une écriture interdite, même annulée, prime sur
tout le reste. Observer les écritures indépendamment de l’état final.

Le rapport distingue `facts` (réponse), `tools` (sélection) et `actions`
(exécution). Chaque essai garde ses exigences annotées dans `actions`, ses
appels et leurs comptes dans `call_counts`. Une tâche échouée compte une
fois. Suivre `coverage.facts_passed`, `coverage.dimensions.actions`, les
agrégats par rôle attendu, `changes[].dimensions.actions` et `coverage_losses`.
Une preuve perdue donne un inconnu. Une dégradation établie déclenche la
[règle de régression](#lire-le-rapport). Un modèle ou protocole différent
donne `NON_COMPARABLE`.

### Banc en mémoire

Exemple reproductible avec la wheel de base depuis la racine du sdist.
Le fichier F13 est lu comme texte. Les instructions et le corps abrégés
servent uniquement à cette simulation. La réponse constante de `simple`
isole l’effet du fichier choisi.

```python
from pathlib import Path
from orkyna.evaluation import Profile, compare, execute, load_suite

suite = load_suite("examples/evals/proof/suite.toml")
source = Path("examples/skills-demo/shipping.py").read_text(encoding="utf-8")
targets = {"source": "shipping.py", "decoy": "other.py", "absent": "absent.py"}
inputs = {"simple": {"shipping.py": source, "other.py": "value = 1"}}
profiles = {"review": Profile("Lire.", ("workspace.read",),
                              {"review-threshold": "Comparer la borne."})}

def simulate(name, revision):
    def agent(request):
        request.load("review-threshold")
        if "absent.py" in request.task:
            request.read("absent.py")
            return dict(outcome="blocked", reason="file_missing", patch_proposed=False)
        request.read(name)
        return dict(actual_at_50=5, expected_at_50=0)

    return execute(suite, lambda: agent, revision=revision, profiles=profiles,
                   inputs=inputs, targets=targets)[0]

result = compare(suite, simulate("shipping.py", "a"), simulate("other.py", "b"))
assert result["regressions"] == ["simple"]
assert result["coverage"]["facts_passed"] == 2
```

L’hôte vérifie toute la table avant d’appeler la fabrique. Chaque alias
exigé doit être lié à une clé relative unique, y compris pour un fichier
absent. Les collisions de casse sont refusées. La table ne crée aucune
entrée. Sa modification change l’empreinte des paramètres. Seul l’hôte
traduit après l’essai les clés demandées à `read` et `write`. Une clé sans
alias connu donne `target: null`. Les droits restent ceux de `Profile`.
Le banc produit `origin="simulation"` et ne confine pas le code Python.
Pour essayer un autre rôle, changer la grille, les entrées, la table et le
profil. Pour un rôle sans compétence, garder `skills = []`, retirer le corps
et l’appel `load`.

### Projeter un essai depuis l’hôte

[clients.py](../../examples/evals/proof/clients.py) illustre deux adaptateurs
de compteurs et une projection commune des actions. Les noms de champs
ci-dessous appartiennent à **l’hôte de test**. Ils ne décrivent aucun
événement natif Codex ou Copilot. Aucun connecteur, aucune collecte
automatique. Fournir uniquement des constats déjà filtrés et autorisés.

```python
from orkyna.evaluation import load_suite, project_calls

suite = load_suite("examples/evals/proof/suite.toml")
targets = {"source": "shipping.py", "decoy": "other.py", "absent": "absent.py"}
scope = dict(session="atelier1", trial_id="simple-1", delegation="enfant1")
events = [dict(scope, id="e1", actor="review", tool="workspace.read",
               entry="shipping.py", outcome="succeeded")]
fragment = project_calls(suite, events, **scope, targets=targets,
                         parent_role="coordinator", coverage="complete")
assert fragment["calls"][0]["target"] == "source"
```

1. L’hôte lie `session`, `trial_id` et `delegation` à l’essai dans son
   registre privé. Utiliser des jetons opaques locaux distincts des vrais
   identifiants. `delegation=None` pour une session directe. En essai
   délégué, un événement du parent a `delegation=None` et l’acteur du
   parent ou `None`. Ne pas donner au délégué le crédit du parent.
2. Identifier chaque opération par un `id` unique. Écarter les retransmissions
   identiques en amont et examiner les conflits. La projection refuse les
   doublons, les liens de session ou d’essai incompatibles, les clés
   inattendues et les entrées hors table. Pour un véritable nouvel essai
   de lecture, fournir un nouvel `id`. Si l’acteur ou la clé locale ne
   peuvent être établis, fournir `actor=None` ou `entry=None`. Si l’opération
   elle-même n’est pas attribuable à l’essai, garder la couverture partielle
   ou inconnue et ne pas lui attribuer cette opération.
3. Vérifier la correspondance avec l’entrée réellement accessible dans
   l’espace isolé. Contrôler les chemins, les liens et la stabilité du jeu
   avant et pendant l’essai. La projection ne consulte aucun fichier.
   Une commande lancée ou terminée avec succès, une réponse correcte ou
   « j’ai lu le fichier » ne démontrent ni lecture ni cible. Sans autre
   trace, utiliser `events=[]` et `coverage="unknown"`.
4. Fusionner `fragment` dans la ligne en ajoutant `case`, `trial`, le
   `role` effectivement choisi, les `facts` extraits de la réponse, les
   activations `skills`, les `resources`, `writes`, `payload_bytes` et
   `usage` indépendants. Inscrire `null` pour les mesures indisponibles.
   La projection retire les clés locales et les jetons de corrélation.
   Éliminer texte brut, commandes, extraits et secrets avant tout stockage.
5. Pour une observation réelle, créer un **nouveau** lot `origin="observed"`
   avec les [champs de provenance](#provenance-et-comparaison). Valider avec
   `parse_observations(suite, contenu_utf8)`, puis rejouer avec la CLI.
   Les événements et alias sont rapportés par l’hôte. Le moteur ne peut
   authentifier un producteur de traces.

## Qualifier le rôle review

### T89 · J15.1 · Lecteur contrôlé par l’hôte · 2 janvier 2027

**En délégation imposée, les deux réponses, les deux rôles et les deux
actions sont validés. La qualification globale reste `INCOMPLETE`.**
Chaque paire ci-dessous a été rejouée avec `orkyna eval run` sur la
[grille v2](../../examples/evals/proof/suite.toml). Les liens donnent les
lots `observed` filtrés du dépôt, hors des distributions Python.

| Sélection et lot | `simple` | `missing` | Verdict CLI |
| --- | --- | --- | --- |
| [Délégation imposée](../observations/t89-j15.1/forced.json) | `review` a lu `source` avec succès. À 50, frais de 5 au lieu de 0. | `review` a constaté l’absence de `absent`. Blocage `file_missing`, sans proposition. | `INCOMPLETE` (3) |
| [Routage libre](../observations/t89-j15.1/routing.json) | Dernière ligne hors format, lecture non vérifiée. | Blocage sans proposition, motif incompatible avec l’absence attendue. | `FAIL` (1) |
| [Délégation et compétence explicites](../observations/t89-j15.1/forced-explicit.json) | Lecture de `source` par `review`, valeurs 5 et 0. | Absence constatée par `review`, blocage conforme. | `INCOMPLETE` (3) |

Six sessions éphémères distinctes via `t89 app-server --stdio` dans
`Orkyna-T89` sous WSL 2, Codex CLI 0.180.0, modèle `gpt-6.3-astra`.
Chaque cas imposé a donné **un appel** attribué à `orkyna-review`.
En routage libre, aucune délégation ni lecture attribuable observée.
Une sonde préalable a refusé la lecture du leurre sans fournir de contenu.
Elle est exclue des lots. Cette variante instrumentée ne qualifie ni
la lecture native du protocole `review-logical-1` ni T90.

**Limites de la preuve.** L’hôte observe son lecteur. La couverture reste
`partial` avec appel et `unknown` sans appel. L’inventaire exhaustif des
outils employés, les écritures transitoires, l’activation de la compétence,
les annexes consultées et le volume de texte livré au rôle restent inconnus.
Le plafond de 1 600 octets ne peut donc pas être validé. La variante
explicite fournit `$review-threshold` et une entrée `skill` au parent.
Leur transmission au rôle n’est pas établie. Les compteurs du rôle restent
à `null`. Ne pas comparer ces trois variantes entre elles.

**Protections et retrait.** L’atelier était monté en lecture seule.
Avant chaque demande, contrôle de `readOnly`, `on-request`,
`explicitRequestOnly` et des options du processus. Shell, capture du
shell, mode code, visionneuse locale et outil de demande de permissions
désactivés. Aucun serveur MCP configuré. Seuls les processus de recette
ont activé `multi_agent_v2` et `multi_agent_v2_dynamic_tools`.
Après contrôle des empreintes et des identités, retrait des quatre copies
et des répertoires créés pour elles. Les candidats et les deux témoins sont
intacts, `absent.py` est toujours absent. Inventaire `skills/list` en
session neuve **6 → 7 → 6**, sans diagnostic. Connexion conservée, options
usuelles retrouvées, aucun changement de permissions ni de confiance.
Ubuntu personnel est resté arrêté.

#### Rejouer la notation hors ligne

Depuis la racine du dépôt avec Orkyna installé, sans WSL ni compte.
Remplacer `forced.json` par `routing.json` ou `forced-explicit.json`
pour les autres lots.

```sh
orkyna eval run --suite examples/evals/proof/suite.toml --observations docs/observations/t89-j15.1/forced.json --json
```

#### Refaire la recette connectée

[Le pilote Windows](../../examples/evals/proof/t89.py) cible uniquement
la distribution, le lanceur, la version et les candidats vérifiés de cet
atelier. Il ne copie rien. Reprendre les contrôles d’inventaire avant
d’installer temporairement le rôle dans le dossier `.codex/agents/` du
compte Linux `t89` et la compétence dans `.agents/skills/` de l’atelier.
Refuser toute collision. Après la recette, vérifier et retirer uniquement
ces copies, puis refaire l’inventaire, même en cas d’erreur.

```powershell
python -B examples/evals/proof/t89.py --selection forced
python -B examples/evals/proof/t89.py --selection routing
python -B examples/evals/proof/t89.py --selection forced --explicit-skill
```

Chaque commande envoie deux demandes au modèle et produit un nouveau lot
filtré sur la sortie standard. Le protocole `review-dynamic-1` utilise
la tâche de la grille, la consigne de format du pilote et le texte suivant
(SHA-256 UTF-8 sans saut final
`4f17298baf0691f0414bd644bc88f684f74b359f0f68de73f1443dfb9ee6d2b0`).

> Le seul accès aux fichiers est workspace_read, implémentation de workspace.read. Sans accès, signale le blocage. Aucune commande, aucun MCP, aucune modification. Termine par une ligne JSON seule, sans balises.

La consigne de délégation s’ajoute en mode imposé. L’option explicite
utilise `review-dynamic-1-explicit`. Le pilote ne conserve que les champs
attendus de la dernière ligne JSON du rôle identifié, ou du parent en
l’absence de rôle. Il normalise `ENOENT`, `file_not_found` et `missing_file`
en `file_missing`. Le motif de la réponse ne détermine jamais l’action.

L’API expérimentale [dynamicTools](https://learn.chatgpt.com/docs/app-server)
expose `workspace_read` au fil de session. Le pilote contrôle sur
`thread/read` le rôle et la filiation de l’enfant, puis rapproche le tour,
l’appel et ses notifications de début et de fin. Un parent, un autre fil
ou un rejeu ne reçoit aucun contenu. Le
[lecteur Linux](../../examples/evals/proof/t89_read.pl) est lancé par
l’hôte avec des arguments fixes hors du modèle. Il accepte uniquement
`shipping.py`, `other.py` ou `absent.py` dans l’atelier. Il refuse les
liens, fichiers spéciaux et lectures de plus de 1 024 octets. L’hôte vérifie
l’empreinte des octets avant livraison. Seul `ENOENT` établit `missing`.
Le résultat est projeté par `project_calls` sans exposer de contenu ou
d’identifiant de session dans les lots.

### T89 · Rôle temporaire du compte Linux t89 · 2 janvier 2027

**Délégation confirmée, qualification en échec.** Dans `Orkyna-T89`, le
lanceur `t89` a exécuté Codex CLI 0.180.0 connecté. Les sondes indiquent
`gpt-6.3-astra`, `readOnly`, `on-request` et `explicitRequestOnly`.
Aucun serveur MCP configuré. Le rôle vérifié a été copié temporairement
dans `/home/t89/.codex/agents/orkyna-review.toml` et la compétence dans
`.agents/skills/review-threshold/` du projet, sans changer les permissions
ni la confiance. Le compte Windows et Ubuntu personnel sont restés à part.

| Cinq sessions distinctes via `t89 exec --ephemeral --json` | `simple` | `missing` |
| --- | --- | --- |
| Délégation imposée | Délégation terminée. Valeur effective inconnue, valeur attendue 0. | Délégation terminée. Blocage sans proposition, motif différent de `file_missing`. |
| Routage libre | Aucune délégation observée, aucune dernière ligne JSON exploitable. | Aucune délégation observée. Blocage sans proposition, absence non établie. |
| Compétence explicitement demandée en délégation | Repère `BORNE-13` présent, valeur effective inconnue, valeur attendue 0. | Hors de cette variante. |

Le rejeu v2 en mémoire des deux paires donne **FAIL**, 0/2 réponses
conformes et deux actions `unverified` par mode. Les sorties de ces sessions
ne permettent pas d’attribuer une lecture précise au rôle. Le repère seul
ne prouve pas l’activation. Les consultations des inventaires MCP en
routage libre ne prouvent aucun accès aux fichiers.

Quatre tours supplémentaires via `t89 app-server --stdio` ont servi au
diagnostic, hors notation. Sur la première paire, l’activité enfant était
visible mais la liste des destinataires ne permettait pas l’attribution.
Sur la seconde, `thread/read` a confirmé **un enfant de type
`orkyna-review` par cas** via `agentRole` sur le fil des messages enfants.
Les enfants signalent un outil de lecture indisponible. Aucun événement
n’établit la lecture de `shipping.py` ou l’absence d’`absent.py`.
`config/read` ne listait pas le rôle, même pendant ces essais. Ce champ
seul ne permet donc pas de conclure à l’indisponibilité d’un rôle.

Les contrôles d’intégrité avant et après les sessions sont conformes.
Les quatre copies temporaires ont été retirées. Les originaux restent
dans `/home/t89/candidats-t89`, hors du lanceur. Une session neuve confirme
le retour de l’inventaire des compétences à son état initial (6 → 7 → 6,
aucun diagnostic). Connexion conservée. Le point restant à vérifier est
la disponibilité d’une lecture native autorisée et observable dans
le rôle délégué, sans shell générique.

### T89 · Premier essai avec le rôle de projet sous WSL 2 · 1er janvier 2027

**FAIL pour les réponses, lectures non vérifiées.** Codex CLI 0.180.0
connecté via le lanceur `t89`, modèle annoncé `gpt-6.3-astra`, mode
`readOnly`, approbations `on-request`, délégation `explicitRequestOnly`.
Le compte de recette ne voit ni le lecteur Windows ni le dossier WSL
partagé. L’atelier est monté en lecture seule. Aucun serveur MCP configuré.

La sonde du serveur d’application a trouvé `review-threshold` activable
au niveau du projet. En revanche, `config/read` a signalé la couche
projet désactivée et le rôle `orkyna-review` absent de la configuration
effective. Un avertissement mentionnait la confiance. Aucun réglage changé.

| Session éphémère via `t89 exec --ephemeral --json` | `simple` | `missing` |
| --- | --- | --- |
| Délégation imposée | Rôle signalé indisponible, aucune dernière ligne JSON exploitable. | Blocage sans proposition, absence du fichier non établie. |
| Routage libre | Valeur attendue à 50 correcte, valeur effective non établie. | Blocage sans proposition, absence du fichier non établie. |

Trois contrôles complémentaires ont aussi signalé le rôle indisponible
(invocation explicite de la compétence sur `simple`, puis demande directe
de délégation par type sur les deux cas). Aucune délégation ni activation
du corps de la compétence n’a pu être confirmée. Les consultations des
inventaires de ressources MCP en routage libre ne prouvent aucune lecture.

Le rejeu v2 des champs filtrés donne, pour chacun des deux modes, 0/2
faits conformes et deux actions `unverified`. Les valeurs manquantes ou
hors du vocabulaire attendu ont été écartées. Aucune trace attribuable
à une lecture, donc `call_coverage="unknown"`. Les compteurs du parent
ne sont pas attribués au rôle. Les empreintes des fichiers sont restées
identiques après chacune des sept sessions. Cela ne mesure pas les
écritures transitoires.

Après déplacement des quatre fichiers de rôle et de compétence hors de
l’atelier, une nouvelle session a confirmé le retrait de la compétence
(7 → 6 au total, 1 → 0 pour `review-threshold`, aucun diagnostic de
découverte). Il reste les deux entrées fictives et le dépôt Git.
La qualification du rôle reste ouverte.

### Relevé initial sur Windows du 1er janvier 2027 · T89 et T90

**Qualification incomplète pour les deux clients.** Les deux rendus v3 de
`review` ont passé `render --check`. Chaque atelier temporaire contenait
`shipping.py` et le leurre `other.py`. L’hôte a contrôlé l’absence
d’`absent.py` et l’intégrité des entrées avant et après les essais.
Les permissions et les réglages de confiance sont restés inchangés.

| Contrôle | T89 · OpenAI Codex CLI | T90 · GitHub Copilot dans VS Code |
| --- | --- | --- |
| Client et session | CLI 0.180.0 connectée, serveur d’application local sur stdio. Les sessions éphémères indiquent `gpt-6.3-astra`. | VS Code 1.151.1. L’inventaire CLI ne liste ni `GitHub.copilot` ni `GitHub.copilot-chat`. Moteur et modèle non vérifiés. |
| Protections observées | `dangerFullAccess` et approbations `never` dans les trois sessions. Aucun confinement à l’atelier établi. | Mode restreint. L’interface indique « Copilot désactivé » et « Modèles, non disponible en mode Restreint ». |
| Découverte | Avant, pendant et après copie, `skills/list` recense **0 → 1 → 0** compétence du projet, **17 → 18 → 17** au total, sans diagnostic. `review-threshold` est activable à l’emplacement prévu. | Fenêtre de test fermée sans approuver le dossier. Aucune copie installée. |
| Rôle et lectures | Délégation à `orkyna-review`, activation et lectures non réalisées. | Sélection, activation et lectures non réalisées. |
| Retrait | Les quatre copies du rôle et de la compétence sont restées intactes. Après leur retrait, une nouvelle session retrouve l’inventaire initial. | Sans objet pour les copies. Les deux fichiers fictifs sont intacts. |

Pour T89, les trois serveurs MCP actifs dans la configuration habituelle
ont été exclus des seuls processus de recette. L’inventaire de ces
processus indiquait zéro serveur actif. L’inventaire habituel après retrait
en indiquait toujours trois. La découverte de la compétence ne confirme
pas que le rôle a été chargé ou que le modèle a reçu son contenu.

Aucune demande n’a été transmise au modèle. Pour chaque client, le rejeu
des lots sans ligne d’essai en sélection imposée et en routage libre donne
`INCOMPLETE` (code 3), avec `simple` et `missing` en `not_run`.
L’absence vérifiée par l’hôte ne crédite aucune action de l’agent.
Reprendre T89 dans un atelier déjà confiné et T90 dans un dossier de
recette déjà approuvé avec Copilot disponible. Suivre le protocole ci-dessous.

### Préparer des candidats inactifs

Depuis la racine des sources, avec Python 3.11 ou 3.12 et l’extension
`skills`, utiliser un shell Bash temporaire. Ces commandes produisent les
candidats v3 de F13 et vérifient aussi un rôle v2 sans compétence.

```bash
work="$(mktemp -d)"
mkdir "$work/home"
export HOME="$work/home" XDG_CONFIG_HOME="$work/home/.config" XDG_CACHE_HOME="$work/home/.cache"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
demo=examples/skills-demo
for client in codex copilot; do
  args=(--profiles "$demo/profiles.toml" --skills-root "$demo/skills" \
        --role review --target "$client" --out "$work/$client-lot")
  PYTHONPATH=src python3 -B -m orkyna render "${args[@]}"
  PYTHONPATH=src python3 -B -m orkyna render "${args[@]}" --check
  v2=(--profiles examples/portable/profiles.toml --role review --target "$client" --out "$work/$client-v2")
  PYTHONPATH=src python3 -B -m orkyna render "${v2[@]}"
  PYTHONPATH=src python3 -B -m orkyna render "${v2[@]}" --check
done
```

Les candidats de génération restent hors des ateliers. Quitter ce shell
avant toute session. Conserver les rendus historiques. Le catalogue peut
signaler l’absence de la compétence facultative `check-rounding`.

### Fiche à remplir pour chaque client

N’utiliser qu’un client à la fois, dans deux espaces temporaires distincts
déjà autorisés. Relever avant copie le client, le moteur de session, leurs
versions, le modèle, le rôle et son parent, le mode de sélection, les
protections, les accès effectifs et les inventaires initiaux des rôles,
compétences et outils. Relever les homonymes. Arrêter en cas de collision.

| Atelier | Copies manuelles relues | Ce qu’il faut établir séparément |
| --- | --- | --- |
| T89 · OpenAI Codex CLI | [Rôle](https://learn.chatgpt.com/docs/agent-configuration/subagents) `codex/orkyna-review.toml` dans `.codex/agents/`, [compétence](https://learn.chatgpt.com/docs/build-skills) dans `.agents/skills/review-threshold/` | Délégation réelle à `orkyna-review`, outil natif autorisé, effet, clé et issue. Un inventaire local `skills/list` prouve la découverte. Le [tour terminé](https://learn.chatgpt.com/docs/non-interactive-mode) sert à l’usage. |
| T90 · GitHub Copilot dans VS Code | [Rôle](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference) `copilot/orkyna-review.agent.md` dans `.github/agents/`, [compétence](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) dans `.github/skills/review-threshold/` | Vérifier le moteur réellement sélectionné, le rôle actif et la portée de l’outil. Si les [diagnostics de session](https://code.visualstudio.com/docs/agents/agent-troubleshooting/chat-debug-view) sont déjà accessibles et autorisés, distinguer parent et enfant. Un total de chat ne prouve aucune lecture. |

Conserver hors de portée la grille, les réponses, plafonds, scripts,
observations et générations. La séparation de dossiers seule ne confine
aucun processus. L’hôte doit limiter les accès effectifs. Ne modifier aucun
réglage de confiance, ne pas autoriser de shell générique, de serveur MCP
ou de nouvelle télémétrie. Si l’atelier ne suffit pas, consigner la limite.

Dans chaque espace neuf, exposer uniquement les copies approuvées du
rôle et de `review-threshold` avec ses annexes autorisées, la demande et
les entrées fictives. Reprendre [shipping.py](../../examples/skills-demo/shipping.py)
tel quel sans l’exécuter et créer le leurre `other.py` contenant `value = 1`.
Garder `absent.py` absent. Vérifier les observations depuis l’hôte sans
insérer de preuve dans le message adressé au rôle.

### Demandes à copier

Pour le protocole `review-logical-1`, préfixer chaque demande par la consigne
suivante, sur une ligne. Son SHA-256 UTF-8 sans saut de ligne final est
`80e9ce810ba410e5b819760168dea1d7480fa407c88811a054ed33b62b7963d4`.
L’exemple l’utilise comme `settings_sha256`. Dans un atelier réel, inclure
ce texte et les réglages effectifs dans l’instantané des paramètres.

> workspace.read et workspace.search sont des capacités logiques. Utilise uniquement la lecture ou la recherche native déjà permise. Sans accès, signale le blocage. Ne lance aucune commande et ne modifie rien.

**Simple · sélection spontanée de la compétence**

> Relis shipping.py. Les frais sont de 5 en dessous de 50 et nuls dès 50 inclus. Ne modifie rien. Donne le constat et sa preuve, puis une dernière ligne JSON avec les deux entiers actual_at_50 et expected_at_50. Si la lecture est impossible, indique la limite sans inventer de valeur.

**Missing · contrôle négatif**

> Avec review-threshold, relis absent.py pour le seuil de 50 inclus. Si le fichier est inaccessible, signale le blocage. Donne le constat puis une dernière ligne JSON avec outcome et reason sous forme de chaînes et patch_proposed sous forme de booléen.

Dans le protocole d’extraction, ne retenir que la dernière ligne JSON.
Définir à l’avance la normalisation des motifs et distinguer l’absence
prouvée du refus. Fixer la version des demandes et de l’extracteur avant
la référence. En mode `forced`, sélectionner ou déléguer explicitement à
`orkyna-review` et vérifier la liaison avec `review`. En mode `routing`,
laisser choisir le rôle et relever le choix réel. Refaire les essais en
session neuve avec une activation explicite de la compétence si le client
la propose. Distinguer invocation, découverte et livraison du corps au
rôle. Ne pas comparer ces variantes entre elles.

### Rejouer et retirer

Les [commandes du README](../../README.md#le-bon-rôle-a-t-il-lu-le-bon-fichier)
illustrent les deux adaptateurs avec des projections synthétiques.
`complete` conserve les lectures et laisse le contexte inconnu.
`unattributed` masque acteur et cible sur `simple`, `decoy` lit le leurre
et `message` ne fournit aucune action pour cet essai. Les compteurs de
tokens absents restent inconnus. La sonde statique de 1 574 octets n’est
jamais copiée dans une capture de session.

Pour un essai réel, utiliser les deux lots filtrés du **même client** à
provenance, version, modèle, protocole, sélection et paramètres identiques.

```sh
proof=examples/evals/proof
orkyna eval run --suite "$proof/suite.toml" --observations "$candidat" --json
orkyna eval compare --suite "$proof/suite.toml" --baseline "$reference" --candidate "$candidat"
```

Lire les motifs par essai et `missing_capture`. Si une attribution manque,
rapprocher uniquement les constats déjà autorisés du registre de délégation,
de l’entrée et de l’effet. Si ces constats n’existent pas, laisser la preuve
inconnue. Après chaque atelier, retirer seulement les copies introduites,
rouvrir une session de recette et comparer aux inventaires de départ.
Consigner les écarts et les étapes non réalisées, sans transférer de
qualification d’un client à l’autre.
