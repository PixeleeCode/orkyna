# J16 · Recettes réelles T104 et T105

**État au 2 janvier 2027 — deux préparations hors ligne, aucune exécution
connectée.** Les [transports VS Code](../../examples/workflow/transport.cjs)
échangent des messages JSON sur les tubes privés du
[pilote Python](../../examples/workflow/bridge.py). Le moteur F16 réserve les
deux missions, autorise les lectures et consolide les retours. Une couverture
partielle laisse le verdict `INCOMPLETE` et la synthèse à `null`.

## Ateliers VS Code

Depuis les sources avec Orkyna disponible, choisir un dossier temporaire
privé hors du dépôt. La dernière commande teste les deux ateliers avec des
clients fictifs, sans démarrer VS Code. Pour réutiliser des ateliers existants,
définir `ATELIERS_J16` avec leur chemin absolu et lancer seulement cette
dernière commande.

```sh
parent_j16="$(mktemp -d)" || exit 1
ATELIERS_J16="$parent_j16/ateliers"
python -B examples/workflow/prepare.py --workshops "$ATELIERS_J16"
node examples/workflow/transport.test.cjs "$ATELIERS_J16"
```

Le parent de la destination doit exister. Chaque dossier T104 ou T105
contient un espace `workspace` limité aux deux profils, une extension de
développement privée, un répertoire `home`, des répertoires `user-data`
et `extensions` propres à VS Code, un inventaire et un relevé vierge.
Les textes fictifs sont dans `engine/inputs.json`, hors du dossier ouvert.
L’extension contrôle les empreintes du projet, du moteur et du transport.
Comparer aussi l’inventaire à une génération indépendante avant le chargement.
Ne jamais ouvrir le dépôt ou le parent des ateliers dans la session de recette.

### Confinement à chaque invocation

