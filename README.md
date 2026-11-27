# bmod-redsen

Module BMad `redsen` (version 0.2.0) : les skills RedSen pour les projets outillés avec BMad.

| Skill | Rôle |
|---|---|
| `redsen-devops-synchro` | Exporte les statuts des epics et stories de l'initiative active dans un e-mail RedSen (`.eml` ouvert dans Outlook, envoi manuel). |
| `redsen-evaluate-backlog` | Réestime les stories d'un backlog avec la grille XS–XXL, sans modifier le backlog. |

`bmod-redsen` porte les métadonnées du module ; il ne s'invoque pas.

## Installation

Prérequis : le skill `bmad` (BMAD-METHOD 6.13.0-next).

```sh
npx skills add redsentech/bmod-redsen --skill bmod-redsen redsen-devops-synchro redsen-evaluate-backlog
```

Puis, dans l'agent : `bmad setup redsen`. La configuration demande le sujet de l'e-mail de synchronisation (`modules.redsen.devops_subject`).

## Sujet de l'e-mail de synchronisation

`redsen-devops-synchro` envoie la synchro avec le sujet défini dans `modules.redsen.devops_subject`, au format :

```text
synchro:<projet>/<équipe>
```

- `synchro:` : préfixe fixe, en minuscules, sans espace après les deux-points ;
- `<projet>` : nom exact du projet Azure DevOps cible ;
- `<équipe>` : nom exact de l'équipe Azure DevOps du projet, espaces compris (l'équipe par défaut s'appelle `<projet> team`).

Exemple : `synchro:prj.exemple/prj.exemple team`.
