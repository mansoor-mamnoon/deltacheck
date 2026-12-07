"""Plot per-sequence warm-time ratios on the mined corpus (paper/generated/mined.pdf).

Each sequence contributes one point per comparison; sequences are sorted by the first
comparison. Ratios are baseline / DeltaCheck, so points above the 1x line are faster.
Colors are the first two slots of the validated default categorical palette; marker
shape is a secondary encoding so identity never relies on color alone.
"""

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
SERIES = (
    ("stock_tlc", "projected", "vs. stock TLC (1 worker)", "#257de0", "o"),
    ("fresh_projected", "projected", "vs. fresh projection (retention)", "#f47230", "^"),
)


def main():
    summary = json.loads((ROOT / "results" / "mined" / "summary.json").read_text())
    sequences = summary["sequences"]
    def ratio(s, baseline, candidate):
        return s["warm_ms"][baseline] / s["warm_ms"][candidate]
    order = sorted(sequences, key=lambda name: ratio(sequences[name], *SERIES[0][:2]))
    plt.rcParams.update({"font.size": 8, "font.family": "sans-serif", "axes.edgecolor": "#666666",
                         "axes.labelcolor": "#191919", "xtick.color": "#666666", "ytick.color": "#666666"})
    figure, axis = plt.subplots(figsize=(5.4, 2.3))
    axis.axhline(1.0, color="#666666", linewidth=0.8, linestyle="--", zorder=1)
    for baseline, candidate, label, color, marker in SERIES:
        values = [ratio(sequences[name], baseline, candidate) for name in order]
        axis.scatter(range(len(order)), values, s=14, color=color, marker=marker, label=label,
                     edgecolors="white", linewidths=0.6, zorder=3)
    axis.set_yscale("log")
    axis.set_xlabel(f"Mined revision sequences ({len(order)}), sorted by speedup over stock TLC")
    axis.set_ylabel("Warm-time ratio (log)")
    axis.set_xticks([])
    axis.grid(axis="y", color="#e6e6e6", linewidth=0.6, zorder=0)
    for side in ("top", "right"):
        axis.spines[side].set_visible(False)
    axis.legend(frameon=False, loc="upper left", fontsize=7)
    figure.tight_layout()
    out = ROOT / "paper" / "generated" / "mined.pdf"
    figure.savefig(out)
    figure.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
