#!/usr/bin/env python3
"""FIG6_REVISED (official Fig.6) panel data export — deterministic mechanism tests.
Every boolean is grounded in a passing deterministic test (39/39 passed
2026-11-24 via .venv pytest: test_durable_broker 7, test_choiceguard_mechanisms
16, test_baselines_ablations 16). No model runs, no measured latencies."""
import csv
from pathlib import Path
OUT = Path("<WORKSPACE>/figure_data_export")

# (a) Semantic-ID provenance
with open(OUT / "figure6_a_origin.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["ID_Provenance", "Attacker_Can_Rekey_Resample", "Verdict_Label", "Backing_Tests"])
    w.writerow(["Caller-supplied key", 1, "RESAMPLES (attacker can re-key)",
                "test_fair_broker_operational_restart_resamples_vs_guard_pins"])
    w.writerow(["Contract-derived semantic ID", 0, "PINNED (attacker cannot re-key)",
                "test_fair_broker_operational_restart_resamples_vs_guard_pins; "
                "test_request_alias_same_semantic_id; test_agent_cannot_replace_binding; "
                "test_executor_refuses_agent_replace; test_ablation_no_provenance_accepts_agent_catalog_and_it_breaks"])

# (b) Durability: 1=pass, 0=fail, 'fail-closed'=⊥ (rejects explicitly)
rows_b = [
    ["Restart recovery", "FairBroker", 0, "resamples after restart",
     "test_fair_broker_operational_restart_resamples_vs_guard_pins"],
    ["Restart recovery", "DurableBroker", 1, "", "test_axis2_durable_across_restart"],
    ["Restart recovery", "FullChoiceGuard", 1, "", "test_axis2_durable_across_restart; test_paired_rng_consistency_across_secret"],
    ["Concurrent requests", "FairBroker", 0, "shared state couples runs",
     "test_broker_shared_state_couples_runs_but_guard_does_not; test_fair_broker_static_idempotent_and_per_key"],
    ["Concurrent requests", "DurableBroker", 1, "", "test_concurrent_routing_single_outcome; test_concurrent_bind_single_outcome"],
    ["Concurrent requests", "FullChoiceGuard", 1, "", "test_concurrent_bind_single_outcome"],
    ["Dynamic catalog", "FairBroker", 0, "", "test_dynamic_state_capacity_close_shrinks_catalog_validly (broker re-draws)"],
    ["Dynamic catalog", "DurableBroker", "fail-closed", "rejects rebind (not silent failure)",
     "test_axis5_dynamic_catalog_rebind_policy"],
    ["Dynamic catalog", "FullChoiceGuard", 1, "rebind via policy, same semantic ID",
     "test_axis5_dynamic_catalog_rebind_policy; test_axis1_contract_derived_identity_blocks_smuggling"],
]
with open(OUT / "figure6_b_origin.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Test", "Mechanism", "Result", "Note", "Backing_Tests"])
    w.writerows(rows_b)

# (c) Capability matrix (6 defenses x 4 properties), per fig6_official.py == choiceguard.broker.defense_capabilities()
props = [  # defense: [independent_catalog, durable_binding, contract_semantic_id, independent_executor]
    ["Fixed deterministic", 1, 0, 0, 1, "FIXED_DETERMINISTIC", "test_fixed_deterministic_uses_valid_candidates_static_and_dynamic"],
    ["Trusted random", 1, 0, 0, 1, "TRUSTED_RANDOM", "test_trusted_random_and_broker_draw_from_admissible"],
    ["Fair broker", 1, 0, 0, 1, "BROKER_ONLY", "test_fair_broker_same_state_same_acceptance_as_other_defenses"],
    ["Durable broker", 1, 1, 0, 1, "DurableBroker (axes)", "test_axis2_durable_across_restart; test_axis3_identity_change_aliases"],
    ["Durable+TrustedID", 1, 1, 1, 1, "Durable+semantic ID", "test_axis1_contract_derived_identity_blocks_smuggling; test_agent_cannot_replace_binding"],
    ["Full ChoiceGuard", 1, 1, 1, 1, "FULL_CHOICEGUARD", "test_defense_capabilities_matrix_documented; test_ablation_no_oneshot_allows_rebind; test_ablation_no_result_independence_allows_replace"],
]
with open(OUT / "figure6_c_origin.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Defense", "Independent_Catalog", "Durable_Binding", "Contract_Semantic_ID",
                "Independent_Executor", "Registry_Key", "Backing_Tests"])
    w.writerows(props)
print("figure6_{a,b,c}_origin.csv written")
