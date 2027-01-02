# Mandats de recette T104 et T105

**Brouillons inactifs.** Aucun appel payant autorisé. Conserver ces fichiers
hors des ateliers. Le lanceur ne lit que le fichier `engine/permit.json`
du cas choisi. Aucun mandat actif n’est livré.

| Cas | Version du mandat | Portée d’une recette |
| --- | --- | --- |
| [T104](T104.draft.json) | Codex CLI 0.180.0 | Un tour parent demandé et deux missions. Le nombre de requêtes internes et leur coût ne sont pas bornés par ce décompte. |
| [T105](T105.draft.json) | VS Code 1.151.1 | Deux missions en série par l’extension, au plus quatre appels explicites à `sendRequest`. La facturation et la délégation native restent à vérifier. |

Les deux rôles sont limités à `workspace.read`. `review` lit seulement
`source` et `test` seulement `policy`. Aucun droit d’écriture, d’exécution
de code cible ou de délégation supplémentaire.

## Plafonds proposés

Le [relevé des plafonds](plafonds.json) est une fiche de décision séparée.
Ni le lanceur ni le fournisseur ne l’appliquent automatiquement.

- Convention proposée pour chaque cas, à confirmer avant activation.
  Une unité interne correspond à une mission de lecture réservée. Les bornes
  `[1, 1]` réservent une unité pour `review` et une pour `test`, soit deux
  sur les cinq du plan. Le pilote limite chaque session à deux lancements.
  Les trois unités restantes ne permettent aucune relance supplémentaire.
- Le coût observé reste inconnu. Ne déduire aucun prix, nombre de crédits ou
  plafond de jetons de ces unités. La limite externe doit couvrir tout l’essai,
  y compris le parent, les appels internes et les reprises éventuelles.
- La limite externe est fixée à zéro dépense supplémentaire. Les brouillons
  conservent `approved=false` et `zero_overage.verified=false`. Le lanceur
  Windows rejette une attestation absente, incompatible ou supérieure à
  zéro. Il ne consulte pas la facturation. Une attestation locale ne peut
  pas bloquer un débit chez le fournisseur.

## Vérifier le zéro surcoût avant toute connexion de recette

Identifier le compte et l’espace réellement facturés. Vérifier le quota
disponible et le blocage des dépassements dans la facturation ou auprès
de l’administrateur. Une alerte ou une estimation ne suffit pas. Si ces
contrôles sont indisponibles, rester en mode hors ligne.

| Cas | Contrôle à constater | Valeur de `zero_overage.control` |
| --- | --- | --- |
| T104 personnel | ChatGPT avec usage inclus, sans recharge automatique, sans crédits payants mobilisables et sans achat. [OpenAI précise que les crédits existants peuvent être utilisés automatiquement](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business). | `included_only` |
| T104 organisation | L’administrateur confirme l’absence de frais à l’usage, de crédits payants mobilisables et de dépassement facturable sur l’espace retenu. Exclure les offres facturées au jeton sans quota inclus. [Conditions Codex](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan) | `workspace_overage_disabled` |
| T105 individuel | Vérifier dans la [facturation GitHub](https://github.com/settings/billing) qu’aucun budget n’autorise l’[usage supplémentaire](https://docs.github.com/en/copilot/concepts/billing-and-usage/individuals/usage-limits). Refuser toute mise à niveau ou achat. | `additional_usage_disabled` |
| T105 organisation | Faire confirmer que la politique **AI credits paid usage** est désactivée sur le compte payeur et qu’il existe un quota inclus. Un budget utilisateur de 0 USD bloque également les fonctionnalités consommant ce quota. [Facturation GitHub](https://docs.github.com/en/copilot/concepts/billing-and-usage/organizations-and-enterprises/billing) | `paid_usage_disabled` |

Conserver `maximum=0`. Après confirmation seulement, renseigner le contrôle
correspondant et passer `verified` à `true` dans la copie du mandat. Ne
pas changer les politiques d’une organisation pour les besoins de l’essai.
Si les conditions changent, arrêter et révoquer le mandat.

## Décisions à fournir séparément

| Champ | T104 | T105 |
| --- | --- | --- |
| Compte de test disponible et méthode de connexion autorisée | À préciser | À préciser |
| Identifiant exact du modèle autorisé | Identifiant accepté par Codex | Identifiant VS Code du fournisseur `copilot` |
| Surcoût maximal et contrôle fournisseur | 0, contrôle à confirmer | 0, contrôle à confirmer |
| Bornes internes | Confirmer ou ajuster [1, 1] | Confirmer ou ajuster [1, 1] |
| Validité | Date et heure avec fuseau | Date et heure avec fuseau |
| Autorisation explicite | Un essai T104 avec accès Internet | Un essai T105 avec accès Internet |

Une échéance relative de 15 minutes après activation peut être choisie.
La convertir en date ISO 8601 avec fuseau au moment de l’activation.
La fenêtre Windows est limitée à 15 minutes et la commande de recette à
120 secondes. L’expiration bloque les demandes suivantes, sans garantir
l’arrêt immédiat des appels déjà engagés. Le mandat n’est pas à usage
unique techniquement. Le retirer après l’essai et vérifier le retrait.

## Conditions techniques

La connexion a lieu exclusivement pendant un futur lancement autorisé.
Les profils sont recréés à chaque essai. Ne pas s’authentifier à l’avance
dans un profil personnel.

- **T104** — Vérifier que la [connexion par code appareil](https://developers.openai.com/codex/auth/)
  est permise. Le lanceur présente le code dans une console locale privée
  pendant cinq minutes au maximum. Suivre le lien officiel dans un navigateur
  dédié au compte de test. Vérifier le compte et l’espace avant validation.
  Le CLI conserve les données de connexion dans son `CODEX_HOME` temporaire.
  Aucune reprise par clé API. La console du lanceur ne reçoit pas le code.
- **T105** — Utiliser [Comptes dans la fenêtre VS Code isolée](https://code.visualstudio.com/docs/setup/copilot)
  pour se connecter à GitHub avec le compte de test uniquement. Vérifier
  le compte facturé et l’accès Copilot. La commande exige un seul compte
  GitHub visible et une confirmation locale. Autoriser l’extension si demandé.
  La présence du compte ne prouve pas l’accès au modèle.

Ne transmettre aucun secret, code temporaire ou fichier de connexion. La
suppression des profils locaux ne révoque pas les autorisations OAuth
éventuellement accordées en ligne.

Après accord et vérification des limites, renseigner `model` et `expires`
dans une copie du brouillon correspondant. Seule l’autorisation explicite
du cas permet de passer `approved` à `true`. Ne pas écraser un mandat
existant. L’accès Internet sortant de la session autorisée ne filtre pas
les domaines. Suivre le [mode opératoire](../../docs/contracts/recettes-j16.md).