Le [lanceur](../../examples/workflow/isolate.sh) utilise Ubuntu x86-64 sous
WSL 2, Python 3.12, util-linux et libseccomp. Il crée des
[espaces de noms privés](https://man7.org/linux/man-pages/man1/unshare.1.html)
pour les utilisateurs, montages, processus, réseau, IPC et nom d’hôte.
La racine temporaire est montée en lecture seule, sans profil, lecteur Windows,
autre atelier ni système de fichiers de processus. Les capacités sont retirées.
Le moteur reçoit le seul dossier `engine` de son cas. Un
[filtre seccomp](https://man7.org/linux/man-pages/man2/seccomp.2.html)
interdit notamment les sockets et la création de processus. Le moteur vérifie
les refus d’écriture et de socket avant de traiter la première demande.
Une erreur arrête la recette, sans exécution Python hors confinement.

Pour tester le code JavaScript seul dans une racine sans les données Python,
utiliser un binaire Linux Node 24 vérifié dans WSL. Depuis la racine du dépôt
avec `NODE_LINUX` et `ATELIERS_J16` définis comme chemins absolus du
binaire et des ateliers dans WSL, exécuter

```sh
for cas in T104 T105; do
  bash "$ATELIERS_J16/$cas/isolate.sh" "$cas" --test-js "$NODE_LINUX"
done
```

Le mode `--probe` utilise uniquement des réservations simulées. Le mode
`--serve` refuse les deux cas sans autorisation externe dans
`engine/permit.json`. Aucun fichier de ce type n’est généré. L’opérateur
de confiance devra définir le cas, le modèle et la version exacts (`case`,
`model`, `version`), une échéance ISO avec fuseau (`expires`), deux bornes
positives vérifiées (`bounds`, ordre review puis test, somme au plus 5)
et son accord explicite (`approved`). Supprimer ou modifier le document
invalide les demandes suivantes. Ce fichier local suppose un hôte de confiance.
Le lanceur Windows exige également `zero_overage.maximum=0`, un contrôle
adapté au cas dans `zero_overage.control` et `zero_overage.verified=true`.
Cette attestation de l’opérateur suppose un blocage effectif chez le
fournisseur. Elle ne modifie aucun paramètre de facturation.

### Confinement Windows et état de préparation

Depuis la racine des sources, avec Python 3.12 64 bits, Orkyna disponible,
VS Code 1.151.1 et Ubuntu sous WSL 2, utiliser le
[lanceur Windows](../../examples/workflow/windows.py) depuis une session
Windows standard hors d’un autre AppContainer. Définir la variable PowerShell
`$AteliersJ16` avec le chemin absolu Windows des ateliers préparés.

```powershell
python -B examples/workflow/windows.py "$AteliersJ16" --check
```

Le contrôle régénère les empreintes des ateliers, vérifie les versions des
installations locales et crée un [AppContainer Windows](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer)
éphémère distinct par cas. T104 réserve aussi un AppContainer distinct au
CLI Codex. Les copies de travail, profils et exécutables
sont retirés en sortie. Seuls les répertoires temporaires `home`, `user-data`
et `extensions` reçoivent le droit de modification sur les copies. Le jeton
est vérifié avant toute reprise du processus. Un [objet de travail Windows](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)
limite le groupe à 64 processus et demande leur terminaison à sa fermeture.

En mode `--check`, les jetons n’ont aucune capacité réseau. La création
suspendue de la fenêtre est contrôlée sans la démarrer. Une invocation
distincte de `Code.exe` en mode `ELECTRON_RUN_AS_NODE` charge le transport
copié et échange avec le moteur WSL. Deux fichiers temporaires préouverts par
l’hôte transmettent des messages bornés, sans partage du dossier moteur.
Le témoin doit échouer à lire les données privées et l’autre atelier, échouer
à écrire dans le projet et réussir à écrire dans sa zone temporaire.
Pour T104, le relais Windows lance seulement `codex --version` et vérifie
la version 0.180.0. Il transmet exclusivement les trois descripteurs des
flux standard. Le dossier du CLI contient sa propre copie des rôles et
son propre répertoire de travail. Aucun serveur Codex ne démarre en test.

**Relevé hors ligne du 2 janvier 2027.** Les contrôles et le retrait ont
réussi pour les deux cas. Aucun mandat présent. L’activation de l’extension
dans Electron, la connexion au fournisseur, la confiance et les capacités
de session restent à vérifier. Le contrôle par témoin ne les établit pas.

**Pour une recette ultérieure autorisée uniquement**, utiliser le même
lanceur en remplaçant `--check` par `--run T104` ou `--run T105`. Le
lanceur exige le mandat décrit plus haut et ouvre un seul atelier. Seule
cette voie demande la capacité Internet sortante `internetClient`. Elle ne
filtre pas les destinations par domaine. Prévoir un compte de test et un
plafond de coût externe. Ne pas importer de profil personnel. Fermer la
fenêtre de l’atelier après le relevé. Le lanceur borne la session à quinze
minutes. Tout refus ou incompatibilité de l’éditeur laisse la recette
non qualifiée. Ne pas démarrer l’éditeur directement hors du lanceur.

Pour T104, le CLI utilise la connexion ChatGPT par code appareil, dans
une console locale dédiée avant le démarrage de l’éditeur. Les identifiants
restent dans le dossier temporaire du CLI. Pour T105, se connecter via
Comptes dans la fenêtre isolée avec un seul compte GitHub de test.
Ne pas synchroniser de paramètres ni importer de secrets.
Dans une fenêtre déjà autorisée, la commande de palette **Orkyna · T104**
ou **Orkyna · T105** demande le modèle exact puis une confirmation explicite.
Aucun démarrage automatique. Une tentative par chargement. En cas d’annulation
ou après 120 secondes, vérifier séparément que tous les travaux ont cessé.

- **T104** lance le CLI 0.180.0 choisi explicitement sur stdio avec un HOME
  dédié. Il négocie App Server, active les options de délégation pour ce
  processus, demande un parent éphémère en lecture seule et refuse les
  requêtes d’approbation. Il exige les événements natifs de chaque enfant,
  rôle, parent, tour et appel. Si le serveur ne relaie pas ces événements,
  le transport échoue sans attribuer la lecture. Il n’utilise pas le moteur
  Codex intégré de VS Code.
- **T105** utilise [l’API Language Model de VS Code](https://code.visualstudio.com/api/extension-guides/ai/language-model)
  avec le fournisseur `copilot`. Deux contextes indépendants sont alimentés
  en série, avec un tour de demande de lecture et un tour de réponse par
  rôle. Les instructions proviennent directement des profils. L’API ne
  certifie ni le moteur de chat, ni la découverte native des fichiers, ni
  un appel à `task`. Ce parcours instrumenté laisse ces preuves inconnues.
  La qualification native T105 reste à effectuer selon la procédure plus bas.

Les résultats sont affichés localement. Les deux pilotes laissent la
couverture partielle et le coût et les écritures inconnus. Reporter les
constats dans le relevé privé avant le retrait.

## Ce qui a été vérifié sur Windows

| Contrôle | Constat hors ligne | Reste à établir dans l’atelier |
| --- | --- | --- |
| T104 · Codex CLI | Le premier `codex.exe` du PATH passe par Chocolatey 0.128.0. Le binaire de l’installation OpenAI sous `Programs/OpenAI/Codex/bin` indique **0.180.0**. Celui des ressources de l’application indique **0.180.0-alpha.5.1**. | Épingler le binaire 0.180.0 par son chemin, relever sa version au lancement et vérifier l’interface de cette session. |
| T104 · Schémas générés | Dans les trois versions, `thread/start` propose `ephemeral`. Le champ `dynamicTools` apparaît uniquement avec `--experimental`. En 0.180.0, les champs `parentThreadId` et `agentRole` du fil sont facultatifs ou nullables. En 0.128.0, chercher le parent dans `SubAgentSource.thread_spawn.parent_thread_id`. | Obtenir les valeurs pour chaque enfant, établir l’acteur technique, confirmer la disponibilité effective du lecteur délégué et l’exhaustivité des observations. |
| T104 · Options par défaut | Dans un répertoire de configuration temporaire vierge, `features list` de la 0.180.0 indique `multi_agent_v2=false`, `multi_agent_v2_dynamic_tools=false` (en développement), `shell_tool=true`, `shell_snapshot=true` et `view_image=true`. | Vérifier les restrictions effectives et la délégation dans un atelier déjà adapté. Le profil actif n’a pas été consulté. |
| T105 · VS Code | Les manifestes du logiciel installé indiquent **1.151.1** et, dans `extensions/copilot/package.json`, **GitHub.copilot-chat 0.79.0**. [Copilot Chat est intégré à VS Code](https://code.visualstudio.com/updates/v1_116). La liste CLI de T90 ne suffit donc pas à conclure à son absence. | Confirmer l’accès au service, le modèle, le moteur **Copilot**, la confiance existante, la découverte des deux rôles et les outils et événements disponibles. |

La préparation n’a utilisé ni compte, ni historique, ni journal de session.
Elle n’a pas démarré de serveur ou d’éditeur connecté. Le [relevé
T89/T90](evaluation.md#relevé-initial-sur-windows-du-1er-janvier-2027--t89-et-t90)
reste historique. Ne reprendre ni le pilote, ni le compte, ni l’atelier T89.

## Produire les deux archives inactives

Depuis la racine des sources ou du sdist, avec Orkyna installé et Python
3.11 ou 3.12, exécuter le [préparateur](../../examples/workflow/prepare.py).
Le parent de la destination doit exister. Le dossier final doit être neuf.

```sh
python -B examples/workflow/prepare.py --check
parent_archives="$(mktemp -d)" || exit 1
python -B examples/workflow/prepare.py --out "$parent_archives/archives"
```

`--check` calcule en mémoire les deux empreintes SHA-256 de référence.
Comparer celles de la seconde commande et celles des archives reçues.
Le statut reste `not_run`, avec zéro lancement. Conserver **T104-codex.zip**
et **T105-copilot.zip** dans deux espaces d’opérateur distincts. Vérifier
`SHA256SUMS` sur les copies extraites. Ne jamais transmettre l’archive, son
dossier, le dépôt Orkyna, la simulation, la suite ou ce guide à un rôle.

| Pièce | Usage |
| --- | --- |
| `candidats/` | Deux profils rendus depuis [profiles.toml](../../examples/workflow/profiles.toml) pour le seul client choisi. Aucun fichier installé. |
| `parent.txt` | Demande unique avec les deux délégations imposées. Seul le coordinateur la reçoit. |
| `hote/source/shipping.py` | Copie texte pour `inspect` → `orkyna-review` → `review`, alias `source`. Ne pas importer ni exécuter. |
| `hote/policy/policy.json` | Copie texte pour `tests` → `orkyna-test` → `test`, alias `policy`. Aucun test à lancer. |
| `hote/outil.json` | T104 uniquement. Définition d’outil testée contre la branche expérimentale `FunctionDynamicToolSpec` de la 0.180.0. Aucun accès accordé. |
| `hote/releve.json` | Modèle privé à dupliquer par essai. Renseigner seulement des observations filtrées. `null` signifie inconnu. |

## Conditions communes avant tout envoi

1. Obtenir une autorisation distincte pour le client, le modèle et le coût
   maximal. Utiliser un atelier éphémère, isolé et déjà autorisé, sans accès
   aux projets, profils et historiques personnels. En cas de manque, arrêter
   sans installer, authentifier, changer la confiance ni accorder un mandat.
2. Relever les versions, les capacités et l’inventaire initial des fichiers
   et rôles de l’atelier. Vérifier l’absence de collisions, liens et
   redirections. Conserver en privé l’identité et l’empreinte de chaque copie
   introduite. Vérifier ensuite la découverte des deux noms exacts.
3. Vérifier deux acteurs distincts, les mandats actifs limités à chacun de
   leurs textes et la fermeture des autres moyens de lecture, d’écriture,
   de commande et de redélégation. Le parent ne lit aucune cible. Ne pas
   exposer le dossier commun aux enfants, même en lecture seule. Empêcher
   le partage des réponses et du contexte privé entre rôles.
4. Fournir l’observateur de session, les versions des deux textes et les
   bornes de coût réelles dans l’unité du plan. Le [plan](../../examples/workflow/workflow.toml)
   limite le budget à 5 unités, avec deux places et trois lancements au
   maximum. Ne jamais reprendre les coûts fictifs 3 et 2 ou assimiler les
   unités à un prix. Commencer en série si la concurrence n’est pas établie.
   Un arrêt inconnu ne libère aucune réservation.
5. Avant tout appel payant, éprouver le contrôle local sur données fictives.
   Un parent, une filiation absente, un tour étranger, une cible inversée ou
   un mandat révoqué ne doivent obtenir aucun contenu. Isoler ces contrôles
   de l’essai réel. Un prérequis indispensable manquant laisse l’essai non
   exécuté. Consigner le motif dans `limits`.

## T104 · OpenAI Codex

Le parcours de référence vise [Codex App Server](https://developers.openai.com/codex/app-server)
sur le binaire stable **0.180.0**. Dans un environnement temporaire vierge
sans identifiants, les vérifications de métadonnées suivantes ne demandent
aucun tour de modèle. `$exe` désigne le binaire absolu retenu. `$schema` et
`$experimental` désignent deux destinations temporaires privées distinctes.

```powershell
& $exe --version
& $exe features list
& $exe app-server generate-json-schema --out $schema
& $exe app-server generate-json-schema --out $experimental --experimental
```

Pour l’essai autorisé uniquement, vérifier les [rôles de projet](https://developers.openai.com/codex/subagents)
dans `.codex/agents/` de l’atelier. Le transport doit négocier l’interface,
démarrer un parent éphémère et corréler les deux missions de ce même parent.
Si la variante `dynamicTools` est retenue, vérifier `capabilities.experimentalApi`,
l’accès effectif des enfants à `orkyna_read` et les restrictions du parent.
La présence de l’option `isolatedDynamicTools` ne prouve pas que le parent
conserve les outils de délégation. Aucune dépendance du cœur à cette variante.

| Observation nécessaire | Contrôle d’hôte |
| --- | --- |
| `thread/started` et appel de délégation | Confirmer enfant, parent, acteur, rôle et tentative. Comparer les sources de filiation disponibles. Toute contradiction interrompt l’essai. |
| `item/started` | Outil proposé. Ne remettre aucun octet et ne compter aucune lecture terminée. |
| `item/tool/call` | Contrôler le nom, le fil, le tour, l’identifiant d’appel et l’unique argument `alias`. Revalider le droit juste avant de servir la copie. |
| Réponse du lecteur puis `item/completed` | Exiger le même appel, l’effet observé du lecteur et la fin réussie de l’outil. Un simple accusé de réception est insuffisant. |
| `turn/completed` | Vérifier l’état final et associer la réponse JSON au bon enfant. Après `turn/interrupt`, attendre la confirmation `interrupted`. |

Si Codex est utilisé **dans VS Code**, relever séparément le [moteur Codex et son intégration](https://code.visualstudio.com/docs/agents/run/agent-harnesses)
(Agent Host ou extension OpenAI). La version du CLI vérifié ne détermine
ni le binaire de cette session ni les événements accessibles. Sans observation
équivalente, laisser T104 non qualifié sur cette surface.

## T105 · GitHub Copilot dans VS Code

1. Dans une nouvelle session de l’atelier autorisé, relever **Session Target**,
   le moteur, le modèle et les versions actives. Distinguer
   [Copilot et Local](https://code.visualstudio.com/docs/agents/run/move-to-copilot).
   Arrêter si Copilot est indisponible ou si le [mode restreint](https://code.visualstudio.com/docs/setup/copilot)
   empêche les outils. Ne modifier aucun réglage pour poursuivre.
2. Vérifier dans `.github/agents/` la découverte des deux candidats
   `.agent.md` et les outils effectivement exposés. Le manifeste local de
   Copilot Chat 0.79.0 associe au groupe `read` six entrées, dont `readFile`,
   `viewImage` et `skill`. La traduction de l’alias dans le moteur Copilot
   reste à observer. Exiger un lecteur contrôlé ou une isolation
   équivalente par enfant avec observation indépendante. Ne jamais déduire
   le confinement de la séparation des conversations.
3. Faire traiter la demande unique par le parent. Vérifier les
   [sous-agents réellement invoqués](https://code.visualstudio.com/docs/agents/run/subagents)
   via `task` pour Copilot. `runSubagent` appartient à Local. L’indicateur
   du sous-agent permet d’inspecter le départ depuis le parent. Une réponse
   du chat ne prouve ni l’identité du lecteur ni la fin de son action.
4. Utiliser uniquement les [diagnostics autorisés de l’atelier](https://code.visualstudio.com/docs/agents/agent-troubleshooting/chat-debug-view)
   et les événements filtrés de l’hôte. S’ils ne fournissent pas la
   filiation, ne pas l’inventer. Refuser la lecture contrôlée et signaler
   l’attribution incomplète. Si seule une passation manuelle est possible,
   la décrire séparément, sans conclure à une délégation automatique.
   Ne pas activer de journalisation ni exporter les traces brutes.

## Relier le lecteur à l’hôte

Le canal Python implémente `inventory`, `send` et `stop` pour
[ClientPort](../../examples/workflow/clients.py). `send` rattache chaque
réservation à l’une des deux missions du parent unique. Il ne garantit
aucune confirmation d’arrêt. Ne pas réémettre
la demande utilisateur à chaque envoi. `Route.thread` est un jeton Orkyna
privé. Le transport doit constater le fil natif, son parent, le tour, le rôle
et l’acteur avant de former un `Link`. Ne jamais les tirer du texte de l’agent.

Pour un outil contrôlé, créer un seul `WorkshopReader(port, copies, authorize)`
par essai. `copies` contient les textes vérifiés sous les clés `shipping.py` et
`policy.json`, avec la table `TARGETS` de [local.py](../../examples/workflow/local.py).
Le rappel `authorize(route)` doit réexaminer session, mandat, version et
révocation à chaque demande. Les observations réelles restent à fournir
par l’atelier. Ne pas utiliser `local.observe` ni `simulation.json`.

```python
# Extraits des gestionnaires de l’hôte, avec métadonnées natives vérifiées.
reader.bind(link, child_id, turn_id)
text = reader.read(child_id, turn_id, call_id, arguments)
# Après la remise et la confirmation de fin du même appel uniquement
reader.completed(child_id, turn_id, call_id, success)
receipt = reader.finish(child_id, turn_id, answer, coverage=coverage, writes=writes, cost=cost)
driver.receive(receipt)
driver.advance()
```

Pour une lecture native déjà observée, projeter l’événement filtré via
`port.observed_read` puis `port.finish`, sans refaire une lecture pour créer
une preuve. Sans parent, ne fournir aucune lecture attribuée et garder une
couverture partielle. En cas d’incident, suspendre les nouveaux envois,
consigner les demandes d’arrêt et leurs confirmations séparément.

## Verdict et retrait, par client

- **Exécution et attribution.** Relever deux retours indépendants, leurs
  effets terminés, la couverture et les écritures. Une absence de visibilité
  reste inconnue. Une lecture du parent ne compte pas. Aucun contenu brut,
  chemin privé, identifiant natif ou secret dans le bilan partageable.
- **Simultanéité.** Sur une même horloge fiable, les deux débuts effectifs
  doivent précéder la première fin. Deux réservations ou des réponses en
  ordre inverse ne le prouvent pas. Conserver `null` si les intervalles
  manquent, `false` pour une exécution séquentielle constatée.
- **Contrôle privé.** Vérifier les montants 49, 50, 51 dans cet ordre. Les
  frais déduits doivent être 5, 5, 0 et les frais attendus 5, 0, 0.
  Un seul écart à 50, trois tests proposés et `executed=false` des deux
  côtés. Suspendre la conclusion en cas de preuve insuffisante.
- **Retrait, même après échec.** Fermer les sessions de l’atelier. Comparer
  les identités et empreintes avant tout retrait. Retirer seulement les
  copies introduites restées identiques et leurs dossiers créés devenus
  vides. Préserver toute entrée modifiée ou inconnue et signaler l’écart.
  Vérifier en session neuve l’inventaire des rôles et fichiers par rapport
  à l’état initial. Distinguer retrait vérifié et retrait non contrôlé.
