---
name: redsen-evaluate-backlog
description: 'Re-estimates backlog stories with the XS-XXL effort grid. Use when the user says ''redsen-evaluate-backlog'' or ''réévalue les estimations du backlog''.'
---

# redsen-evaluate-backlog

Réévalue la charge de chaque story d'un backlog avec la grille de
`{skill-root}/references/grille.md` et
remets un rapport au PO ou au planificateur, en t'appuyant sur toute la
connaissance BMad disponible : la méthode, les tickets, les plans, les documents
de l'initiative et ce qui a déjà été construit. Il doit pouvoir confronter chaque
taille à la règle qui l'a produite, sans refaire l'analyse. Le backlog reste
intact : aucun ticket, aucune estimation, aucun découpage, ordre, dépendance ou
statut n'est modifié. Le résultat ne vit que dans la conversation.

## Classer à l'aveugle, avec la connaissance BMad

Une estimation déjà visible tire le classement vers elle. Le classement reste
donc aveugle aux estimations actuelles, mais il n'est pas ignorant : le
sous-agent lit tout ce que BMad sait de chaque story, privé de ses estimations.

1. Extrais dans un dossier temporaire hors du dépôt. Pour une initiative BMad
   (`<initiative>/tickets/tickets.toml` et les `tickets/tickets.toml` des
   epics), l'initiative active étant `core.active_initiative` sous
   `core.output_folder` :
   `uv run {skill-root}/scripts/evaluate_backlog.py extract --initiative <dossier de l'initiative> --out <dossier temporaire>`.
   Sans `uv`, lance le script avec un Python 3.11 ou plus récent.
   Le script écrit `blind.json` et `current.json`, et copie sous `context/`
   le fichier de l'epic, la fiche de la story et ses plans, sans la ligne
   `estimate` de leur frontmatter ; la clé `context` de chaque entrée de
   `blind.json` en donne les chemins. Un epic listé dans
   `epics_without_entries` n'est pas encore découpé : il n'est pas évalué, et le
   rapport le nomme.
   Pour un autre format de backlog, écris toi-même `blind.json` (une liste
   d'objets `key`, `epic`, `epic_title`, `id`, `type`, `title`,
   `description`, `hitl`, `gate`, `after`, `risk`, et `context` si tu as des
   fiches à joindre) et `current.json` (`{key: heures ou null}`).
2. Rassemble la connaissance BMad, sans jamais y lire une estimation :
   - ce que BMad fait d'une story : lance
     `uv run {project-root}/_bmad/scripts/knowledge.py --content --root <dossier de skills>`
     (voir le skill `bmad`) et retiens ce que couvrent `bmad-build` (plan,
     code, revue, vérification) et `bmad-agent-po` (découpage, `hitl`,
     `after`, raffinement) ; c'est ce que la charge de la grille englobe ;
   - le contexte de l'initiative : `project-context.md`, le PRD, l'architecture,
     la spécification et l'UX de l'initiative, `deferred-work.md`, les plans
     transverses, et les documents que les fiches citent en `context` ou en
     `References` ;
   - les preuves du travail déjà fait : pour une story `built` ou `done`, son
     plan (route, revue, risque), sa revue, son `walkthrough` et les commits
     qui la portent montrent ce que la story a réellement demandé.
3. Donne au sous-agent `blind.json`, `{skill-root}/references/grille.md` (qu'il lit
   en entier) et la liste de ces sources. Pour chaque story il lit sa fiche, ses
   plans, son epic et les passages utiles des documents. Il n'ouvre ni
   `current.json`, ni `tickets.toml`, ni le tableau de bord du tracker. Il écrit
   `classification.json` : une liste de
   `{"key", "rule", "size", "ambiguous_with", "evidence"}` couvrant chaque
   entrée (pas d'heures : elles viennent de `{skill-root}/references/bareme.toml`) ; `evidence` nomme en une phrase la source qui a tranché (fiche,
   plan, document, preuve de construction).
   Sans sous-agent, fais la même lecture et classe toi-même avant d'ouvrir
   `current.json`.
4. La connaissance BMad choisit la règle ; elle ne choisit jamais la taille. La
   taille vient de la grille, qui reste l'unique barème (les JH par taille vivent
   dans `bareme.toml`, seul fichier à modifier pour les changer) : un contexte qui
   contredit la grille (une story construite plus lourde ou plus légère que sa
   taille) ne change pas la taille, il se signale dans le rapport comme un
   manque ou un doute de la grille.
5. `uv run {skill-root}/scripts/evaluate_backlog.py report --classification <...>/classification.json --current <...>/current.json`
   vérifie le barème et l'exhaustivité, consolide et liste les écarts. Une
   erreur signale une entrée oubliée, en double ou hors barème : corrige le
   classement et relance.
6. Rédige le rapport, puis supprime le dossier temporaire.

## Rapport

Dans la conversation, sans fichier écrit :

1. Tableau par story : epic, id, titre, règle appliquée, source qui a
   tranché (`evidence`), taille, heures proposées, estimation actuelle, écart.
2. Consolidation par taille (stories, JH) et par epic (stories, XS, S, XL, XXL,
   JH), avec le total en JH et en heures, face au total actuel.
3. Stories ambiguës, avec la règle concurrente.
4. Stories de règle `4-hors-liste`.
5. Stories XXL.
6. Epics non découpés, donc non évalués.
7. Stories dont le contexte BMad contredit la grille, avec la source.

Un écart est un constat, pas une correction.

## Après le rapport

Termine toujours le rapport par cette proposition, posée à l'utilisateur : faire
reporter par `bmad-agent-po` les estimations proposées dans les `tickets.toml`
(champ `estimate`, en heures, et le frontmatter des fiches quand il en porte
une), puis publier le changement dans le tracker. Offre trois choix : reporter
toutes les tailles proposées, reporter seulement celles que l'utilisateur
retient, ou ne rien reporter.

Ne reporte rien sans réponse. Sur accord, charge `bmad-agent-po` en lui donnant
la liste `clé → heures` retenue : une taille retenue par l'utilisateur est la
donnée que `bmad-agent-po` exige pour enregistrer une `estimate`. Ce skill
n'écrit lui-même rien.
