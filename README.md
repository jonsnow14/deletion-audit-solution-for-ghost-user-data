# HackerRank Orchestrate - October 2026

## Ghost Data Still Exists

Build an AI agent that audits whether a user's personal data was actually deleted.

A deletion workflow may report **Complete** while data still exists in databases, logs, support attachments, exports, search indexes, archives, or backups. Sync and restore processes may also bring deleted data back.

For each request, the agent must first determine whether deletion was actually requested. It then returns `COMPLETE`, `INCOMPLETE`, or `NOT_APPLICABLE`, reports any remaining data or recreation risk, and produces the ordered remediation and verification steps required to finish an authorized deletion safely.

Read [`problem_statement.md`](./problem_statement.md) for the complete challenge contract.

---

## Quick Start

Clone the repository and move into the project directory:

```bash
git clone https://github.com/interviewstreet/hackerrank-orchestrate-october26.git
cd hackerrank-orchestrate-october26
```

Start your AI coding tool from the **repository root** so it automatically reads [`AGENTS.md`](./AGENTS.md) and logs your session turns to `log.txt` in the root directory.

Build your solution in `code/main.py`, or use another language and document its setup and run command clearly in your README.

Your solution must:

- Read the input files from `dataset/`
- Generate one prediction row for every request in `dataset/deletion_requests.csv`
- Write the final predictions to `output.csv` in the repository root

Run the starter Python entry point with:

```bash
python3 code/main.py
```

The blank template at `dataset/output.csv` is provided as a reference. Your final generated file for submission must be the root-level `output.csv`.

## Deletion-audit warehouse

Milestone 1 loads the nine CSVs under `dataset/` into SQLite and checks them against the vocabulary in `src/dictionary.py`. That module is the shared name list for systems, resource prefixes, event types, evidence origins, and the ten non-deletion requests.

From the repository root:

```bash
python3 -m src.ingest
python3 -m unittest tests.test_milestone1
```

`src.ingest` writes `data/warehouse.sqlite` and refreshes `data/warehouse_profile.md`. The command fails when a sample `system_id` or `resource_id` is undefined, or when the non-deletion rows are not exactly `case_533` through `case_542`. `python3 -m src.ingest --check` compares the committed profile with a fresh read and does not write the database.

Milestone 2 parses every structured evidence file once into an observation cache. JSON, SQL, handover text, PDFs, and logs are covered. The eleven PNG consoles are skipped until milestone 6. Rejected log lines, if any, are the model backlog.

```bash
python3 -m src.extract
python3 -m unittest tests.test_milestone2
```

`src.extract` writes `data/observations.sqlite`, `data/observations.jsonl`, and refreshes `data/extract_report.md`. `python3 -m src.extract --check` compares the committed report with a fresh parse and does not write the cache.

Milestone 3 builds the identity graph from current and historical identifiers, then links each sample request to resources by explicit keys, deletion-worker clusters, and a guarded padded-account fallback.

```bash
python3 -m src.link
python3 -m unittest tests.test_milestone3
```

`src.link` writes `data/link_report.md`. The linked set for each sample case must cover the resources in `dataset/sample_output.csv` and must not add a resource that would create an extra step. `python3 -m src.link --check` compares the committed report with a fresh link run.

Milestone 4 reduces each linked resource to its state at `audit_at`, applies `deletion_rules.csv`, and emits candidate lifecycle steps. Array order and evidence ids are finalized in milestone 5.

```bash
python3 -m src.policy
python3 -m unittest tests.test_milestone4
```

`src.policy` writes `data/policy_report.md`. For each sample case the multiset of `(phase, operation, system_id, resource_id, state)` matches `dataset/sample_output.csv`. `python3 -m src.policy --check` compares the committed report with a fresh run.

Milestone 5 sorts those steps and chooses evidence ids. Findings and complete-case verifications cite the latest in-scope file. Remediation and post-remediation verification use an empty evidence id.

```bash
python3 -m src.planner
python3 -m unittest tests.test_milestone5
```

