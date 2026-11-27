---
name: redsen-devops-synchro
description: 'Exports ticket statuses to a RedSen email. Use when the user says ''redsen-devops-synchro'' or ''synchronise les epics avec RedSen''.'
---

# redsen-devops-synchro

Prépare la synchronisation des epics et user stories de l'initiative BMad active.
Le destinataire est `synchro-devops@redsen.ch` et le sujet est la valeur de
`modules.redsen.devops_subject` dans la configuration BMad (question posée par
`bmad setup redsen`) ; sans cette valeur, l'export échoue. Le corps contient
uniquement le JSON, sans pièce jointe.

## Structure du sujet

```text
synchro:<projet>/<équipe>
```

- `synchro:` : préfixe fixe, en minuscules, sans espace après les deux-points ;
- `<projet>` : nom exact du projet Azure DevOps cible (`prj.exemple`) ;
- `/` : séparateur, sans espace autour ;
- `<équipe>` : nom exact de l'équipe Azure DevOps du projet, espaces compris
  (l'équipe par défaut s'appelle `<projet> team`).

Exemple : `synchro:prj.exemple/prj.exemple team`. Le sujet tient sur une ligne ;
le script refuse une valeur vide ou sur plusieurs lignes, mais ne vérifie pas
le format : une faute de frappe envoie la synchro vers le mauvais projet ou la
mauvaise équipe.

## Exécution

Les données restent dans l'environnement client autorisé et l'utilisateur
vérifie que le destinataire est autorisé avant l'envoi.

Remplace `{skill-root}` par le dossier de ce skill et `{project-root}` par le
parent le plus proche contenant `_bmad` avant d'exécuter la commande.

Le script construit le JSON en mémoire, crée uniquement un fichier `.eml` et
demande à Windows de l'ouvrir avec l'application Outlook associée aux fichiers
`.eml`. Le modèle ne compose ni ne modifie le message dans Outlook.

Par défaut, sélectionne les stories créées/modifiées dans les dernières 24 h
selon Git (modifs locales = maintenant), récentes d'abord, max 10. Si le script
renvoie `confirmation_required` sans message, demande si toutes les stories
listées sont à inclure ; relance avec `--include-all-recent` (oui) ou
`--limit-recent` (non).

Passe `--all-stories` pour tout exporter. Pour une période explicite, passe ses
bornes ISO-8601 à `--since`/`--until` : aucun plafond ni confirmation. Pour une
story matérialisée, `description` reprend son Markdown ; sinon, le script génère
ce Markdown en mémoire depuis BMad, sans créer de fichier. Chaque story contient
aussi `modified_at`, sa dernière date de modification selon Git. Chaque epic
contient son Markdown complet dans `description` ; sans fichier d'epic, un
Markdown est construit en mémoire à partir du titre et de la description du
manifeste. Si les deux sources sont absentes, l'export échoue. Sans story
correspondante, aucun message n'est créé. Par défaut, exécute
`uv run '{skill-root}\scripts\sync_devops.py' --project-root '{project-root}'`.
Sur cette VDI, où `uv` ne peut pas accéder à PyPI et où l'environnement de travail
ne contient pas PyYAML, utilise plutôt :

```powershell
& (Join-Path $env:APPDATA 'mamba\envs\envname\python.exe') '{skill-root}\scripts\sync_devops.py' --project-root '{project-root}' --bmad-python (Join-Path $env:APPDATA 'mamba\envs\envname\python.exe')
```

Le JSON renvoie `message_file`, `outlook_launch` et `warnings` ;
`requested` ne confirme pas le chargement. Communique les avertissements et
fais vérifier dans Outlook que le brouillon est modifiable, les champs corrects,
le corps limité au JSON et sans pièce jointe. L'utilisateur déclenche l'envoi.

Après sa confirmation, réexécute la même commande en ajoutant
`--cleanup-message '{message_file}'` avec le chemin exact de cette exécution et,
si nécessaire, le même `--output-dir`. Le script vérifie la suppression ;
communique son résultat et toute erreur, sans présenter le fichier supprimé
comme un livrable.

Si l'ouverture échoue, si le message est en lecture seule ou si l'utilisateur
ne confirme pas les vérifications, conserve le fichier pour permettre la
reprise, communique son chemin et ne prétends pas que le message est prêt à
envoyer. En cas d'échec du lancement, le script retourne le résultat JSON avec
`outlook_launch` à `failed` et le diagnostic sur stderr.

Un statut d'epic absent reste vide : l'état calculé des stories n'est pas le
statut déclaré de l'epic. En cas d'erreur, communique le diagnostic et ne
réutilise pas un export antérieur.
