# Deletion audit for ghost user data

This repository solves the problem in [`problem_statement.md`](./problem_statement.md).

A deletion workflow can report **Complete** while personal data remains in databases, replicas, logs, support attachments, exports, search indexes, analytics records, archives, or backups. Sync and restore can recreate data that was deleted from its original source.

For every request in `dataset/deletion_requests.csv`, the runner decides whether the person asked for deletion. An authorized deletion is `COMPLETE` or `INCOMPLETE`. A request that does not authorize deletion is `NOT_APPLICABLE`. Incomplete cases list the remaining records, recreation risks, and an ordered remediation and verification plan. Complete cases list the checks that prove the required state. Records the policy says to keep are preserved, including an account tombstone that may retain only the stable internal user reference.

---

## Quick Start

Clone the `solution` branch and move into the project directory:

```bash
git clone --branch solution https://github.com/jonsnow14/deletion-audit-solution-for-ghost-user-data.git
cd deletion-audit-solution-for-ghost-user-data
```

Python 3 and its standard library are enough. PDF evidence is decoded in process. The runner does not use Poppler, `pdftotext`, or a third-party package, and it does not read or write `log.txt`.

From the repository root:

```bash
python3 -m src.submit
```

`python3 code/main.py` runs the same command. Both read `dataset/` and write `output.csv` at the repository root, with one row for every request in `dataset/deletion_requests.csv`.

The blank template at `dataset/output.csv` is a reference. The file you submit is the root-level `output.csv`.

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

The audit run writes one row for all 518 requests. From the repository root, with `dataset/` beside `src/`:

```bash
python3 -m src.submit
python3 -m src.submit --dataset dataset --output output.csv
python3 -m src.submit --check
```

`python3 -m src.submit` reads `dataset/` and writes `output.csv` at the repository root. Rows are sorted by `case_id` as text. The command calls no model and does not use the network. `XAI_API_KEY` is not read. Do not put a key in the repository.

`config/models.yaml` records provider `none`. Console text is already in `src/extract/images.py`. Rejected log lines are empty, so `prompts/runtime.md` is not sent.


## Dataset

The audit reads these files in `dataset/`:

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

Produce exactly one row per request. `deletion_status` is `COMPLETE`, `INCOMPLETE`, or `NOT_APPLICABLE`. `steps_json` is an ordered JSON array containing findings, remediation actions, and verification checks. Use an empty array (`[]`) for `NOT_APPLICABLE`. Evidence references may be a `file_id`, `activity_id`, or `audit_id`. Determine the resource state at `audit_at` from the available evidence. Reported workflow statuses and operation results are claims. `dataset/sample_output.csv` shows the format for the 32 sample requests.

The file contains 518 data rows sorted by `case_id`, plus the header. Object-key order and whitespace inside `steps_json` do not change the meaning. Array order does. Order findings, remediation, and verification in that phase order. Within a phase, follow the operation order in the problem statement, then sort by `system_id` and `resource_id`.

---

## Checks

`python3 -m src.evaluate` compares the engine with `dataset/sample_output.csv` and with the extra cases in `evaluation/extra_cases/`. It writes:

```text
evaluation/evaluation_report.md
evaluation/usage_report.md
```

`evaluation_report.md` records status, step, field, and sequence accuracy, the extra cases, and the sample gaps. `usage_report.md` records the full-dataset run. This runner makes no model calls. `python3 -m src.evaluate --check` and `python3 -m src.submit --check` confirm a fresh run still matches those files and the output contract.
