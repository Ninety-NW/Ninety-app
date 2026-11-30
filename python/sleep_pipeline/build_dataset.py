"""Reconstruction of Ninety's lost preprocessing; not the original historical code.

Build the 25 model features from the public Sleep-Accel v1.0.0 raw recordings.
Reference CSVs are never used to calculate features. See README.txt for provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

FEATURES = [
    "motion_hist5m_mag_max_log1p", "motion_hist10m_mag_std_log1p",
    "motion_hist5m_jerk_std_log1p", "motion_hist5m_mag_std_log1p",
    "hr_hist10m_cv_raw", "hr_hist5m_cv_raw", "hr_hist10m_std_raw",
    "hr_hist5m_std_raw", "minutes_since_last_hr_jump_log1p",
    "time_hours_from_start", "elapsed_minutes_log1p",
    "motion_hist10m_mag_mean_log1p", "motion_epoch_jerk_minus_hist5m_mean",
    "motion_hist5m_mag_mean_log1p", "motion_hist5m_mag_sum_log1p",
    "motion_epoch_mag_minus_hist5m_mean", "motion_hist2m_mag_std_log1p",
    "motion_hist2m_mag_mean_log1p", "hr_epoch_range_minus_hist5m_range",
    "motion_epoch_mag_mean_log1p", "hr_epoch_std_minus_hist5m_std",
    "hr_epoch_mean_div_hist10m_mean", "motion_epoch_mag_minus_hist2m_mean",
    "hr_hist10m_mean_raw", "motion_epoch_mag_max_log1p",
]
LABELS = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3}
EPS = 1e-6


def six_decimals(values: np.ndarray) -> np.ndarray:
    """Emulate text serialization with %.6f (not equivalent to np.round at ties)."""
    return np.char.mod("%.6f", values).astype(np.float64)


def load_sensor(path: Path, delimiter: str | None) -> np.ndarray:
    values = np.loadtxt(path, delimiter=delimiter, ndmin=2)
    values = values[np.isfinite(values).all(axis=1) & (values[:, 0] >= 0)]
    values = six_decimals(values)
    # Stable sort and deduplicate timestamps before calculating derivatives.
    values = values[np.argsort(values[:, 0], kind="stable")]
    if len(values):
        values = values[np.r_[True, np.diff(values[:, 0]) > 0]]
    return values


def window(t: np.ndarray, v: np.ndarray, start: float, end: float) -> np.ndarray:
    """Half-open [start, end); the historical window excludes the current epoch."""
    lo, hi = np.searchsorted(t, [start, end], side="left")
    return v[lo:hi]


def stats(v: np.ndarray) -> dict[str, float] | None:
    if not len(v):
        return None
    return {"mean": float(np.mean(v)), "std": float(np.std(v, ddof=0)),
            "max": float(np.max(v)), "sum": float(np.sum(v)),
            "range": float(np.ptp(v))}


def zero_stats() -> dict[str, float]:
    return dict.fromkeys(["mean", "std", "max", "sum", "range"], 0.0)


def fallback_stats(mean: float) -> dict[str, float]:
    result = zero_stats()
    result["mean"] = mean
    return result


def jerk_stats(t: np.ndarray, magnitude: np.ndarray, start: float, end: float) -> dict[str, float]:
    lo, hi = np.searchsorted(t, [start, end], side="left")
    # Recompute the derivative inside each window: do not cross its boundary.
    if hi - lo < 2:
        return zero_stats()
    jerk = np.abs(np.diff(magnitude[lo:hi])) / np.maximum(np.diff(t[lo:hi]), EPS)
    return stats(jerk)


def subject_aggregates(raw: Path, subject: str) -> pd.DataFrame:
    motion = load_sensor(raw / "motion" / f"{subject}_acceleration.txt", None)
    hr = load_sensor(raw / "heart_rate" / f"{subject}_heartrate.txt", ",")
    labels = np.loadtxt(raw / "labels" / f"{subject}_labeled_sleep.txt", ndmin=2)
    if len(motion) < 2 or len(hr) < 2:
        raise ValueError(f"Not enough observations for {subject}")
    # Observed in reference tables: the first nonnegative sensor observation
    # is absent. Preserve this explicitly rather than hiding it in CSV parsing.
    magnitude_all = np.abs(np.linalg.norm(motion[:, 1:4], axis=1) - 1.0)
    mt, magnitude = motion[1:, 0], magnitude_all[1:]
    ht, heart = hr[1:, 0], hr[1:, 1]
    rows = []
    for timestamp, stage in labels:
        if not np.isfinite(timestamp) or timestamp <= 0 or stage not in LABELS:
            continue
        groups = {
            "me": stats(window(mt, magnitude, timestamp, timestamp + 30)),
            "je": jerk_stats(mt, magnitude, timestamp, timestamp + 30),
            "he": stats(window(ht, heart, timestamp, timestamp + 30)),
        }
        for seconds, suffix in [(120, "2"), (300, "5"), (600, "10")]:
            groups[f"m{suffix}"] = stats(window(mt, magnitude, max(0, timestamp-seconds), timestamp)) or zero_stats()
            if seconds != 120:
                past = heart[ht < timestamp]
                last_hr = float(past[-1]) if len(past) else 60.
                groups[f"h{suffix}"] = stats(window(ht, heart, max(0, timestamp-seconds), timestamp)) or fallback_stats(last_hr)
        groups["j5"] = jerk_stats(mt, magnitude, max(0, timestamp-300), timestamp)
        if any(v is None for v in groups.values()):
            continue
        row = {"subject_id": subject, "epoch_start_seconds": timestamp,
               "source_stage": int(stage), "target": LABELS[int(stage)]}
        for group, measures in groups.items():
            row.update({f"{group}_{key}": value for key, value in measures.items()})
        rows.append(row)
    return pd.DataFrame(rows)


def features_from_aggregates(a: pd.DataFrame) -> pd.DataFrame:
    if a.empty:
        raise ValueError("No complete epochs")
    a = a.copy()
    elapsed = a.epoch_start_seconds.to_numpy() - float(a.epoch_start_seconds.iloc[0])
    # The stored time coordinate was rounded to six decimal hours before use.
    hours = six_decimals(elapsed / 3600)
    last_jump_index = None
    since_jump = []
    # Historical compatibility: this counter advances by retained 30s rows,
    # not wall-clock time across discarded/unscored epochs. Preserve the old
    # behavior explicitly; do not mistake it for true elapsed physical time.
    for i, mean in enumerate(a.he_mean):
        since_jump.append(float(hours[i] * 60) if last_jump_index is None
                          else (i - last_jump_index) * .5)
        if i and abs(mean - a.he_mean.iloc[i-1]) >= 5:
            last_jump_index = i
    log = np.log1p
    f = pd.DataFrame({
        "motion_hist5m_mag_max_log1p": log(a.m5_max),
        "motion_hist10m_mag_std_log1p": log(a.m10_std),
        "motion_hist5m_jerk_std_log1p": log(a.j5_std),
        "motion_hist5m_mag_std_log1p": log(a.m5_std),
        "hr_hist10m_cv_raw": a.h10_std / (a.h10_mean + EPS),
        "hr_hist5m_cv_raw": a.h5_std / (a.h5_mean + EPS),
        "hr_hist10m_std_raw": a.h10_std,
        "hr_hist5m_std_raw": a.h5_std,
        "minutes_since_last_hr_jump_log1p": log(since_jump),
        "time_hours_from_start": hours,
        "elapsed_minutes_log1p": log(hours * 60),
        "motion_hist10m_mag_mean_log1p": log(a.m10_mean),
        "motion_epoch_jerk_minus_hist5m_mean": a.je_mean-a.j5_mean,
        "motion_hist5m_mag_mean_log1p": log(a.m5_mean),
        "motion_hist5m_mag_sum_log1p": log(a.m5_sum),
        "motion_epoch_mag_minus_hist5m_mean": a.me_mean-a.m5_mean,
        "motion_hist2m_mag_std_log1p": log(a.m2_std),
        "motion_hist2m_mag_mean_log1p": log(a.m2_mean),
        "hr_epoch_range_minus_hist5m_range": a.he_range-a.h5_range,
        "motion_epoch_mag_mean_log1p": log(a.me_mean),
        "hr_epoch_std_minus_hist5m_std": a.he_std-a.h5_std,
        "hr_epoch_mean_div_hist10m_mean": a.he_mean / (a.h10_mean + EPS),
        "motion_epoch_mag_minus_hist2m_mean": a.me_mean-a.m2_mean,
        "hr_hist10m_mean_raw": a.h10_mean,
        "motion_epoch_mag_max_log1p": log(a.me_max),
        "target": a.target.astype(int),
    })
    f = f[FEATURES + ["target"]]
    for key in ["subject_id", "epoch_start_seconds", "source_stage"]:
        f[key] = a[key].to_numpy()
    if not np.isfinite(f[FEATURES].to_numpy()).all():
        raise ValueError("Nonfinite feature value")
    return f


def export_historical_splits(features: pd.DataFrame, manifest_path: Path, out: Path) -> dict:
    """Apply recovered row identities/order; no historical feature values are read."""
    manifest = pd.read_csv(manifest_path, dtype={"subject_id": str})
    required = ["split", "reference_row", "subject_id", "epoch_start_seconds"]
    if manifest.columns.tolist() != required:
        raise ValueError("Unexpected row-manifest schema")
    available = features.copy()
    if available.duplicated(["subject_id", "epoch_start_seconds"]).any():
        raise ValueError("Duplicate source epoch")
    available = available.set_index(["subject_id", "epoch_start_seconds"])
    sets = {split: set(group.subject_id) for split, group in manifest.groupby("split")}
    if sets.get("train", set()) & sets.get("test", set()):
        raise ValueError("Participant leakage between train and test")
    result = {}
    for split, name in [("train", "train6_reconstructed.csv"), ("test", "test6_reconstructed.csv")]:
        rows = manifest[manifest.split == split].sort_values("reference_row")
        if rows.empty or rows.reference_row.tolist() != list(range(len(rows))):
            raise ValueError(f"Missing/duplicate manifest row in {split}")
        keys = list(zip(rows.subject_id, rows.epoch_start_seconds))
        missing = [key for key in keys if key not in available.index]
        if missing:
            raise ValueError(f"{len(missing)} manifest epochs missing, e.g. {missing[:3]}")
        output = available.loc[keys, FEATURES + ["target"]].reset_index(drop=True)
        output.target = output.target.astype(int)
        output.to_csv(out / name, index=False)
        result[split] = {"rows": len(output), "subjects": sorted(sets[split]),
                         "class_counts": {str(k): int(v) for k, v in output.target.value_counts().sort_index().items()},
                         "file": name}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--subjects", nargs="+", help="Optional subject IDs")
    parser.add_argument("--manifest", type=Path,
                        default=Path(__file__).with_name("historical_rows.csv"))
    parser.add_argument("--no-splits", action="store_true", help="Only generate all participant features")
    parser.add_argument("--reuse-cache", action="store_true", help="Reuse cached aggregates only for identical code and input files")
    parser.add_argument("--refresh-cache", action="store_true")
    args = parser.parse_args()
    raw = args.raw_dir.resolve()
    out = args.output_dir.resolve()
    repo = Path(__file__).resolve().parents[2]
    if raw == out or raw in out.parents or out in [repo / "dataset", repo / "Ninety"]:
        raise ValueError("Outputs must be outside the original raw-data folder")
    out.mkdir(parents=True, exist_ok=True)
    cache = out / "aggregate_cache_v3"
    cache.mkdir(exist_ok=True)
    subjects = args.subjects or sorted(p.name.removesuffix("_labeled_sleep.txt")
                                      for p in (raw / "labels").glob("*_labeled_sleep.txt"))
    if not subjects:
        raise ValueError("No participant label files found")
    frames = []
    code_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    for subject in subjects:
        path = cache / f"{subject}.csv"
        stamp_path = cache / f"{subject}.json"
        paths = [raw / "motion" / f"{subject}_acceleration.txt",
                 raw / "heart_rate" / f"{subject}_heartrate.txt",
                 raw / "labels" / f"{subject}_labeled_sleep.txt"]
        stamp = {"code_sha256": code_hash, "inputs": [
            {"path": str(p.resolve()), "size": p.stat().st_size, "mtime_ns": p.stat().st_mtime_ns}
            for p in paths]}
        cache_valid = stamp_path.exists() and json.loads(stamp_path.read_text()) == stamp
        if path.exists() and args.reuse_cache and cache_valid and not args.refresh_cache:
            a = pd.read_csv(path, dtype={"subject_id": str}, float_precision="round_trip")
        else:
            a = subject_aggregates(raw, subject)
            a.to_csv(path, index=False)
            stamp_path.write_text(json.dumps(stamp, indent=2), encoding="utf-8")
        f = features_from_aggregates(a)
        frames.append(f)
        print(f"{subject}: {len(f)} complete labelled epochs", flush=True)
    all_features = pd.concat(frames, ignore_index=True)
    all_features.to_csv(out / "all_features_with_provenance.csv", index=False)
    metadata = {"reconstruction": True, "source": "https://physionet.org/content/sleep-accel/1.0.0/",
                "participants": subjects, "rows": len(all_features), "epoch_seconds": 30,
                "windows_seconds": [120, 300, 600], "label_map": LABELS,
                "note": "Run compare_reference.py to measure historical agreement; not assumed exact."}
    if not args.no_splits:
        if not args.manifest.is_file():
            raise ValueError("Historical manifest missing; run compare_reference.py or use --no-splits")
        metadata["manifest_sha256"] = hashlib.sha256(args.manifest.read_bytes()).hexdigest()
        metadata["splits"] = export_historical_splits(all_features, args.manifest, out)
    (out / "build_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
