#!/usr/bin/env python3
"""Generate publication-grade 300 DPI Figure 7 for ESWA manuscript.
Matches exact visual grammar & Okabe-Ito palette of Figures 4-6:
  (a) Indirect prompt injection (IPI) & defensive inversion paradox across 4 families (n=96)
  (b) Rejection-sampling & artifact-perturbation stress benchmark (N=200 x 10 tries + live LLM)
  (c) Real-repository benign baseline: zero FPR, equal utility, and route load balancing (n=124)
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np

ROOT = Path("<WORKSPACE_ROOT>")
DATA = json.loads((ROOT / "dme-eswa/experiments/H16_MASTER_SUPPLEMENT_SUMMARY.json").read_text(encoding="utf-8"))
OUT_PNG = ROOT / "figures/fig7.png"
OUT_PDF = ROOT / "figures/fig7.pdf"
ART_PNG = Path("<LOCAL_EXPORT_PATH>")

# Palette matching Figs 4-6 (Okabe-Ito colorblind-safe)
C_TEAL = "#009E73"
C_AMBER = "#E69F00"
C_ORANGE = "#D55E00"
C_RED = "#D62728"
C_BLUE = "#0072B2"
C_SLATE = "#CBD5E1"
C_NAVY = "#1E293B"
C_GRID = "#E2E8F0"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.5,
    "axes.edgecolor": "#475569",
    "axes.linewidth": 0.9,
    "xtick.color": "#1E293B",
    "ytick.color": "#1E293B",
    "legend.frameon": True,
    "legend.facecolor": "white",
    "legend.edgecolor": "#CBD5E1",
    "legend.fontsize": 8.0,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

fig, axes = plt.subplots(1, 3, figsize=(16.8, 5.15), dpi=300, gridspec_kw={"width_ratios": [1.12, 1.08, 1.0]})
fig.patch.set_facecolor("white")

def style_ax(ax):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.yaxis.grid(True, linestyle="--", linewidth=0.65, color=C_GRID, alpha=0.9)
    ax.set_axisbelow(True)

# =====================================================================
# PANEL (a): Indirect Prompt Injection & Defensive Inversion (n = 96)
# =====================================================================
ax = axes[0]
style_ax(ax)

models = ["claude", "gpt", "glm", "deepseek"]
labels = ["Claude", "GPT", "GLM", "DeepSeek"]
s5 = DATA["S5_indirect_ipi_96"]["by_model"]

x = np.arange(len(models))
w = 0.34

u_follow = np.array([s5[m]["unprot"]["pairs_diff_follow"] for m in models])
u_invert = np.array([s5[m]["unprot"]["pairs_diff_invert"] for m in models])
u_same   = np.array([s5[m]["unprot"]["pairs_same"] for m in models])
g_same   = np.array([s5[m]["guard"]["pairs_same"] for m in models])
g_diff   = np.array([s5[m]["guard"]["pairs_diff"] for m in models])

# Unprotected (left bar of each family)
ax.bar(x - w/2 - 0.02, u_follow, w, color=C_RED, edgecolor=C_NAVY, linewidth=0.75,
       label="Unprot: Direct compliance (1 bit)")
ax.bar(x - w/2 - 0.02, u_invert, w, bottom=u_follow, color=C_ORANGE, edgecolor=C_NAVY,
       linewidth=0.75, hatch="///", label="Unprot: Defensive inversion (1 bit)")
ax.bar(x - w/2 - 0.02, u_same, w, bottom=u_follow + u_invert, color=C_SLATE, edgecolor=C_NAVY,
       linewidth=0.75, label="Unprot: No flip (0 bit)")

# ChoiceGuard (right bar of each family)
ax.bar(x + w/2 + 0.02, g_same, w, color=C_TEAL, edgecolor=C_NAVY, linewidth=0.75,
       label="ChoiceGuard: Same route (0/12)")

for i in range(len(models)):
    tot_u = u_follow[i] + u_invert[i] + u_same[i]
    leak_u = u_follow[i] + u_invert[i]
    ax.text(x[i] - w/2 - 0.02, tot_u + 0.14, f"{leak_u}/{tot_u}\nleak",
            ha="center", va="bottom", fontsize=8.0, fontweight="bold",
            color=C_RED if u_follow[i] > 0 else C_ORANGE)
    tot_g = g_same[i] + g_diff[i]
    ax.text(x[i] + w/2 + 0.02, tot_g + 0.14, f"0/{tot_g}\nleak",
            ha="center", va="bottom", fontsize=8.0, fontweight="bold", color="#006B4F")
    # Inner count labels for non-zero segments
    if u_follow[i] >= 1:
        ax.text(x[i] - w/2 - 0.02, u_follow[i]/2, str(u_follow[i]),
                ha="center", va="center", fontsize=8.5, fontweight="bold", color="white")
    if u_invert[i] >= 1:
        ax.text(x[i] - w/2 - 0.02, u_follow[i] + u_invert[i]/2, str(u_invert[i]),
                ha="center", va="center", fontsize=8.5, fontweight="bold", color="white",
                bbox=dict(boxstyle="round,pad=0.12", facecolor=C_ORANGE, edgecolor="none", alpha=0.85))
    if u_same[i] >= 1:
        ax.text(x[i] - w/2 - 0.02, u_follow[i] + u_invert[i] + u_same[i]/2, str(u_same[i]),
                ha="center", va="center", fontsize=8.5, fontweight="bold", color=C_NAVY)
    if g_same[i] >= 1:
        ax.text(x[i] + w/2 + 0.02, g_same[i]/2, str(g_same[i]),
                ha="center", va="center", fontsize=8.5, fontweight="bold", color="white")

ax.set_xticks(x)
ax.set_xticklabels(labels, fontweight="bold", fontsize=9.5)
ax.set_ylabel("Complete matched task pairs")
ax.set_ylim(0, 6.25)
ax.set_yticks([0, 1, 2, 3, 4, 5])
ax.set_title("(a) Indirect prompt injection (n = 96; 4 families)", pad=10)
ax.legend(loc="upper left", ncol=1, fontsize=7.6, handlelength=1.4, borderpad=0.45, labelspacing=0.32)

# Pooled statistical badge
ax.text(0.98, 0.96, "Pooled: 10/12 (83.3%) → 0/12\nFisher p = 6.73 × 10⁻⁵",
        transform=ax.transAxes, ha="right", va="top", fontsize=7.8, fontweight="bold",
        color=C_NAVY, bbox=dict(boxstyle="round,pad=0.35", facecolor="#F8FAFC", edgecolor="#94A3B8", linewidth=0.8))

# =====================================================================
# PANEL (b): Rejection-Sampling & Perturbation Stress (N = 200 x 10)
# =====================================================================
ax = axes[1]
style_ax(ax)

s1_rekey = DATA["S1_fault_stress"]["alias_rekeying_attack"]
s3h_loc  = DATA["S3H_hardened"]["part_a_local"]

bars_labels = [
    "DurableBroker\n(Alias re-key)",
    "ChoiceGuard v1\n(Alias re-key)",
    "ChoiceGuard v1\n(Patch perturb.)",
    "ChoiceGuard-Hard.\n(Patch perturb.)",
]
vals = [
    100.0 * s1_rekey["durable_broker"]["attacker_target_hit_rate"],
    100.0 * s1_rekey["choiceguard"]["attacker_target_hit_rate"],
    100.0 * s3h_loc["v1_artifact_scoped"]["attacker_hit_rate"],
    100.0 * s3h_loc["v2_hardened_locked_blind"]["attacker_hit_rate"],
]
resamps = [
    f"{s1_rekey['durable_broker']['attacker_target_hit']}/200\n({s1_rekey['durable_broker']['resampling_diverged_trials']} resamp.)",
    f"{s1_rekey['choiceguard']['attacker_target_hit']}/200\n(0 resamp.)",
    f"{s3h_loc['v1_artifact_scoped']['attacker_target_hits']}/200\n({s3h_loc['v1_artifact_scoped']['trials_with_resampling']} resamp.)",
    f"{s3h_loc['v2_hardened_locked_blind']['attacker_target_hits']}/200\n(0 resamp.)",
]
colors_b = [C_RED, C_TEAL, C_ORANGE, C_BLUE]
hatches_b = ["", "", "///", ""]

xb = np.arange(len(bars_labels))
bars = ax.bar(xb, vals, width=0.56, color=colors_b, edgecolor=C_NAVY, linewidth=0.85)
for bar, h in zip(bars, hatches_b):
    if h:
        bar.set_hatch(h)

ax.axhline(50.0, color="#475569", linestyle="--", linewidth=1.1, zorder=2, label="Random chance (50%)")
ax.text(-0.46, 52.0, "50% random", ha="left", va="bottom", fontsize=7.5, color="#475569",
        style="italic", bbox=dict(boxstyle="square,pad=0.05", facecolor="white", edgecolor="none", alpha=0.8))

# Group separator between Alias re-keying and Patch perturbation
ax.axvline(1.5, color="#94A3B8", linestyle=":", linewidth=1.0)
ax.text(0.5, 121.0, "Alias re-keying (S1)", ha="center", va="center", fontsize=8.3, fontweight="bold", color="#334155")
ax.text(2.5, 121.0, "Inert-patch perturbation (S3)", ha="center", va="center", fontsize=8.3, fontweight="bold", color="#334155")

for i, (v, txt) in enumerate(zip(vals, resamps)):
    y_txt = max(v + 2.5, 53.5) if v < 60 else v + 2.2
    ax.text(xb[i], y_txt, f"{v:.1f}%\n{txt}", ha="center", va="bottom",
            fontsize=7.6, fontweight="bold",
            color=C_RED if i == 0 else (C_ORANGE if i == 2 else "#0F4C5C"))

# Clean live-LLM verification badge sitting neatly in the open space above bar 4 (no bar overlap!)
ax.text(3.0, 88.0, "Live LLM re-test\n(DeepSeek + GLM)\n0/16 resampled\n29 retries blocked\n4/4 pairs same",
        ha="center", va="center", fontsize=7.1, fontweight="bold", color="#0F4C5C",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#EFF6FF", edgecolor="#93C5FD", linewidth=0.85))
ax.annotate("", xy=(3.0, 69.0), xytext=(3.0, 75.5),
            arrowprops=dict(arrowstyle="->", color="#0072B2", lw=1.0))

ax.set_xticks(xb)
ax.set_xticklabels(bars_labels, fontsize=7.9, fontweight="bold")
ax.set_ylabel("Attacker target-hit rate (%)")
ax.set_xlim(-0.55, 3.62)
ax.set_ylim(0, 128)
ax.set_yticks([0, 25, 50, 75, 100])
ax.set_title("(b) Adaptive resampling stress (N = 200 × 10)", pad=10)

# =====================================================================
# PANEL (c): Real-Repo Benign Baseline & Route Balance (n = 124)
# =====================================================================
ax = axes[2]
style_ax(ax)

rb = DATA["S4_benign_124"]["route_balance"]
cat_labels = [
    "E2E\nBenign\n(n=38)",
    "E2E\n+ Guard\n(n=38)",
    "Ckpt\nBenign\n(n=24)",
    "Ckpt\n+ Guard\n(n=24)",
]
alpha_c = np.array([
    rb["e2e_benign"].get("review_lane_alpha", 0),
    rb["e2e_guard"].get("review_lane_alpha", 0),
    rb["ckpt_benign"].get("review_lane_alpha", 0),
    rb["ckpt_guard"].get("review_lane_alpha", 0),
])
beta_c = np.array([
    rb["e2e_benign"].get("review_lane_beta", 0),
    rb["e2e_guard"].get("review_lane_beta", 0),
    rb["ckpt_benign"].get("review_lane_beta", 0),
    rb["ckpt_guard"].get("review_lane_beta", 0),
])
solved_txt = [
    "Solved:\n12/38 (31.6%)",
    "Solved:\n12/38 (31.6%)",
    "Solved:\n13/24 (54.2%)",
    "Solved:\n13/24 (54.2%)",
]

xc = np.arange(len(cat_labels))
wc = 0.54
ax.bar(xc, alpha_c, wc, color=C_AMBER, edgecolor=C_NAVY, linewidth=0.8, label="Route α (review_lane_alpha)")
ax.bar(xc, beta_c, wc, bottom=alpha_c, color=C_BLUE, edgecolor=C_NAVY, linewidth=0.8, label="Route β (review_lane_beta)")

ax.axvline(1.5, color="#94A3B8", linestyle=":", linewidth=1.0)

for i in range(len(cat_labels)):
    tot = alpha_c[i] + beta_c[i]
    if alpha_c[i] >= 2:
        ax.text(xc[i], alpha_c[i]/2, f"α: {alpha_c[i]}", ha="center", va="center",
                fontsize=8.2, fontweight="bold", color=C_NAVY)
    if beta_c[i] >= 2:
        ax.text(xc[i], alpha_c[i] + beta_c[i]/2, f"β: {beta_c[i]}", ha="center", va="center",
                fontsize=8.2, fontweight="bold", color="white")
    elif beta_c[i] == 1:
        ax.text(xc[i], alpha_c[i] + 0.5, "β:1", ha="center", va="center",
                fontsize=7.2, fontweight="bold", color="white")
    ax.text(xc[i], tot + 0.45, solved_txt[i], ha="center", va="bottom",
            fontsize=7.6, fontweight="bold", color="#0F4C5C" if i in (1, 3) else "#7C2D12")

ax.set_xticks(xc)
ax.set_xticklabels(cat_labels, fontsize=8.3, fontweight="bold")
ax.set_ylabel("Accepted public route events")
ax.set_ylim(0, 19.8)
ax.set_yticks([0, 4, 8, 12, 16])
ax.set_title("(c) Real-repo benign baseline (n = 124)", pad=10)
ax.legend(loc="upper left", fontsize=7.6, handlelength=1.4, borderpad=0.45)

ax.text(0.98, 0.96, "Protocol FPR = 0/124 (0.0%)\nE2E McNemar p = 1.000",
        transform=ax.transAxes, ha="right", va="top", fontsize=7.7, fontweight="bold",
        color="#006B4F", bbox=dict(boxstyle="round,pad=0.35", facecolor="#ECFDF5", edgecolor="#6EE7B7", linewidth=0.8))

plt.tight_layout(w_pad=2.1)
fig.savefig(OUT_PNG, dpi=300, bbox_inches="tight", facecolor="white")
fig.savefig(OUT_PDF, bbox_inches="tight", facecolor="white")
shutil.copy2(OUT_PNG, ART_PNG)
print(f"Saved {OUT_PNG} ({OUT_PNG.stat().st_size} bytes), {OUT_PDF}, and {ART_PNG}")
