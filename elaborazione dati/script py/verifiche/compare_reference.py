"""Confronta i risultati con le tabelle di riferimento."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crea_tabelle import COLONNE_MODELLO

KEYS = ["time_hours_from_start", "hr_hist10m_mean_raw", "motion_epoch_mag_mean_log1p"]


def crea_chiavi_confronto(frame: pd.DataFrame) -> list[tuple[int, ...]]:
    values = np.rint(frame[KEYS].to_numpy() * 1e8).astype(np.int64)
    return [tuple(row) for row in values]


def confronta_tabelle(features: pd.DataFrame, references: dict[str, Path], out: Path,
          atol: float = 1e-7) -> dict:
    index: dict[tuple[int, ...], list[int]] = {}
    for i, key in enumerate(crea_chiavi_confronto(features)):
        index.setdefault(key, []).append(i)
    summary = {"absolute_tolerance": atol, "feature_count": len(COLONNE_MODELLO), "splits": {}}
    manifest = {"format_version": 1,
                "provenance": "Row selection and ordering inferred from historical reference CSVs. Feature values are recomputed from raw data.",
                "splits": {}}
    column_rows = []
    provenance_rows = []
    for split, path in references.items():
        ref = pd.read_csv(path, float_precision="round_trip")
        if ref.columns.tolist() != COLONNE_MODELLO + ["target"]:
            raise ValueError(f"Unexpected historical schema in {path}")
        source_indices = []
        matched_reference_indices = []
        missing = []
        ambiguous = []
        manifest["splits"][split] = []
        for row_index, key in enumerate(crea_chiavi_confronto(ref)):
            candidates = index.get(key, [])
            # Anche la fase del sonno deve coincidere.
            candidates = [i for i in candidates if int(features.iloc[i].target) == int(ref.iloc[row_index].target)]
            if len(candidates) != 1:
                (missing if not candidates else ambiguous).append(row_index)
                continue
            i = candidates[0]
            source_indices.append(i)
            matched_reference_indices.append(row_index)
            source = features.iloc[i]
            entry = {"subject_id": str(source.subject_id),
                     "epoch_start_seconds": float(source.epoch_start_seconds)}
            manifest["splits"][split].append(entry)
            provenance_rows.append({"split": split, "reference_row": row_index, **entry})
        old = ref.iloc[matched_reference_indices][COLONNE_MODELLO].to_numpy()
        new = features.iloc[source_indices][COLONNE_MODELLO].to_numpy()
        delta = np.abs(new - old)
        close = np.isclose(new, old, atol=atol, rtol=0)
        for j, name in enumerate(COLONNE_MODELLO):
            column_rows.append({"split": split, "feature": name,
                                "compared_rows": len(new), "matching_rows": int(close[:, j].sum()),
                                "max_absolute_error": float(delta[:, j].max()) if len(new) else None,
                                "mean_absolute_error": float(delta[:, j].mean()) if len(new) else None})
        subjects = sorted({entry["subject_id"] for entry in manifest["splits"][split]})
        summary["splits"][split] = {
            "reference_rows": len(ref), "located_rows": len(new),
            "fully_matching_rows": int(close.all(axis=1).sum()),
            "missing_rows": missing, "ambiguous_rows": ambiguous,
            "subjects": subjects,
            "differing_columns": [COLONNE_MODELLO[j] for j in range(len(COLONNE_MODELLO)) if not close[:, j].all()],
        }
        if len(new):
            diffs = []
            for local_index in np.where(~close.all(axis=1))[0]:
                for j in np.where(~close[local_index])[0]:
                    diffs.append({"reference_row": matched_reference_indices[local_index],
                                  "subject_id": str(features.iloc[source_indices[local_index]].subject_id),
                                  "epoch_start_seconds": float(features.iloc[source_indices[local_index]].epoch_start_seconds),
                                  "feature": COLONNE_MODELLO[j], "reference": old[local_index, j],
                                  "reconstructed": new[local_index, j], "absolute_error": delta[local_index, j]})
            pd.DataFrame(diffs, columns=["reference_row", "subject_id", "epoch_start_seconds", "feature", "reference", "reconstructed", "absolute_error"]).to_csv(out / f"{split}_differences.csv", index=False)
    train_subjects = set(summary["splits"].get("train", {}).get("subjects", []))
    test_subjects = set(summary["splits"].get("test", {}).get("subjects", []))
    summary["subject_overlap"] = sorted(train_subjects & test_subjects)
    summary["all_rows_located"] = all(not s["missing_rows"] and not s["ambiguous_rows"] for s in summary["splits"].values())
    pd.DataFrame(column_rows).to_csv(out / "comparison_by_column.csv", index=False)
    pd.DataFrame(provenance_rows).to_csv(out / "historical_row_provenance.csv", index=False)
    (out / "comparison_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    # Salva il manifesto solo se sono state trovate tutte le righe.
    if summary["all_rows_located"]:
        (out / "historical_split_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    compact = {"all_rows_located": summary["all_rows_located"], "subject_overlap": summary["subject_overlap"],
               "splits": {name: {key: value for key, value in result.items()
                                   if key not in ["missing_rows", "ambiguous_rows"]}
                          for name, result in summary["splits"].items()}}
    print(json.dumps(compact, indent=2), flush=True)
    return summary


def esegui_confronto() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", type=Path, required=True)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--atol", type=float, default=1e-7)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    f = pd.read_csv(args.features, dtype={"subject_id": str}, float_precision="round_trip")
    confronta_tabelle(f, {"train": args.reference_dir / "train6.csv", "test": args.reference_dir / "test6.csv"}, args.output_dir, args.atol)


if __name__ == "__main__":
    esegui_confronto()
