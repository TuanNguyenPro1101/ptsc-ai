# ORCA Eval Infrastructure

Automated evaluation framework for detecting silent degradation. Today only
the deterministic regression suite is enforced; template coverage,
governance, hybrid fusion, and semantic drift are tracked as scaffolded next
steps until their runners are implemented.

## Official Eval Gates (Pilot)

| Gate | Command | When | Threshold |
|------|---------|------|-----------|
| **Structural SQL accuracy** | `python scripts/eval_sql_accuracy.py --strict` | Pre-merge + CI | heavy ≥80%, non-heavy ≥60% |
| **Regression golden set** | `python -m eval.runner --suite regression --fail-on-regression` | CI | ≤5% answer drift |
| **Demo 9Q** | `python scripts/verify_demo_9q_local.py` | Pre-merge (heavy guard) | 9/9 PASS |
| **Schema sync** | `python scripts/check_schema_sync.py --all --strict` | Pre-merge | no drift |

`scripts/eval_sql_accuracy.py` validates structural routing (plan → SQL → tables).
`eval/runner.py` validates answer correctness against golden baselines.
Both are required; they test different things.

## Structure

```
eval/
├── README.md
├── runner.py              # CLI entry: run evals, generate diff reports
├── config.py              # Eval suite configuration
├── regression/            # Golden-answer regression tests (deterministic)
│   ├── __init__.py
│   ├── golden_sets/       # JSON golden sets per template
│   │   ├── heavy_industry.json
│   │   ├── commerce_logistics.json
│   │   ├── real_estate_services.json
│   │   └── mechanical_manufacturing.json
│   └── runner.py          # Compare current output vs golden answers
├── template/              # Template-scoped SQL correctness
│   ├── __init__.py
│   └── schema_coverage.py # Verify SQL uses only template-valid tables
├── governance/            # Governance compliance checks
│   ├── __init__.py
│   └── rbac_eval.py       # RBAC filter coverage verification
├── hybrid/                # SQL+RAG fusion quality
│   ├── __init__.py
│   └── fusion_eval.py     # Hybrid response coherence scoring
├── semantic/              # Semantic drift detection
│   ├── __init__.py
│   └── drift.py           # Embedding-based answer drift over time
└── reports/               # Generated diff reports (gitignored)
    └── .gitkeep
```

## Usage

```bash
# Run all suites. Unimplemented suites are reported as skipped.
python -m eval.runner --all

# Run the implemented regression suite
python -m eval.runner --suite regression

# Generate diff report (compare against last baseline)
python -m eval.runner --diff

# Update golden baseline (after manual review)
python -m eval.runner --update-baseline
```

## CI Integration

The repository-level workflow `.github/workflows/eval-gate.yml` runs:

```bash
python -m eval.runner --suite regression --ci --fail-on-regression
```

Do not switch CI to `--all` until the scaffolded suites stop raising
`NotImplementedError`.
