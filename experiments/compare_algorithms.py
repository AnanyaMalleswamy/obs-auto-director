
import csv
import time
from pathlib import Path
from collections import defaultdict
from PIL import Image

from obsdirector.vision import dhash, hamming
from experiments.metrics import mse_distance, ssim_distance


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "experiments" / "dataset" / "ground_truth.csv"
RESULTS = ROOT / "results"

THRESHOLDS = {
    "dHash": [4, 8, 12, 16, 24],
    "MSE": [0.001, 0.005, 0.01, 0.02, 0.05],
    "SSIM": [0.001, 0.005, 0.01, 0.02, 0.05],
}


def calculate_metrics(y_true, y_pred):
    tp = sum(t == 1 and p == 1 for t, p in zip(y_true, y_pred))
    fp = sum(t == 0 and p == 1 for t, p in zip(y_true, y_pred))
    fn = sum(t == 1 and p == 0 for t, p in zip(y_true, y_pred))
    tn = sum(t == 0 and p == 0 for t, p in zip(y_true, y_pred))

    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0
    )

    return tp, fp, fn, tn, precision, recall, f1


def main():
    RESULTS.mkdir(exist_ok=True)

    with open(DATASET, newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    rows.sort(key=lambda row: int(row["frame"]))

    previous_images = {}
    scores = []

    print("Calculating algorithm scores...")

    for row in rows:
        scenario = row["scenario"]
        frame = int(row["frame"])
        true_change = int(row["true_change"])

        image_path = ROOT / "experiments" / "dataset" / row["image_path"]

        with Image.open(image_path) as image:
            image = image.convert("RGB")

            if scenario not in previous_images:
                previous_images[scenario] = image.copy()
                continue

            previous = previous_images[scenario]

            start = time.perf_counter()
            dhash_score = hamming(dhash(previous), dhash(image))
            dhash_time = time.perf_counter() - start

            start = time.perf_counter()
            mse_score = mse_distance(previous, image)
            mse_time = time.perf_counter() - start

            start = time.perf_counter()
            ssim_score = ssim_distance(previous, image)
            ssim_time = time.perf_counter() - start

            scores.append({
                "frame": frame,
                "scenario": scenario,
                "true_change": true_change,
                "dHash": dhash_score,
                "MSE": mse_score,
                "SSIM": ssim_score,
                "dHash_time": dhash_time,
                "MSE_time": mse_time,
                "SSIM_time": ssim_time,
            })

            previous_images[scenario] = image.copy()

    # Save raw algorithm scores
    raw_path = RESULTS / "raw_scores.csv"

    with open(raw_path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=scores[0].keys())
        writer.writeheader()
        writer.writerows(scores)

    # Evaluate each threshold overall and per scenario
    comparison_rows = []

    scenarios = sorted({row["scenario"] for row in scores})
    groups = ["ALL"] + scenarios

    for algorithm, thresholds in THRESHOLDS.items():
        for threshold in thresholds:
            for scenario in groups:
                subset = (
                    scores if scenario == "ALL"
                    else [r for r in scores if r["scenario"] == scenario]
                )

                y_true = [r["true_change"] for r in subset]
                y_pred = [int(r[algorithm] >= threshold) for r in subset]

                tp, fp, fn, tn, precision, recall, f1 = calculate_metrics(
                    y_true, y_pred
                )

                avg_time = sum(
                    r[f"{algorithm}_time"] for r in subset
                ) / len(subset)

                comparison_rows.append({
                    "algorithm": algorithm,
                    "threshold": threshold,
                    "scenario": scenario,
                    "TP": tp,
                    "FP": fp,
                    "FN": fn,
                    "TN": tn,
                    "precision": round(precision, 4),
                    "recall": round(recall, 4),
                    "F1_score": round(f1, 4),
                    "avg_time_ms": round(avg_time * 1000, 4),
                })

    output_path = RESULTS / "algorithm_comparison.csv"

    with open(output_path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file, fieldnames=comparison_rows[0].keys()
        )
        writer.writeheader()
        writer.writerows(comparison_rows)

    print("\nComparison completed!")
    print(f"Frames evaluated: {len(scores)}")
    print(f"Raw scores: {raw_path}")
    print(f"Comparison results: {output_path}")

    print("\nOVERALL RESULTS")
    print("-" * 75)

    for row in comparison_rows:
        if row["scenario"] == "ALL":
            print(
                f'{row["algorithm"]:6} | '
                f'Threshold: {row["threshold"]:7} | '
                f'Precision: {row["precision"]:.4f} | '
                f'Recall: {row["recall"]:.4f} | '
                f'F1: {row["F1_score"]:.4f} | '
                f'Time: {row["avg_time_ms"]:.4f} ms'
            )


if __name__ == "__main__":
    main()
