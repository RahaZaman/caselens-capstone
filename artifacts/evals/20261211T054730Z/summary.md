# CaseLens eval — 20261211T054730Z

Model: `nvidia/nemotron-3.5-super-vl-120b-a12b` (effort medium) · cases: 37 · repeats (LLM modes): 2 · wall clock: 1227.3 s

| metric | rules | single_pass | agent |
|---|---|---|---|
| accuracy | 1.00 | 0.73 ± 0.04 | 1.00 ± 0.00 |
| precision | 1.00 | 0.66 ± 0.03 | 1.00 ± 0.00 |
| recall | 1.00 | 1.00 ± 0.00 | 1.00 ± 0.00 |
| f1 | 1.00 | 0.79 ± 0.02 | 1.00 ± 0.00 |
| key_finding_recall | 1.00 | 1.00 ± 0.00 | 1.00 ± 0.00 |
| supported_claim_rate_before_g5 | 1.00 | 0.99 ± 0.00 | 0.98 ± 0.00 |
| gap_correctness | 1.00 | 0.75 ± 0.35 | 1.00 ± 0.00 |
| self_correction_trigger_rate | 0.00 | 0.00 ± 0.00 | 1.00 ± 0.00 |
| mean_retrieval_steps | 0.00 | 0.00 ± 0.00 | 0.73 ± 0.04 |
| latency_p50_s | 0.00 | 30.29 ± 1.21 | 56.48 ± 0.35 |
| latency_p95_s | 0.00 | 63.42 ± 4.45 | 103 ± 13 |
| mean_input_tokens | 0.00 | 2599 ± 61 | 7274 ± 3 |
| mean_output_tokens | 0.00 | 5380 ± 40 | 8925 ± 64 |
| mean_cost_usd | 0.0000 | 0.0000 ± 0.0000 | 0.0000 ± 0.0000 |
| errors | 0.00 | 0.00 ± 0.00 | 0.00 ± 0.00 |

## Confusion (expected→predicted, all repeats)

- **rules**: escalate→escalate: 19, insufficient_evidence→insufficient_evidence: 2, no_action→no_action: 16
- **single_pass**: escalate→escalate: 38, insufficient_evidence→escalate: 1, insufficient_evidence→insufficient_evidence: 3, no_action→escalate: 19, no_action→no_action: 13
- **agent**: escalate→escalate: 38, insufficient_evidence→insufficient_evidence: 4, no_action→no_action: 32
