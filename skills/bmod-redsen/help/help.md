# RedSen knowledge

This document covers the skills of the `redsen` module: what each one gives the user, when to recommend it, and what to offer next.

## The skills

- `redsen-devops-synchro`: creates an `.eml`, with the subject set in `modules.redsen.devops_subject`, containing the active initiative's epic and user story statuses as JSON in its body and asks Windows to open it with Outlook. The user verifies and sends the message manually. After the user confirms verification, the skill deletes that execution's `.eml`; it is preserved if verification or launch fails. Recommend it when the user wants to synchronise epics and stories with RedSen.
- `redsen-evaluate-backlog`: re-estimates every story of a backlog with the XS, S, XL, XXL effort grid (person-days per size in `references/bareme.toml`), classifying blind to the current estimates (so they do not anchor the result) but with the BMad knowledge of each story: its file, plans, epic, the initiative documents and what was already built, and reports sizes, the rule behind each, consolidations by size and epic, and gaps with current estimates. It never changes the backlog; the report stays in the conversation. Recommend it when the user wants to check or redo estimates, on this project or another one. Afterwards offer `bmad-agent-po` to act on the gaps the user accepts.
