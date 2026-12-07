---
name: literature-review
description: État de l'art traçable. Trie le corpus selon scope.md, récupère le texte intégral des publications incluses, enregistre des preuves vérifiées (EV-xxx) et rédige literature-review.md dont chaque affirmation cite ses preuves. À utiliser quand un projet a terminé sa recherche bibliographique (corpus check OK) et doit passer à l'état de l'art.
allowed-tools: Read, Write(research/projects/*/literature-review.md), Edit(research/projects/*/literature-review.md), Bash(.venv/bin/research-lab *), Agent
---

# literature-review — contrat v1.0

Toutes les opérations sur le corpus, le texte intégral et les preuves passent par
`.venv/bin/research-lab`. Le seul fichier que tu écris est `literature-review.md`.
Le code vérifie chaque extrait cité : une preuve dont le texte ne figure pas dans la
publication est refusée. Ne contourne jamais ce contrôle en reformulant un extrait.

## Input

- `project_id` : projet à l'état `LITERATURE_SEARCH` (corpus au statut `OK`) ou déjà `LITERATURE_REVIEW`.
- `research/projects/<project_id>/scope.md` : question de recherche, critères d'inclusion et d'exclusion.
- Corpus : `.venv/bin/research-lab corpus list <id> --json`.

## Process

1. **Entrer dans l'état de l'art** (si nécessaire) :
   `.venv/bin/research-lab project transition <id> LITERATURE_REVIEW`
   Refusé si `corpus check` n'est pas `OK` : le signaler, ne pas forcer.

