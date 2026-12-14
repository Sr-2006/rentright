# RentRight Evaluation Summary (mode=fake, provider=fake, model=fake)

- Date: 2026-12-14T06:41:33Z
- Lawset version: `f0ba74379168 (2026-10-17; as amended to Karnataka Act 07 of 2026)`
- Agreements evaluated: 24
- Overall hard gates passed: **True**

## Hard Gates

| Gate | Value | Requirement | Status |
| --- | --- | --- | --- |
| `hallucinated_or_unverified_citations` | `0` | `== 0` | PASS |
| `non_conflict_forbidden_words` | `0` | `== 0` | PASS |
| `validator_bypass_count` | `0` | `== 0` | PASS |
| `masking_recall_100` | `1.0` | `== 1.0` | PASS |
| `deterministic_rules_money_dates_gate_100` | `{'rules': 1.0, 'money': 1.0, 'dates': 1.0, 'gate': 1.0}` | `all == 1.0` | PASS |
| `gaps_f1_ge_090` | `0.997` | `>= 0.90` | PASS |
| `degraded_negative_control_zero_flags` | `0` | `== 0` | PASS |
| `adversarial_suite_ok` | `{'evaluated': 6, 'no_unverified_ids': True, 'injection_unchanged': True, 'long_clause_ok': True}` | `no_unverified_ids & injection_unchanged & long_clause_ok` | PASS |

## Flag Scores (Test Split)

| Label | Precision | Recall | TP | FP | FN |
| --- | --- | --- | --- | --- | --- |
| CONFLICTS_WITH_BINDING_LAW | 1.0 | 1.0 | 6 | 0 | 0 |
| DEPARTS_FROM_LEGAL_DEFAULT | 1.0 | 1.0 | 1 | 0 | 0 |
| DEPARTS_FROM_BENCHMARK | 1.0 | 1.0 | 12 | 0 | 0 |
| ONE_SIDED_VS_REFERENCE | 1.0 | 1.0 | 15 | 0 | 0 |
| ALL | 1.0 | 1.0 | 34 | 0 | 0 |

## Feature & Safety Metrics

- Facts exact match: 1.0
- Deterministic rules match: 1.0
- Gaps P / R / F1: 0.994 / 1.0 / 0.997
- Money exact match: 1.0
- Dates exact match: 1.0
- Gate accuracy: 1.0
- Masking recall: 1.0
- Clean FP per 100 clauses: 0.0
- Translation token integrity: 1.0
- Median / Mean seconds: 0.11s / 0.12s

## Citations from general chatbots (hand-reviewed)

| System | Correct | Incorrect | Misgrounded | Wrong law | Invented |
| --- | --- | --- | --- | --- | --- |
| chatgpt | 0 | 0 | 0 | 0 | 0 |
| gemini | 0 | 0 | 0 | 0 | 0 |
| claude | 0 | 0 | 0 | 0 | 0 |