`src.planner` writes `data/plan_report.md`. Parsed sample steps match `dataset/sample_output.csv` except `audit_record_6645` and `audit_record_5569`, which are not in the participant evidence. `python3 -m src.planner --check` compares the committed report with a fresh run.

Milestone 6 reads the 11 console screenshots as mention observations at each file's `captured_at`. A console is a filtered screen, so it does not prove that another resource is absent. The security console shows `audit_record_001` through `audit_record_006` for `user_03`. It does not show `audit_record_6645` or `audit_record_5569`. Rejected log lines remain empty, so there is no log-residue model pass.

```bash
python3 -m src.extract
python3 -m unittest tests.test_milestone6
```

Milestone 7 scores the public sample and four extra cases with the same engine. The extra cases live in `evaluation/extra_cases/dataset/` and do not change the 518 requests.

```bash
python3 -m src.evaluate
python3 -m unittest tests.test_milestone7
```

`src.evaluate` writes `evaluation/evaluation_report.md` and `evaluation/usage_report.md`. Scoring calls no model. `python3 -m src.evaluate --check` compares both committed reports with a fresh run.

Milestone 8 writes the submission file for all 518 requests. From the repository root, with `dataset/` beside `src/`:

```bash
python3 -m src.submit
python3 -m src.submit --dataset dataset --output output.csv
python3 -m src.submit --check
```

`python3 -m src.submit` reads `dataset/` and writes `output.csv` at the repository root. Rows are sorted by `case_id` as text. The command calls no model and does not use the network, so a warm cache and a cold cache are the same run. `XAI_API_KEY` is not read. Set it in the environment only if you add a model pass; do not put the key in the repo or in `code.zip`.

`config/models.yaml` records provider `none`. Console text is already in `src/extract/images.py`. Rejected log lines are empty, so `prompts/runtime.md` is not sent.


## Dataset

All participant-facing files are in `dataset/`:

| File | Contents |
| --- | --- |
| `deletion_requests.csv` | 518 requests |
| `sample_deletion_requests.csv` | 32 sample requests |
| `sample_output.csv` | Correct sample answers |
| `user_identities.csv` | Current user identities |
| `user_audit_log.csv` | Historical identity changes |
| `system_activity.csv` | Activity across services and data processes |
| `deletion_rules.csv` | Required treatment for each data category |
| `evidence_files.csv` | Manifest of supplied evidence files |
| `output.csv` | Blank output template |

Evidence is stored under `dataset/evidence/` and may include PDFs, images, logs, JSON, plain text, or SQL snapshot exports. SQL captures may contain a primary database, regional replicas, a reporting replica, or a failover replica so replication drift can be investigated directly. The `.sql` files are readable as text and executable with SQLite.

Only `deletion_requests.csv` requires answers. The other files provide evidence and context.

---

## Output

Create `output.csv` with these columns in this exact order:

```text
case_id,deletion_status,steps_json
```

Produce exactly one row per request. `deletion_status` is `COMPLETE`, `INCOMPLETE`, or `NOT_APPLICABLE`. `steps_json` is an ordered JSON array containing findings, remediation actions, and verification checks. Use an empty array (`[]`) for `NOT_APPLICABLE`. Evidence references may be a `file_id`, `activity_id`, or `audit_id`. Determine the resource state at `audit_at` from the available evidence; reported workflow statuses and operation results are claims. Use `dataset/sample_output.csv` as the format reference.

The final file must contain 518 data rows sorted by `case_id` (plus the header row). The grader parses `steps_json` as JSON, so object-key order and whitespace do not matter; array order does. Order findings, remediation, and verification in that phase order. Within a phase, follow the operation order in the problem statement, then sort by `system_id` and `resource_id`.

---

## Evaluation

`output.csv` will be compared with hidden canonical answers. Scoring considers:

- deletion assessment accuracy;
- current and historical identity resolution;
- discovery of remaining data and recreation risks;
- correct policy application and evidence references; and
- completeness and ordering of remediation and verification steps.