2. **Trier en deux passes**, au regard des critères de `scope.md` uniquement — pas des valeurs de
   `research-values.yaml`. Ne pas trier candidat par candidat avec `corpus show` : chaque appel renvoie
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
   --include|--exclude --reason "…"` reste possible pour une décision isolée (révision, exclusion après lecture).
   La raison suit le format `§N — justification` (refusé sinon) : `N` est la section numérotée de `scope.md`
   qui fonde la décision, la justification dit en quoi la publication relève ou non de ce critère. Ne pas répéter
   « inclus » ou « exclu » : la décision le dit déjà. En cas de doute, inclure : l'exclusion se justifie, l'inclusion se vérifie à la lecture.
   Un travail qui contredit l'hypothèse de départ ou les valeurs du projet **est inclus** s'il est dans le périmètre.

3. **Récupérer le texte intégral** des publications incluses :
   `.venv/bin/research-lab fulltext fetch <id>` puis `fulltext status <id>`.
   `unavailable` / `failed` : la publication reste utilisable, mais seulement par son résumé.

4. **Faire lire chaque publication par un sous-agent `paper-reader`.** Pour chaque publication incluse dont
   le texte est disponible et pas encore lu (`fulltext status <id>`), lance l'agent `paper-reader` avec
   **seulement** l'identifiant du projet et celui de la publication. Il lit le texte principal, enregistre
   les preuves (`evidence add`) et ne te rend qu'un compte rendu court.
   - **Pourquoi** : chaque appel au modèle renvoie toute la conversation. Lire soi-même 60 textes (3 millions
     de caractères sur le projet `decentralized-ai-governance`) rend chaque lecture plus chère que la
     précédente, dépasse la fenêtre de contexte, et la compaction efface justement ce qui a été lu (leçon
     de l'agent researcher d'iexec-openclaw, 2026-11-30).
   - **Au plus 3 en parallèle** : la base attribue les numéros `EV-xxx` à l'enregistrement, deux lecteurs ne
     peuvent pas recevoir le même ; au-delà, les comptes rendus arrivent trop nombreux à la fois pour être vérifiés.
   - Si tu ne peux pas lancer de sous-agent (tu es toi-même un sous-agent), arrête-toi et demande à ton
     appelant de lancer `paper-reader` pour chaque publication listée (au plus 3 en parallèle), puis de te relancer.
   - Ne relis pas toi-même les textes en entier. Pour vérifier un point précis, affiche seulement la page
     concernée (`fulltext show <id> PAPER-xxx --page N`).
   - Ce que le code exige (`review check` et la transition vers `GAP_ANALYSIS`) : chaque page du texte
     principal, jusqu'au début des références, affichée au moins une fois. Sont facultatives les pages
     entièrement occupées par l'état de l'art du papier (related work, prior work, literature review,
     state of the art), les références et les annexes. Un texte **trop long** (plus de 60 pages ou de
     120 000 caractères à lire) n'a pas à être lu en entier : il se cite sur son résumé ou sur les pages
     lues, et `review check` le signale en avertissement, à reprendre dans les Limites.
   - Publications sans texte intégral (`unavailable` / `failed`) : preuves tirées du résumé, sans `--page` :
     ```
     .venv/bin/research-lab evidence add <id> --paper PAPER-xxx --type <type> \
        --claim "<affirmation reformulée>" --quote "<extrait exact du résumé>"
     ```
     L'extrait est une phrase complète d'au moins 20 lettres ; la `claim` ne dit rien de plus que l'extrait.
   - Si un lecteur recommande d'exclure une publication, décide toi-même au regard de `scope.md` : retirer
     ses preuves (`evidence withdraw <id> EV-xxx --reason "…"`) puis `corpus decide … --exclude --reason "§N — …"`.

5. **Rédiger `research/projects/<id>/literature-review.md`** :
   - **Méthode** (Q5) : bases interrogées, requêtes et dates (`search-log <id>`), critères de tri,
     nombre de publications trouvées / incluses / exclues, couverture du texte intégral **telle que la
     calcule `fulltext status <id>`** (ne jamais écrire « lu en texte intégral » pour un texte non lu en entier) ;
   Travaille à partir des preuves enregistrées (`evidence list <id>`, `--paper PAPER-xxx`) et des comptes
   rendus des lecteurs, pas de mémoire.
   - **Synthèse thématique** : approches, résultats, débats ; chaque affirmation substantielle se termine
     par ses références, par exemple `[PAPER-012, EV-031]` ;
   - **Résultats contradictoires et approches concurrentes** : explicitement, avec leurs preuves ;
   - **Limites** : taille du corpus, sources non couvertes, publications lues sur résumé seulement,
     textes trop longs lus en partie.
   Distinguer les faits (preuves `empirical_result` / `theoretical_result`), les positions des auteurs
   (`position`) et tes propres interprétations, signalées comme telles.

6. **Contrôler** : `.venv/bin/research-lab review check <id>` puis corriger jusqu'à `OK`.

7. **Clore l'étape** : `.venv/bin/research-lab project transition <id> GAP_ANALYSIS`.
   La transition vérifie : plus aucun candidat, au moins une publication incluse, texte intégral
   recherché pour toutes les incluses, texte principal disponible affiché en entier, au moins une preuve,
   `review check` sans erreur.

## Output

- Statuts `included` / `excluded` et leurs justifications (historisés dans la base).
- `knowledge/papers/PAPER-xxx.pdf` et `.pages.json` (texte intégral, partagé entre projets).
- Preuves `EV-xxx` et `research/projects/<id>/evidence-matrix.json` (généré).
- `research/projects/<id>/literature-review.md`.

Compte rendu à l'agent appelant : nombre de publications incluses / exclues, couverture du texte intégral,
nombre de preuves par type, résultat de `review check`, principales limites.

## Quality gates

- `review check` renvoie `OK`.
- Toute publication citée est incluse ; toute preuve citée existe et n'est pas retirée.
- Aucune affirmation substantielle sans référence ; aucune référence hors corpus.
- Les avertissements de `review check` (publication incluse jamais citée ou sans preuve) sont soit
  corrigés, soit expliqués dans la section Limites.

## Failure behavior

| Situation | Comportement |
|---|---|
| Plus de 300 candidates | Normal : la passe sur les titres en écarte une partie en un seul appel ; ne pas exclure par mots-clés ni sur un critère de coût. |
| `corpus check` n'est pas `OK` | Ne pas entrer dans l'état de l'art ; renvoyer `NEEDS_MORE_RESEARCH` ou `BLOCKED` à l'agent. |
| Trop peu de publications incluses pour répondre à la question | Le dire dans les Limites ; statut `NEEDS_MORE_RESEARCH`. Ne pas combler par des connaissances hors corpus. |
| Texte intégral indisponible pour la plupart des publications | Travailler sur les résumés, le signaler dans la Méthode et les Limites. |
| Preuve refusée de façon répétée | Ne pas reformuler l'extrait pour « passer » : choisir un autre passage ou renoncer à l'affirmation. |
| `FulltextTampered` (texte modifié) | `BLOCKED` : s'arrêter et le signaler. |
| `review check` : « pages du texte principal jamais affichées » | Relancer `paper-reader` sur la publication (il reprend aux pages non lues). Ne pas exclure une publication pour éviter de la lire : le coût d'une lecture n'est pas un critère d'exclusion. |
| Avertissement « texte trop long » | Normal : le citer sur son résumé ou sur les pages lues, et le dire dans les Limites. |
