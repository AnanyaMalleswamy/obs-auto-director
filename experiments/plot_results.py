
import csv
from pathlib import Path
import matplotlib.pyplot as plt

ROOT = Path(__file__).parent.parent
CSV_PATH = ROOT / "results" / "algorithm_comparison.csv"
RESULTS_DIR = ROOT / "results"

data = []

with open(CSV_PATH, newline="", encoding="utf-8") as file:
    reader = csv.DictReader(file)
    for row in reader:
        if row["scenario"] == "ALL":
            data.append(row)

algorithms = ["dHash", "MSE", "SSIM"]

fig, axes = plt.subplots(1, 3, figsize=(15, 5))

for ax, algorithm in zip(axes, algorithms):
    rows = [
        r for r in data
        if r["algorithm"] == algorithm
    ]

    rows.sort(key=lambda r: float(r["threshold"]))

    thresholds = [
        float(r["threshold"]) for r in rows
    ]

    f1_scores = [
        float(r["F1_score"]) for r in rows
    ]

    ax.plot(thresholds, f1_scores, marker="o")
    ax.set_title(f"{algorithm} Performance")
    ax.set_xlabel("Threshold")
    ax.set_ylabel("F1 Score")
    ax.set_ylim(0, 1.05)
    ax.grid(True)

fig.suptitle("Slide Change Detection: Algorithm Comparison")
plt.tight_layout()

plt.savefig(
    RESULTS_DIR / "algorithm_comparison.png",
    dpi=300
)

plt.show()

print("Comparison graph saved successfully!")

# Load all scenario data separately

scenario_data = []

with open(CSV_PATH, newline="", encoding="utf-8") as file:
    reader = csv.DictReader(file)
    for row in reader:
        scenario_data.append(row)

# Scenario-wise false positive comparison

selected_thresholds = {
    "dHash": 12,
    "MSE": 0.005,
    "SSIM": 0.05
}

scenarios = ["normal", "cursor", "animation", "embedded_video"]

false_positives = {}

for algorithm, threshold in selected_thresholds.items():
    values = []

    for scenario in scenarios:
        matching_rows = [
            r for r in scenario_data
            if r["algorithm"] == algorithm
            and abs(float(r["threshold"]) - threshold) < 1e-9
            and r["scenario"] == scenario
        ]

        fp = int(matching_rows[0]["FP"]) if matching_rows else 0
        values.append(fp)

    false_positives[algorithm] = values

# Plot grouped bar chart

x = list(range(len(scenarios)))
width = 0.25

plt.figure(figsize=(10, 5))

for i, algorithm in enumerate(selected_thresholds):
    positions = [
        position + (i - 1) * width for position in x
    ]

    plt.bar(
        positions,
        false_positives[algorithm],
        width=width,
        label=algorithm
    )

plt.xticks(x, scenarios)
plt.xlabel("Scenario")
plt.ylabel("False Positive Count")
plt.title("Algorithm Robustness Across Scenarios")
plt.legend()
plt.grid(axis="y")
plt.tight_layout()

plt.savefig(
    RESULTS_DIR / "scenario_robustness.png",
    dpi=300
)

plt.show()

print("Scenario-wise graph saved successfully!")
