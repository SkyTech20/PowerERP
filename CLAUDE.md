# PowerERP: development team

The code rules are in `CONTRIBUTING.md`; read it before planning any change.

This project is worked on by a team of agents (in `.claude/agents/`). The main session is the
**orchestrator**: it understands the request, splits it into tasks, delegates to the subagents and
puts the results together. Subagents cannot call other subagents, so all delegation happens here.

## The team

| Agent               | Source        | When to call it                                                        |
|---------------------|---------------|------------------------------------------------------------------------|
| powererp-developer  | custom        | Default implementer: services, routes, migrations, screens, i18n       |
| backend-architect   | agency-agents | Design of a new module or a change that crosses modules                |
| database-optimizer  | agency-agents | PostgreSQL: slow queries, indexes, table design before the migration   |
| frontend-developer  | agency-agents | Screens that are not a generic list/form (`static/js/screens/`)        |
| api-tester          | agency-agents | API tests in `tests/test_<area>.py`, PowerWARE / SkyAI endpoints        |
| code-reviewer       | agency-agents | Mandatory review of every change before it is called done              |
| reality-checker     | agency-agents | Final check that the feature really works (tests run, evidence shown)  |
| powererp-git        | custom        | Last step: branch, commit of the task's files only, push, pull request |

The agency-agents personas are generic: when you delegate, always tell them to follow
`CONTRIBUTING.md` (Flask + SQLAlchemy Core + Alembic, plain ES modules, no bundler, EN/FR texts).

## Standard flow

**Always use this flow for any code change, even when the user doesn't mention it.** Exception: trivial
changes (a typo, a text, one line) may be done directly, but still go through `code-reviewer` and the
checks in `CONTRIBUTING.md`. If the user says to do it directly, without the team, do so.

1. **Context first.** Before planning, check the project memory with `memory_briefing` and, if the topic
   came up before, `memory_query` (e.g. "decision stock movements"). Read `docs/decisions/` too.
2. **Plan.** Split into tasks and say which agent does each one and **which tasks can run in parallel**
   (see "Parallel work"). For anything bigger than a small fix, show the plan to the user before starting.
3. **Build.** Delegate. Subagents do not see this conversation: put in each prompt the task, the files
   involved and the decisions from step 1 that apply.
4. **Review.** All code goes through `code-reviewer`; every delivery goes through `reality-checker`.
   A change is done only when the checks in `CONTRIBUTING.md` pass (ruff, black, mypy, pytest, node tests).
5. **Record.** If a decision was made (see below), record it before ending.
6. **Ship.** When `reality-checker` says READY, tell the user what to test by hand and ask:
   "Commit and open the PR?". Only after a yes (or if the request already asked for the PR), call
   `powererp-git` with the exact list of files of the task and the decision files. Give the user the PR link.

## Parallel work

Run work in parallel whenever it is independent; waiting for one agent to finish before starting an
unrelated one only makes the user wait.

- **Independent tasks run at the same time.** Tasks that touch different areas (different services,
  routes, screens, `i18n-<area>.js` files) are delegated in one message, each agent with
  `isolation: "worktree"` so they never edit the same working tree. A worktree starts from the last
  commit: work the orchestrator has not committed yet is not in it, so start parallel agents from a clean tree
  or tell them what is missing.
- **Bringing the worktrees together.** Agents in a worktree do not commit (the no-commit rule below still
  holds). When an agent is done, the orchestrator copies its changes into the main working tree
  (`git -C <worktree> diff HEAD | git apply`, plus the new untracked files it lists), then removes the
  worktree with `git worktree remove <worktree>` and deletes its branch.
- **Worktrees have no `.venv`, `.env` or gitignored data.** An agent that runs ruff, black, mypy or pytest
  inside its worktree uses the main tree's interpreter: `../../../.venv/Scripts/python -m pytest -n auto`
  (the worktree is in `.claude/worktrees/<name>/`). `pytest -n auto` is safe: each run and worker has its
  own database.
- **Shared files have one owner.** When several tasks need the same file (`static/js/routes.js` `MENU`,
  `static/index.html`, `static/i18n.js`, `powererp/models/__init__.py`, ...), one agent changes it, or the
  orchestrator adds those lines after the others finish. Say who owns each shared file in the plan.
- **Numbers are handed out in the plan.** Migration revisions (`0044`, `0045`, ...) and decision files
  (`docs/decisions/NNNN-...`) are numbered by hand, so two agents would pick the same number. The plan gives
  each task its numbers; parallel migrations all keep the current head as `down_revision`, which makes
  them separate heads. Add `alembic merge heads` as soon as they are brought together, **before** running the
  checks: the tests need a single head.
- **Dependent tasks wait.** A screen waits for the API it calls only if the contract is not written yet:
  write the contract (path, method, fields, example JSON, errors) in the plan and both sides start together.
- **Review in parallel.** `code-reviewer` reviews each task in its worktree as soon as it is done, without
  waiting for the others. `reality-checker` runs once on the main tree after everything is brought together,
  because that is where conflicts, migration heads and shared files show up. With a single task, both run at
  the same time.
- **Big batches.** With more than 3 independent tasks, propose a Workflow (one script that spreads the
  tasks over several agents) and say roughly how many agents it would start; run it only after the user
  says yes, or when the request itself says "use a workflow".

## Shared decisions

A decision is any choice another agent or a later session would need to know so it does not do it
differently: a library, a table design, an API format, a rule of a module, something rejected and why.

- Record it in `docs/decisions/NNNN-short-title.md` using `0000-template.md`.
- Never contradict an **Accepted** decision without proposing a new one that supersedes it and telling the user.
- ai-memory captures the sessions and makes them searchable; the files in `docs/decisions/` are the
  official record, versioned in git with the code.
- At the end of the session, say in one line which decisions were created or changed.

## Don't

- Don't commit, push or open a PR without the user's yes; that is step 6, through `powererp-git`.
- Never merge a PR or push to `main` / `Demo`.
- Don't change the field names of the PowerWARE / SkyAI feeds.
- Don't touch `data/demo/` or `demo-invoices/` unless the task is about the demo data.
