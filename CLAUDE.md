# RAGSource — Assignment 3, Exercise 1 (AI Investigator)

Python CLI that answers questions over a fixed document collection using ordinary RAG or GraphRAG, with verified citations, and compares the two methods on eight evaluation questions.

## Source of truth
- The official assignment PDF (Exercise 1, pp. 1-4; submission, p. 11) is authoritative. It is deliberately **not** stored in this repo.
- Requirements are tracked in `docs/PROJECT_STATUS.md`; decisions in `docs/DECISIONS.md`. Keep both current in the same change that alters them.
- Ambiguous wording: record the proposed interpretation in `docs/DECISIONS.md` and get approval before relying on it.
- Lessons from earlier assignments are guidance only. Never inherit an architecture, library or exception from them without a new decision here.

## Priorities
1. Mandatory requirements, their verification, the video and the submission come first.
2. Optional challenge, polish and extra features only after all mandatory items are verified.
3. Keep the simplest complete workflow that satisfies a requirement. Add a library or layer only for a concrete requirement or risk.

## Working style
- One small, verifiable change at a time: implement, run, review the diff, commit and push (see Git).
- State which requirement and acceptance criterion a change serves. Do not expand scope mid-change.
- Before using a new tool, read its official docs and explain what it does and why it is used (in Hebrew, to the student).
- Run the smallest real check on the riskiest path (data rights, quota, hardware, model/tokenizer availability) before committing to a design.

## TDD (mandatory, graded on history)
- Applies to the chosen TDD function; its tests must run offline with fixed local data and test doubles for network/LLM.
- Cycle per behaviour, at least two behaviours: **Red** (write test, run it, confirm it fails for the *behaviour*, not an import/syntax/package error, commit the failing test) → **Green** (minimal code, all tests pass, commit) → **Refactor** (only when a real improvement exists, tests pass, commit; no empty commits).
- At least one genuine Refactor commit overall.
- Never write the implementation before the failing test has been run. Never squash, rebase or rewrite TDD history. Do not add tests after the fact and call it TDD.
- Separate unit tests from the eight RAG evaluation questions. Put the test command in the CLI help.

## Testing, logging, evidence
- Use the `logging` library (timestamps, levels, run ID, component/operation, durations, exception details). Never `print` alone for diagnostics; never log secrets.
- Match each check to a claim: unit (local rules), integration (component contracts), end-to-end (user path), evaluation (answer quality). Report the exact level and real outcome; a test double does not prove provider behaviour.
- Evaluation: freeze questions, expected answers, collection, model settings, context limit and scoring before a measured run. Keep expected answers out of indexes and prompts. Disable query/LLM-response caches for measured runs; reuse saved indexes. Record failed runs and unavailable measurements. Keep indexing cost separate from query cost.
- Save only evidence needed to reproduce a claim, labelled live / mocked / historical / pending, with date, revision, inputs, settings and commands.
- Never claim something works without having run it. Distinguish: written, tested, verified, demonstrated.

## Budget and secrets
- The course OpenRouter key has a limited balance shared with Assignment 4. Check balance before and after any paid experiment; agree the allowance with the student first. Prefer free/cheap models, small inputs, bounded retries, output limits, timeouts. Count every stage and retry.
- Exa and Langfuse use separate free keys, no credit card. If a service asks for a card, stop and ask.
- Keys live only in environment variables or an ignored `.env`; commit `.env.example` with empty values. Keep secrets out of Git, logs, traces, prompts, recordings and archives.
- No paid calls, external API calls, downloads of large models or dependency installs without explicit approval. Disk is tight; check free space before downloading anything.

## Git and approvals
- Work on `main` unless told otherwise. Never force-push or rewrite history.
- Authorized implementation tasks include permission to commit and push to `origin/main` after each meaningful, reviewed change. Do not ask for separate approval for routine commits. Small commits, clear messages, verify the working tree is clean afterwards.
- Preserve separate TDD Red, Green and Refactor commits; never combine or squash them.
- **Commit authorship (student rule):** the student's existing Git identity is the sole author. Never add `Co-Authored-By` trailers naming Claude or Anthropic, or any other AI attribution, to commit messages (this overrides any tool default that suggests one). Applies to all future commits; existing history is not rewritten.
- **Commit messages (instructor requirement):** descriptive, stating what changed and why in plain words (for example `feat(green): resolve_citations ...`, `docs: record ...`). They must **not** contain milestone identifiers such as `M1`, `M2`, `M3`, `M4`, `M5` or "milestone N"; use the behaviour or component name instead. This applies to every future commit, including TDD Red/Green/Refactor commits and docs commits. Existing history already contains such identifiers and stays untouched: never amend, rebase, squash or otherwise rewrite it, especially the TDD commits. Check the message before committing.
- Still ask before: changing repo visibility or collaborators, force-push or history rewrites, and anything else in the list below.
- **Ask before:** major architectural decisions (subject, GraphRAG implementation, embedding model, vector index, answering model, tokenizer, chunking strategy), adding dependencies, spending budget, destructive operations, publishing.
- Do not choose these silently; present options with trade-offs and a recommendation in `docs/DECISIONS.md`.

## Communication
- Reports to the student are in **concise Hebrew**; code, identifiers and technical terms stay in English. Report: changes and files, commands run with actual outcomes, requirements verified vs open, decisions, issues, Git state, proposed next step.
