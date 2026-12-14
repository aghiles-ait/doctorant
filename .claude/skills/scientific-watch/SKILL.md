---
name: scientific-watch
description: Veille bibliographique traçable et tri. Interroge arXiv et OpenAlex pour un projet de recherche (et ajoute les PDF fournis par le chercheur), constitue un corpus dédupliqué avec provenance et journal des requêtes, puis trie chaque publication (incluse ou exclue) sur son titre et son résumé selon scope.md. À utiliser quand un projet est à l'état LITERATURE_SEARCH.
allowed-tools: Read, Bash(.venv/bin/research-lab *)
---

# scientific-watch — contrat v1.0

Toutes les opérations passent par la CLI `.venv/bin/research-lab`. Ne modifie jamais
`papers.json`, `search-log.json` ou `project.yaml` à la main : la CLI garantit
les identifiants stables, la déduplication et la provenance.

## Input

- `project_id` : projet existant dans `research/projects/<project_id>/`, à l'état `LITERATURE_SEARCH`.
- `research/projects/<project_id>/scope.md` : question, mots-clés, synonymes, période, critères d'inclusion.
- `config/academic-sources.yaml`, `config/research-policy.yaml`.

## Process

1. **Vérifier l'état** : `.venv/bin/research-lab project status <id> --json`. Si l'état n'est pas
   `LITERATURE_SEARCH`, s'arrêter et le signaler.
2. **Lire `scope.md`** et en dériver un plan de requêtes : 3 à 6 requêtes couvrant le sujet principal,
   ses synonymes et les termes des approches concurrentes. Une requête = **2 ou 3 mots-clés**, au plus une
   `"expression exacte"` entre guillemets : arXiv exige tous les termes, et une requête trop précise ne ramène
   rien (10 des 16 recherches contradictoires du premier projet). Toutes les requêtes utilisent la même période.
   Les filtres de `config/academic-sources.yaml` s'appliquent d'eux-mêmes : catégories informatiques sur arXiv ;
   sur OpenAlex, informatique seulement, résumé exigé, articles, prépublications, communications, synthèses
   et chapitres. Ne pas chercher à les contourner.
3. **Exécuter chaque requête** :
   ```
   .venv/bin/research-lab watch search <id> --query '<mots-clés>' --from AAAA-MM-JJ --to AAAA-MM-JJ --json
   ```
   Options : `--sources arxiv,openalex`, `--max-results N` (par source).
4. **Contrôler le corpus** : `.venv/bin/research-lab corpus check <id> --json`. Une recherche est
   plafonnée quand une source annonce plus de résultats (`total_available`) que ceux examinés :
   - jusqu'à 300 résultats annoncés, `corpus check` renvoie `NEEDS_MORE_RESEARCH` : relancer **la même**
     requête (même texte, même période) avec le `--max-results` indiqué ;
   - au-delà, la requête est trop large : l'affiner (avertissement), et signaler le plafond dans les limites.
5. **PDF fournis par le chercheur** (seulement s'il en donne) : un appel par fichier,
   ```
   .venv/bin/research-lab corpus add-pdf <id> <chemin.pdf> --json
   ```
   Le code lit le DOI ou l'identifiant arXiv dans les deux premières pages, prend les métadonnées chez
   OpenAlex ou arXiv, vérifie que leur titre figure dans le PDF, détecte les doublons sur toute la base,
   journalise l'ajout (`SEARCH-xxx`, requête « ajout manuel : … ») et enregistre le texte intégral. La
   publication arrive `candidate` : elle est triée avec les autres (étape 7), sur les critères de
   `scope.md`, jamais incluse d'office. `outcome` : `new` (nouvelle), `added` (connue d'un autre
   projet), `in_project` (déjà là : seul le texte est rattaché).
   - Refus « Aucun DOI ni identifiant arXiv » : demander l'identifiant au chercheur, puis relancer avec
     `--doi …` ou `--arxiv …`. **Ne jamais deviner ni chercher toi-même un identifiant** pour forcer l'ajout.
   - Refus « titre absent du PDF » : l'identifiant désigne un autre papier ; le signaler au chercheur.
6. **Inspecter** si nécessaire : `corpus list <id>`, `corpus show <id> PAPER-xxx`, `search-log <id>`.