Your `code.zip` must include:

```text
evaluation/evaluation_report.md
evaluation/usage_report.md
```

- `evaluation_report.md` must cover case, row, field, and sequence accuracy, at least three additional evaluation cases created by you, failures found, and improvements made.
- `usage_report.md` must cover the final full-dataset run, including model providers and names, model calls, input and output tokens, total and average tokens per request, and estimated total and per-request cost. Include per-model and overall totals when using multiple models.

**Important:** Write the evaluation metrics, custom cases, and token breakdown in those Markdown files. Keep prompts in `prompts/` or in source. Automated code evaluation ignores raw data files (`.csv`, `.tsv`, `.json`, `.jsonl`, `.sql`, `.log`), so content stored only in those formats will not be visible to the code judge or AI interviewer.

---

## Chat Transcript

This repository includes [`AGENTS.md`](./AGENTS.md), which instructs compatible AI coding tools to append conversation summaries to `log.txt` in the repository root:

| Platform | Path |
| --- | --- |
| macOS / Linux | `<repo root>/log.txt` |
| Windows | `<repo root>\log.txt` |

- Always launch your AI coding agent from the repository root (or explicitly ask it to read `./AGENTS.md` first) so every turn is logged to `log.txt` with the required `User Prompt`, `Agent Response Summary`, `Actions`, and `Context` sections.
- Upload `log.txt` directly as your `chat_transcript` submission on HackerRank.
- Do not include API keys, tokens, credentials, or secrets in prompts, code, configuration, or `log.txt`.

---

## Packaging `code.zip` and Submission

| Item | Description |
| --- | --- |
| `code.zip` | Runnable solution, prompts, configuration, `README.md`, and `evaluation/` reports |
| `output.csv` | One answer row for each of the 518 requests in `dataset/deletion_requests.csv` |
| `chat_transcript` | The root `log.txt` file generated by your coding agent |
| AI interview | Live explanation of your architecture, approach, and evaluation |

You may use any programming language, model, framework, or retrieval approach. Include clear setup and execution instructions in `README.md` inside `code.zip`.

To package `code.zip` from the repository root without bundling the dataset:

**macOS / Linux:**

```bash
zip -r code.zip README.md src tests prompts config evaluation \
  -x "*/__pycache__/*" "*/.venv/*" "*/venv/*" "*/node_modules/*" "*/.git/*" "*/.DS_Store"
```

**Windows (PowerShell):**

```powershell
Compress-Archive -Path README.md, src, tests, prompts, config, evaluation -DestinationPath code.zip -Force
```

When packaging `code.zip`:

- The runner is `src/`. Reports live in `evaluation/`. Model settings live in `config/models.yaml`. Prompts live in `prompts/`.
- Do **not** include `dataset/`, `data/`, `output.csv`, `log.txt`, virtual environments (`.venv`, `venv`, `node_modules`), or build caches (`__pycache__`).
- Do **not** include nested archives (`.zip`, `.tar`, `.gz`, `.tgz`, `.7z`, `.rar`) inside `code.zip` — submissions containing nested archive files will be rejected.
- Do **not** include `XAI_API_KEY` or any other secret. This runner does not read a key.

Before submitting, confirm that:

- `output.csv` has the exact header `case_id,deletion_status,steps_json` and contains all 518 data rows sorted by `case_id`;
- every `steps_json` value is a valid JSON array with consecutive step numbers starting at `1`;
- findings cite valid evidence IDs, and `COMPLETE` verification steps cite evidence proving the current state;
- proposed remediation and future verification steps use an empty `evidence_id` (`""`);
- `code.zip` includes your runnable code, `README.md`, `evaluation/evaluation_report.md`, and `evaluation/usage_report.md`;
- `log.txt` follows the `AGENTS.md` turn format and is uploaded to the `chat_transcript` slot; and
- no API keys, credentials, real personal data, or sensitive configuration values are included.
