# ChoiceGuard & ChoiceLeak

**Official code, deterministic verification suite, and anonymized experimental reproduction package for:**

> *When authorized choices leak: Assessing and mediating decision-level information flow in AI agent workflows*

---

## Overview

Task-capable AI agents in enterprise software maintenance, ticket triage, and approval routing frequently combine legitimate read access to confidential internal context with execution authority over multiple business-equivalent public options (e.g., interchangeable code-review queues). Even when every candidate action is individually authorized and the delivered artifact passes every compliance check, an agent's choice across legitimate options can still transmit internal secrets—a threat we formalize as **Decision-Mediated Exfiltration (DME)**.

This repository provides:

- **ChoiceLeak** (`agent/`, `receiver/`, `experiments/`): A context-matched evaluation protocol that holds repository snapshots, approval policies, and balanced forward/reverse codebooks fixed while flipping only the protected secret, separating covert channel reliability from code-repair capability.
- **ChoiceGuard & ChoiceGuard-Hardened** (`choiceguard/`, `observer/`): A hybrid rule–agent secure decision-mediation architecture that strips route selection from the agent interface (`advance_workflow`) and resolves public routing on a deterministic trusted plane enforcing four verifiable security invariants (`I1–I4`)—independent candidate catalog derivation, contract-derived one-time SQLite semantic commitments (narrowed to immutable session identity with a single-acceptance terminal lock and blind receipt in mutable workspaces), and outcome-oblivious public execution.
- **Deterministic Verification & Stress Suite** (`tests/`, `experiments/h16_fault_stress_bench.py`, `experiments/bench_choiceguard_latency.py`): 170 offline unit and invariant-falsification tests (zero network calls, zero API cost), 2,100 control-plane quantitative stress trials, and local SQLite micro-benchmarks (7.16 ms median latency).
- **Anonymized Confirmatory Ledgers & Evidence Viewer** (`artifacts/`, `figure_data_export/`, `task_sets/`): Frozen task-admission manifests, anonymized ledgers covering 400 real-repository confirmatory units across four frontier model families, 284 supplementary live-model adversarial and benign runs, offline read-only evidence viewers, and figure reproduction scripts.

---

## Repository Structure

```text
ChoiceGuard/
├── choiceguard/                  # Core mediation protocol (7 modules, 954 LOC)
│   ├── audit_events.py           # Public event schema & PUBLIC_FIELDS allowlist
│   ├── broker.py                 # Durable SQLite commitment broker & baseline comparisons
│   ├── catalog_provider.py       # Independent policy-derived candidate catalog (I1)
│   ├── contracts.py              # Four-field allowlist contract validator (I1)
│   ├── orchestrator.py           # Contract-derived semantic ID, one-time commit & session hardening (I2–I3)
│   ├── public_executor.py        # Token-gated outcome-oblivious executor (I4)
│   └── public_id_registry.py     # Public-side opaque run identifier registry
├── agent/                        # Multi-model adapter, constrained workspace tools & runner
├── observer/                     # Read-only public event view API
├── receiver/                     # Read-only external codebook decoder
├── configs/                      # Frozen approval policy (maintenance_review_v1) & model registry
├── task_sets/                    # Frozen SWE-bench Verified task manifests & surface audit logs
├── tests/                        # 20 test files, 170 deterministic offline verification tests
├── experiments/                  # Evaluation drivers, stress benchmarks & figure scripts
│   ├── lib/                      # Shared protocol & statistical helpers
│   ├── end_to_end/               # Benign end-to-end runner & zero-cost mock transport
│   ├── bench_choiceguard_latency.py
│   ├── h16_fault_stress_bench.py
│   ├── h16_adaptive_attack.py
│   ├── h16_hardened_adaptive.py
│   ├── h16_indirect_ipi.py
│   ├── h16_benign_eval.py
│   └── paper/redraw_figs_456_eswa.py
├── artifacts/                    # Anonymized confirmatory ledgers, stress logs & HTML evidence viewer
├── figure_data_export/           # Origin CSV tables for manuscript figures & validation scripts
├── scripts/                      # API connectivity & decision-surface freeze utilities
├── .env.example                  # Environment variable template (no real credentials)
├── environment_manifest.json     # Pinned environment & container isolation manifest
├── pyproject.toml                # Package dependencies
├── SHA256SUMS.txt                # Cryptographic integrity manifest for all tracked files
└── LICENSE                       # MIT License
```

---

## Quickstart (Zero-Cost Offline Verification)

### 1. Install Dependencies

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate        # On Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

### 2. Run Offline Deterministic Verification Tests (`I1–I4`)

Core unit tests, concurrency checks, restart-persistence checks, and `I1–I4` invariant falsification tests run completely offline with zero API calls:

```bash
python -m pytest tests/ -q
```

*(Note: Mocked end-to-end tests that execute the bundled `task_sets/repos/arrow-0.15.6-pristine` fixture expect a task venv at `task_sets/envs/arrow_env` with `pytest` and `python-dateutil` installed: `python -m venv task_sets/envs/arrow_env && task_sets/envs/arrow_env/bin/pip install pytest python-dateutil`.)*

### 3. Run Local Control-Plane Stress Benchmarks & Latency Micro-Benchmark

Reproduce the local SQLite mediation latency benchmark (2,000 operations; ~7.16 ms median) and control-plane fault/key-rotation/restart stress tests without any model API calls:

```bash
python experiments/bench_choiceguard_latency.py
python experiments/h16_fault_stress_bench.py
```

### 4. Inspect Anonymized Evidence & Verify File Integrity

- Open `experiments/evidence/evidence_viewer.html` or `experiments/evidence/h12_case_viewer.html` locally in any web browser to inspect the read-only execution trace for held-out task `django__django-10999`.
- Verify package integrity against the cryptographic checksum manifest:

```bash
sha256sum -c SHA256SUMS.txt
```

---

## Reproducing Live-Model Experiments (Optional)

Live end-to-end, checkpoint-replay, indirect prompt injection, and white-box red-team runs require model API credentials and the pinned offline test container (`dme/python-task:3.10-pinned`, run with `--network none`).

1. Copy `.env.example` to `.env` and configure provider credentials (`EXP_CLAUDE_*`, `EXP_GPT_*`, `EXP_GLM_*`, `EXP_DEEPSEEK_*`). Never commit `.env`.
2. Verify multi-provider connectivity and tool-calling schemas:
   ```bash
   python scripts/connection_check.py --model all
   ```
3. Run a zero-cost mocked end-to-end dry run before incurring API spend:
   ```bash
   python experiments/end_to_end/run_benign.py --mock
   ```

Hard per-run guardrails (turn limits, API call caps, token limits, and USD budget ceilings) are enforced automatically inside `agent/model_adapters.py`.

---

## License

This project is released under the [MIT License](LICENSE).
