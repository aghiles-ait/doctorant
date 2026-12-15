# AI Research Doctorant

Laboratoire de recherche assisté par IA, piloté depuis Claude Code : à partir d'un sujet, un agent
« doctorant » cherche la littérature (arXiv, OpenAlex), lit les publications, établit des gaps
appuyés sur des preuves vérifiées, formule des questions et hypothèses, compare des solutions, les
soumet à une revue critique indépendante et rédige un Research Proposal. Deux validations humaines
(Gate 1 : gaps retenus ; Gate 2 : Proposal) ne peuvent être prises que par toi, dans ton terminal.

- Conception : [specs.md](specs.md)
- Exploitation au quotidien (suivre un projet, décisions, déblocage, sauvegarde, coûts) :
  [docs/exploitation.md](docs/exploitation.md)

## Prérequis

- Python ≥ 3.12
- [Claude Code](https://docs.claude.com/en/docs/claude-code) (commande `claude`)
- Node.js ≥ 18, seulement pour l'interface web

## Installation

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest                       # vérifie l'installation (hors réseau)

# Facultatif : clé API OpenAlex gratuite (https://openalex.org/settings/api)
cp .env.example .env                   # puis renseigner OPENALEX_API_KEY et OPENALEX_MAILTO

# Facultatif : interface web, à recompiler après chaque mise à jour de web/
cd web && npm install && npm run build && cd ..
```

Le fichier `.env` n'est pas chargé automatiquement : avant de lancer `claude` ou la CLI,
`set -a; source .env; set +a`. Sans clé, OpenAlex limite les requêtes à un petit budget quotidien
partagé par adresse IP (0,10 $ par jour), vite épuisé par une recherche bibliographique.

## Lancer un projet

À la racine du dépôt :

```bash
claude --agent doctorant
```

puis, par exemple :

> Démarre un projet sur la gouvernance décentralisée de l'IA, période 2022-01-01 → 2026-11-30.

L'agent rédige `scope.md` (périmètre, critères d'inclusion et d'exclusion), cherche, trie, fait lire
chaque publication incluse par l'agent `paper-reader`, puis établit et classe les gaps. Il s'arrête à
la **Gate 1**.

Lance-le avec `--agent doctorant` plutôt que de demander « utilise l'agent doctorant » dans une
session `claude` ordinaire : il doit être la conversation principale pour lancer lui-même ses
sous-agents (`paper-reader`, `scientific-reviewer`). Lancé comme sous-agent, il s'arrête et te demande
de lancer chaque lecture à sa place.

**Sans surveillance** (l'agent s'arrête de lui-même aux gates) :

```bash
claude -p --agent doctorant --permission-mode acceptEdits "Démarre un projet sur …"
```

Les commandes autorisées sont dans [.claude/settings.json](.claude/settings.json) ; en mode `-p`,
tout le reste est refusé.

### Ensuite

1. **Gate 1** : lis `research/projects/<id>/gaps.json`, `alignment.json` et `literature-review.md`
   (ou l'interface web), puis décide dans **ton propre terminal**, hors de Claude Code :
   ```bash
   .venv/bin/research-lab gate status <id>
   .venv/bin/research-lab gate approve <id> --gap GAP-001 --comment "…"   # ou : gate revise <id> --comment "Chercher aussi …"
   ```
2. Relance `claude --agent doctorant` (« Poursuis le projet <id> ») : questions, hypothèses,
   solutions, revue critique par `scientific-reviewer`, rédaction du Proposal. Il s'arrête à la **Gate 2**.
3. **Gate 2** : lis `research-proposal.md` et `scientific-review.json`, puis `gate approve` ou
   `gate revise` dans ton terminal.

À tout moment :

```bash
.venv/bin/research-lab project resume <id>   # où en est le projet, ce qui bloque la suite
.venv/bin/research-lab costs report <id>     # coût en équivalent API, par agent et par état
.venv/bin/research-lab serve --open          # interface web (section suivante)
```

Une session coupée ne perd rien de ce qui a été enregistré : relance l'agent, il reprend avec
`project resume`.

## Interface web et API REST

Un seul serveur (FastAPI, `127.0.0.1` seulement) sert l'interface React et l'API REST :

```bash
cd web && npm install && npm run build && cd ..   # une fois, puis après chaque mise à jour de web/
.venv/bin/research-lab serve --open               # http://127.0.0.1:8765, Ctrl+C pour arrêter
.venv/bin/research-lab serve --port 9000          # autre port
```

- **Interface** : http://127.0.0.1:8765. Tous les projets, diagramme d'état cliquable, livrables de
  chaque état, prochaine étape, revues, qualité, coûts ; onglet « Paramètres » pour les réglages
  communs (`config/`). Elle lit la base à l'ouverture : recharger la page pour actualiser. Si
  `web/dist` n'est pas compilé, `serve` le signale et ne sert que l'API.
- **API REST** : documentation interactive (Swagger) sur http://127.0.0.1:8765/api/docs, schéma
  OpenAPI sur `/api/openapi.json`. Les écritures passent par les mêmes opérations et contrôles que la
  CLI, et sont refusées depuis une origine autre que locale.

| Méthode et chemin | Rôle |
|---|---|
| `GET /api/projects`, `GET /api/projects/{id}` | Projets ; tout un projet (état, historique, corpus, preuves, gaps, questions, solutions, revues, qualité, coûts) |
| `GET /api/projects/{id}/files/{name}` | Livrable exporté (`gaps.json`, `papers.json`…) |
| `GET /api/projects/{id}/documents/{name}` | Document rédigé (`scope.md`, `literature-review.md`, `research-proposal.md`) |
| `GET /api/papers/{paper_id}/pdf` | PDF d'une publication |
| `GET /api/workflow` | États du workflow et livrables de chaque état |
| `GET /api/config`, `PUT /api/config/{name}` | Réglages de `config/` (validés, commentaires conservés) |
| `POST /api/projects` | `project init` |
| `PUT /api/projects/{id}/documents/scope.md` | Dépôt de `scope.md` (état `SCOPING`) |
| `POST /api/projects/{id}/transition` | `project transition [--force]` (`force` : retour en arrière seulement, jamais vers une gate) |
| `POST /api/projects/{id}/search` | `watch search` |
| `POST /api/projects/{id}/fulltext` | `fulltext fetch` |
| `POST /api/projects/{id}/papers/pdf?filename=…[&doi=…\|&arxiv_id=…]` | `corpus add-pdf` (corps : le PDF, `application/pdf`) |
| `POST /api/projects/{id}/papers/{paper_id}/screen`, `GET /api/projects/{id}/screening` | « Trier maintenant » : lance l'agent `paper-screener` sur une publication candidate ; sessions en cours |
| `POST /api/projects/{id}/repair` | `project resume --repair` |
| `POST /api/projects/{id}/delete` | `project delete` (identifiant à retaper) |
| `POST /api/costs/sync` | `costs sync` |
| `POST /api/backup` | `db backup` dans `backups/<date>/` |

Les décisions humaines (gates, `eval rate`) n'ont pas d'équivalent dans l'interface ni dans l'API :
elles restent dans ton terminal.

**« Trier maintenant »** (sous « Ajouter un PDF téléchargé », pour chaque publication ajoutée à la main) :
seule action de l'interface qui lance un agent. Le serveur démarre en arrière-plan
`claude -p --agent paper-screener`, limité à `Read`, `corpus show` et `corpus decide` ; l'agent décide sur
le titre et le résumé selon `scope.md` (raison `§N — …`), la page se met à jour à la fin. Sortie de la
session : `research/projects/<id>/runs/`, coût compté dans le projet. La commande `claude` est cherchée
dans `RESEARCH_LAB_CLAUDE`, le `PATH`, puis `~/.local/bin/claude`.

**Développer l'interface** : laisser tourner `research-lab serve`, puis `cd web && npm run dev`
(Vite, rechargement à chaud ; les appels `/api` sont relayés vers le port 8765).

## Référence de la CLI

Ce que fait l'agent, commande par commande. Utile pour comprendre ou débloquer un projet ;
en temps normal, c'est l'agent qui les lance.

### Périmètre, recherche bibliographique et tri

```bash
L=.venv/bin/research-lab
$L project init decentralized-ai-governance --topic "Decentralized AI governance"
$L project transition decentralized-ai-governance SCOPING
# rédiger research/projects/decentralized-ai-governance/scope.md
$L project transition decentralized-ai-governance LITERATURE_SEARCH
# retour en arrière (dans ton terminal, avec confirmation) : efface ce qu'ont produit les états suivants ;
# en avant, jamais de --force : les préconditions s'appliquent toujours
$L project transition decentralized-ai-governance LITERATURE_SEARCH --force
# qualité : indicateurs Q1-Q5 ; notation humaine (dans ton terminal) ; synthèse tous projets
$L eval report decentralized-ai-governance
$L eval rate decentralized-ai-governance
$L eval summary
# coûts en équivalent API : par projet, ou toute la base
$L costs report decentralized-ai-governance
# reprise après interruption : état, étape, instructions humaines, blocages, exports périmés
$L project resume decentralized-ai-governance [--repair]

$L watch search decentralized-ai-governance -q '"AI governance" decentralized' --from 2022-01-01 --to 2026-10-26
$L corpus list decentralized-ai-governance
$L corpus show decentralized-ai-governance PAPER-001
$L corpus add-pdf decentralized-ai-governance ~/Downloads/article.pdf [--doi 10.xxxx/… | --arxiv 2401.01234]
$L corpus check decentralized-ai-governance
$L search-log decentralized-ai-governance

# tri, une fois corpus check OK : sur les titres et les résumés, raison « §N — … » (section de scope.md)
$L corpus titles decentralized-ai-governance       # 1re passe : titres des candidates, une ligne chacune
$L corpus decide-batch decentralized-ai-governance --exclude "PAPER-004 §2 — titre : …" --exclude "PAPER-009 §3 — titre : …"
$L corpus abstracts decentralized-ai-governance    # 2e passe : 15 candidates suivantes avec leur résumé
$L corpus decide-batch decentralized-ai-governance --include "PAPER-001 §2 — …" --exclude "PAPER-002 §2 — …"
$L corpus decide decentralized-ai-governance PAPER-001 --include --reason "…"   # décision isolée
```

**Ajout manuel d'un PDF** (`corpus add-pdf`, ou « Ajouter un PDF téléchargé » dans l'interface) : pour
un papier que la recherche n'a pas trouvé ou dont le texte n'est pas en accès libre. Le code lit le DOI
ou l'identifiant arXiv dans les deux premières pages (sinon `--doi` / `--arxiv`), prend les métadonnées
chez OpenAlex ou arXiv et vérifie que leur titre figure dans le PDF. Il détecte les doublons sur toute
la base, journalise l'ajout comme une recherche (`SEARCH-xxx`, « ajout manuel : <fichier> ») et
enregistre le texte intégral. Le papier arrive à trier, comme les autres. Un PDF sans identifiant
vérifiable est refusé. Après `LITERATURE_SEARCH`, la commande ne fait plus que rattacher un PDF à une
publication déjà dans le projet.

Les commandes acceptent `--json` pour une sortie exploitable par les Skills.

### État de l'art

```bash
# exige corpus check OK, aucune candidate restant à trier et au moins une publication incluse
$L project transition decentralized-ai-governance LITERATURE_REVIEW
# une publication incluse peut encore être exclue après lecture : corpus decide … --exclude --reason "§N — …"

$L fulltext fetch decentralized-ai-governance      # PDF en accès libre des publications incluses
$L fulltext status decentralized-ai-governance
$L fulltext show decentralized-ai-governance PAPER-001            # plan : pages, taille, lues ou non
$L fulltext show decentralized-ai-governance PAPER-001 --pages 3-6  # texte (15 000 caractères au plus par appel)

$L evidence add decentralized-ai-governance --paper PAPER-001 --page 3 --type empirical_result \
   --claim "…" --quote "extrait exact du texte"   # refusé si l'extrait n'est pas à cette page
$L evidence list decentralized-ai-governance
$L evidence withdraw decentralized-ai-governance EV-004 --reason "…"

# rédiger research/projects/decentralized-ai-governance/literature-review.md, citations [PAPER-xxx, EV-xxx]
$L review check decentralized-ai-governance
$L project transition decentralized-ai-governance GAP_ANALYSIS
```

Une preuve n'est acceptée que si son extrait figure réellement dans la publication : à la page
indiquée du texte intégral, ou dans le résumé quand aucune version libre n'existe. La comparaison
ignore la casse, les accents, la ponctuation et les espaces, pour tolérer les artefacts
d'extraction des PDF. Elle ne juge pas si l'extrait soutient l'affirmation : c'est le rôle du
reviewer et de la Gate 1.

### Gaps et alignement sur les valeurs

```bash
# brouillon JSON écrit par l'agent (champs : voir .claude/skills/gap-analysis/SKILL.md)
$L gap add decentralized-ai-governance --file research/projects/decentralized-ai-governance/drafts/gap.json
$L watch search decentralized-ai-governance --for-gap GAP-001 -q "…"   # recherche contradictoire (Q3)
$L corpus decide decentralized-ai-governance PAPER-040 --include --reason "…"   # nouvelles publications
$L gap revise decentralized-ai-governance GAP-001 --file … --reason "…"   # nouvelle version
$L gap list decentralized-ai-governance
$L gap show decentralized-ai-governance GAP-001 --history

$L alignment set decentralized-ai-governance GAP-001 --file …/drafts/alignment-GAP-001.json
$L alignment show decentralized-ai-governance   # classement par priorité
$L gap check decentralized-ai-governance        # OK, NEEDS_MORE_RESEARCH ou BLOCKED
```

Un gap est un manque de connaissance établi par la littérature (spec §4.2) et cite des
preuves `EV-xxx`. Le code refuse ce que les preuves ne permettent pas d'affirmer :
- une force de preuves surévaluée ;
- le statut `supported` sans preuves d'au moins deux publications ni recherche contradictoire ;
- une nouveauté `not_found_in_searches` sans recherche contradictoire.

Les valeurs de `research-values.yaml` ne créent pas de gaps. Elles servent à les noter : chaque
valeur reçoit un score justifié, avec les compromis entre valeurs. La priorité combine cet
alignement avec la force des preuves (`config/scoring.yaml`). Réviser un gap ou modifier les
valeurs rend son évaluation périmée.

### Gates : validations humaines

```bash
$L gate submit decentralized-ai-governance    # l'agent soumet (refusé si `gap check` est BLOCKED)
$L gate status decentralized-ai-governance    # dossier : gaps classés, contrôles, intégrité
$L gate verify decentralized-ai-governance    # livrables inchangés depuis la soumission ?

# Décision : toi seul, dans ton propre terminal (refusée depuis Claude Code ou sans terminal)
$L gate approve decentralized-ai-governance --gap GAP-001 --gap GAP-003 --comment "…"   # Gate 1 → PROBLEM_FORMULATION
$L gate revise decentralized-ai-governance --comment "Chercher aussi …"                  # Gate 1 → LITERATURE_SEARCH
$L gate approve decentralized-ai-governance --comment "…"                                # Gate 2 → COMPLETED
$L gate revise decentralized-ai-governance --comment "Comparer aussi …"                  # Gate 2 → SOLUTION_DESIGN
```

Les mêmes commandes servent aux deux gates : `gate submit` soumet à la Gate 1 depuis
`GAP_ANALYSIS` et à la Gate 2 depuis `PROPOSAL_DRAFT` ; `approve` et `revise` s'appliquent à la
gate en attente ; `status` et `verify` portent sur la dernière soumission. `--gap` n'existe qu'à la
Gate 1 (choix des gaps).

**Gate 1.** La soumission fige les empreintes de `scope.md`, `literature-review.md`,
`evidence-matrix.json`, `gaps.json` et `alignment.json`, ainsi que la version de chaque gap. Une approbation est refusée
si l'un de ces fichiers a changé depuis. La décision demande de retaper l'identifiant du projet,
puis elle est enregistrée de façon immuable avec ton identifiant système et la date, et exportée
dans `gate-1.json`. Une révision conserve le corpus, les preuves et les gaps ; ton commentaire
indique à l'agent quoi chercher, puis le projet est soumis à nouveau (tour 2, 3…).

**Gate 2.** La soumission exige `proposal check` OK et fige `research-proposal.md`,
`references.bib`, `research-questions.json`, `solutions.json` et `scientific-review.json`, ainsi que
les versions des questions et solutions. `approve` termine le projet (`COMPLETED`) ; `revise`
renvoie à `SOLUTION_DESIGN`, ouvre une nouvelle série de tours de revue, et le Proposal est
resoumis (tour 2…). Export : `gate-2.json`.

Limite : le contrôle (variable `CLAUDECODE` absente, terminal interactif, règles `deny` de
`.claude/settings.json`) empêche l'agent d'approuver en suivant son workflow ; ce n'est pas une
authentification forte. Un programme ayant accès au shell pourrait le contourner délibérément.

### Questions de recherche et hypothèses

```bash
# brouillon JSON écrit par l'agent (champs : voir .claude/skills/problem-formulation/SKILL.md)
$L question add decentralized-ai-governance --file research/projects/decentralized-ai-governance/drafts/question.json
$L question revise decentralized-ai-governance RQ-001 --file … --reason "…"   # nouvelle version
$L question list decentralized-ai-governance
$L question show decentralized-ai-governance RQ-001 --history
$L question check decentralized-ai-governance        # OK ou BLOCKED
$L project transition decentralized-ai-governance SOLUTION_DESIGN
```

Une question `RQ-xxx` répond uniquement à des gaps retenus à la Gate 1, et chaque gap retenu doit
avoir au moins une question active. Chaque hypothèse déclare une prédiction, un critère de
réfutation distinct de la prédiction, une méthode de test, des métriques et les preuves `EV-xxx`
qui la motivent. Le code vérifie que ces éléments sont présents et cohérents, pas qu'ils sont
scientifiquement bons : c'est le rôle du reviewer et de la Gate 2. Livrable :
`research-questions.json`.

### Solutions

```bash
# brouillons JSON écrits par l'agent (champs : voir .claude/skills/solution-architect/SKILL.md)
$L solution add decentralized-ai-governance --file …/drafts/solution-registre.json
$L solution revise decentralized-ai-governance SOL-001 --file … --reason "…"
$L solution compare decentralized-ai-governance --file …/drafts/comparison-RQ-001.json
$L solution list decentralized-ai-governance
$L solution show decentralized-ai-governance SOL-001 --history
$L solution check decentralized-ai-governance        # OK ou BLOCKED
$L project transition decentralized-ai-governance SCIENTIFIC_REVIEW
```

Une solution `SOL-xxx` répond à une question et décrit son architecture, les hypothèses qu'elle
permet de tester, son protocole d'évaluation, ses compromis, ses risques et les preuves sur
lesquelles elle s'appuie. Chaque question doit avoir au moins deux alternatives actives
(`solution_design.min_solution_alternatives`), comparées sur au moins deux critères. Réviser,
ajouter ou retirer une solution rend la comparaison périmée. Livrable : `solutions.json`.

### Revue critique indépendante

```bash
# l'agent scientific-reviewer (lecture seule) enregistre sa revue sur l'entrée standard
$L critique submit decentralized-ai-governance --file - <<'JSON'
{"verdict": "MAJOR_REVISION", "summary": "…", "objections": [ … ], "verifications": [ … ]}
JSON
$L critique show decentralized-ai-governance       # revues, objections, réponses
$L critique check decentralized-ai-governance      # verdict du tour, objections sans réponse, étape suivante
$L critique respond decentralized-ai-governance OBJ-001 --action revised --response "…"   # le doctorant
$L project transition decentralized-ai-governance PROPOSAL_DRAFT    # verdict ACCEPTABLE
$L project transition decentralized-ai-governance SOLUTION_DESIGN   # MAJOR_REVISION ou INSUFFICIENT_EVIDENCE
```

Le reviewer est un agent distinct (`.claude/agents/scientific-reviewer.md`), lancé avec le seul
identifiant du projet, sans outil d'écriture. Il revoit le raisonnement (gaps retenus, questions,
hypothèses, solutions), relit lui-même au moins `min_verified_evidence` preuves de ce raisonnement
et formule des objections `OBJ-xxx` (critique, majeure, mineure). Le code vérifie que les cibles
existent, revérifie les extraits des preuves relues dans le texte, refuse un verdict `ACCEPTABLE`
avec une objection critique, et fige les empreintes et versions de ce qui a été revu. Une revue
par tour, immuable.

Le doctorant répond à chaque objection critique ou majeure : `revised` (accepté seulement si une
question ou solution visée a une nouvelle version), `rebutted` ou `accepted_limitation`. Les
questions restent révisables en `SOLUTION_DESIGN` pour répondre aux objections sur les hypothèses.
Au-delà de `max_review_rounds` tours, il faut en référer à l'humain. Livrable : `scientific-review.json`.

Limite : rien n'authentifie l'auteur d'une revue ; l'indépendance repose sur la séparation des
agents et leurs consignes.

### Research Proposal

```bash
cp templates/research-proposal.md research/projects/decentralized-ai-governance/research-proposal.md
# rédiger en gardant les titres de section ; citer [PAPER-xxx, EV-xxx], GAP-, RQ-, RQ-xxx/Hn, SOL-, OBJ-, SEARCH-
$L proposal references decentralized-ai-governance   # génère references.bib depuis la base
$L proposal check decentralized-ai-governance        # OK ou BLOCKED
```

`proposal check` vérifie les sections du modèle, les citations (publications incluses, preuves
actives), que chaque gap retenu, question, hypothèse (`RQ-xxx/Hn`), solution active et objection
critique ou majeure de la dernière revue est traité, que les recherches `SEARCH-xxx` sont citées
(Q5) et que `references.bib` correspond aux publications citées. `references.bib` est généré à
partir des métadonnées enregistrées (clé BibTeX = `PAPER-xxx`) et ne s'écrit jamais à la main.
Le contrôle ne juge pas la qualité de la rédaction : c'est le rôle de la Gate 2.

## Stockage

Toutes les données sont dans **`knowledge/research.db`** (SQLite), partagée entre les projets :
une publication trouvée par deux projets n'a qu'un identifiant `PAPER-xxx`. Les fichiers
`project.yaml`, `papers.json` et `search-log.json` de chaque projet sont **régénérés depuis la
base** après chaque écriture : ils servent à la lecture, les modifier n'a aucun effet.

```bash
$L db info                  # projets, nombre de publications et de recherches
$L db import-files          # importe les projets créés au sprint 1 (fichiers JSON)
```

La base n'est pas versionnée dans Git (fichier binaire) : **sauvegarde-la** avec le reste
de tes données de recherche.

| Code de sortie | Signification |
|---|---|
| 0 | Succès |
| 1 | Erreur d'utilisation ou état du projet incompatible |
| 2 | `watch search` : une source a échoué, corpus inchangé ; `corpus check`, `review check`, `gap check` : `BLOCKED` ; `gate verify` : livrables modifiés |

## Tests

```bash
.venv/bin/pytest             # hors réseau (APIs simulées à partir de réponses réelles enregistrées)
.venv/bin/pytest -m network  # appels réels à arXiv et OpenAlex
```

## Limites

- Sources : arXiv et OpenAlex seulement (ni Semantic Scholar ni Crossref) ; l'existence des DOI
  n'est pas vérifiée auprès de Crossref.
- Seules les publications en accès libre sont lues en entier ; les autres ne sont citables que
  sur leur résumé.
- Le code vérifie qu'un extrait cité figure dans la publication, pas qu'il soutient l'affirmation :
  c'est le rôle de la revue critique et des gates.
- Le contrôle des gates (variable `CLAUDECODE`, terminal interactif, règles `deny`) empêche l'agent
  d'approuver en suivant son workflow ; ce n'est pas une authentification forte.
- Pas de décision `reject` aux gates : `revise` couvre le besoin.