7. **Trier en deux passes**, une fois `corpus check` à `OK`, au regard des critères de `scope.md` uniquement — pas des valeurs de
   `research-values.yaml` — sur les titres puis les résumés seulement (le texte intégral est lu à l'état de l'art). Ne pas trier candidat par candidat avec `corpus show` : chaque appel renvoie
   toute la conversation, et 100 candidats triés sur résumé ont coûté 7,1 M de tokens à l'agent researcher
   d'iexec-openclaw (2026-11-30).
   - **Titres** : `.venv/bin/research-lab corpus titles <id>` affiche toutes les candidates, une ligne
     chacune (type de publication et revue compris). Exclure **seulement ce qui est clairement hors
     périmètre** au vu du titre ; dans le doute, garder. Pas de tri par mots-clés : sur le researcher, un
     plafond par mots-clés écartait 4 des 10 papiers finalement retenus.
   - **Résumés** : `corpus abstracts <id>` affiche les 15 candidates suivantes avec leur résumé ; décider
     chacune, puis relancer jusqu'à ce qu'il n'en reste aucune.
   - **Une commande par lot**, pas une par publication ; rien n'est enregistré si une décision est refusée :
   ```
   .venv/bin/research-lab corpus decide-batch <id> \
      --exclude "PAPER-012 §3 — titre : régulation financière, sans mécanisme technique" \
      --exclude "PAPER-030 §2 — titre : chimie des matériaux, hors informatique"
   .venv/bin/research-lab corpus decide-batch <id> \
      --include "PAPER-041 §2 — gouvernance d'agents IA par une DAO" \
      --exclude "PAPER-044 §2 — gouvernance d'entreprise, sans mécanisme décentralisé"
   ```
   Publications juridiques, politiques ou de gestion, brevets, livres, rapports : appliquer ce que `scope.md`
   en dit. S'il n'en dit rien, la règle du doute s'applique (garder) et le signaler dans le compte rendu pour
   que le chercheur tranche ; ne pas inventer un critère d'exclusion absent de `scope.md`.
   Une exclusion sur le seul titre commence sa justification par « titre : ». `corpus decide <id> PAPER-xxx
   --include|--exclude --reason "…"` reste possible pour une décision isolée (une publication ajoutée à la main, une révision).
   La raison suit le format `§N — justification` (refusé sinon) : `N` est la section numérotée de `scope.md`
   qui fonde la décision, la justification dit en quoi la publication relève ou non de ce critère. Ne pas répéter
   « inclus » ou « exclu » : la décision le dit déjà. En cas de doute, inclure : l'exclusion se justifie, l'inclusion se vérifie à la lecture.
   Un travail qui contredit l'hypothèse de départ ou les valeurs du projet **est inclus** s'il est dans le périmètre.
   Le passage à `LITERATURE_REVIEW` est refusé tant qu'il reste une candidate, ou si aucune n'est incluse.

## Output

Fichiers produits par la CLI dans `research/projects/<id>/` :
- `papers.json` : publications (`PAPER-xxx`), identifiants externes, métadonnées, provenance.
- `search-log.json` : chaque exécution (`SEARCH-xxx`), requête envoyée à chaque API, dates, résultats, erreurs, empreinte de configuration.

Compte rendu à l'agent appelant :
- statut final : `OK`, `NEEDS_MORE_RESEARCH` ou `BLOCKED` ;
- tri : nombre d'incluses et d'exclues (dont sur le seul titre), cas laissés au chercheur faute de critère dans `scope.md` ;
- tableau des recherches : `SEARCH-xxx`, requête, sources, période, nombre de nouveaux résultats
  (ajouts manuels compris) ;
- taille du corpus et répartition par source ;
- limites : sources non interrogées (Semantic Scholar, Crossref), période, nombre maximal de résultats, langue.

## Quality gates

- `corpus check` ne renvoie pas `BLOCKED`.
- En fin d'étape, aucune candidate : chaque publication est incluse ou exclue avec une raison `§N — …`.
- Toute publication mentionnée dans le compte rendu est citée par son `PAPER-xxx` et existe dans `papers.json`.
- Aucune publication issue de la mémoire du modèle ou d'une recherche web n'est présentée comme faisant partie du corpus.
- Le nombre de résultats disponibles (`total_available`) est rapporté : un corpus plafonné par `--max-results` n'est pas exhaustif.

## Failure behavior

| Situation | Code CLI | Comportement |
|---|---|---|
| Une source ne répond pas | `watch search` sort avec le code 2, statut `failed`, corpus inchangé | La CLI a déjà réessayé (15, 60 puis 180 s, ou le délai `Retry-After`) : l'erreur liste chaque tentative. Relancer une fois la même requête, pas davantage (arXiv renvoie des 429 quand on insiste). Si l'échec persiste : statut `BLOCKED`, citer l'erreur du journal. Ne pas utiliser `--allow-partial` sauf instruction humaine explicite. |
| Corpus sous le seuil de la politique | `corpus check` → `NEEDS_MORE_RESEARCH` | Élargir les requêtes ou la période, puis recontrôler. Si le sujet reste peu couvert, le rapporter tel quel : c'est une information, pas un échec à masquer. |
| Incohérence du corpus | `corpus check` sort avec le code 2 → `BLOCKED` | S'arrêter et rapporter les erreurs. Ne pas corriger les fichiers à la main. |
| Projet pas à l'état `LITERATURE_SEARCH` | code 1 | S'arrêter ; le périmètre doit d'abord être défini. |
| Plus de 300 candidates | Normal : la passe sur les titres en écarte une partie en un seul appel ; ne pas exclure par mots-clés ni sur un critère de coût. |
