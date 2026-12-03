"""Calcola le 25 variabili e salva le tabelle finali."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np  # Calcoli sui campioni.
import pandas as pd  # Tabelle e CSV.

from pulisci_dati import CARTELLA_DATI, formatta_sei_decimali
from crea_intervalli import FASI_SONNO, crea_indice_intervalli

EPSILON = 1e-6  # Evita divisori nulli.
QUOTA_TRAINING = 12527 / 21357  # Rapporto di righe dei due CSV originali.

# Colonne del modello.
COLONNE_MODELLO = [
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


def seleziona_intervallo(tempi: np.ndarray, valori: np.ndarray, inizio: float, fine: float) -> np.ndarray:
    """Dai tempi restituisce i campioni tra inizio incluso e fine esclusa."""
    primo, ultimo = np.searchsorted(tempi, [inizio, fine], side="left")
    return valori[primo:ultimo]


def calcola_statistiche(v: np.ndarray) -> dict[str, float] | None:
    """Dai campioni calcola media, deviazione standard, massimo, somma e range."""
    if not len(v):
        return None
    return {"mean": float(np.mean(v)), "std": float(np.std(v, ddof=0)),
            "max": float(np.max(v)), "sum": float(np.sum(v)),
            "range": float(np.ptp(v))}


def statistiche_vuote(media=0.0):
    """Se manca lo storico, usa questa media e mette le altre statistiche a zero."""
    return {"mean": media, "std": 0.0, "max": 0.0, "sum": 0.0, "range": 0.0}


def calcola_variazioni_movimento(t: np.ndarray, magnitude: np.ndarray, start: float, end: float) -> dict[str, float]:
    """Dai campioni calcola quanto cambia il movimento al secondo e lo riassume."""
    lo, hi = np.searchsorted(t, [start, end], side="left")
    # Servono almeno due campioni.
    if hi - lo < 2:
        return statistiche_vuote()
    jerk = np.abs(np.diff(magnitude[lo:hi])) / np.maximum(np.diff(t[lo:hi]), EPSILON)
    return calcola_statistiche(jerk)


def calcola_statistiche_persona(puliti: Path, subject: str, intervalli: pd.DataFrame) -> pd.DataFrame:
    """Da campioni e intervalli prepara le statistiche in memoria per una persona."""
    with np.load(puliti / f"{subject}.npz", allow_pickle=False) as dati:
        motion = dati["movimento"]
        hr = dati["battito"]
        fasi = dati["fasi"]

    # Misura quanto la magnitudine dei tre assi si discosta da 1 g.
    magnitude = np.abs(np.linalg.norm(motion[:, 1:4], axis=1) - 1.0)
    mt = motion[:, 0]
    ht, heart = hr[:, 0], hr[:, 1]
    attesi = crea_indice_intervalli(subject, mt, ht, fasi)

    # Controlla che gli indici corrispondano ancora ai campioni.
    if not intervalli.equals(attesi):
        raise ValueError(f"Campioni cambiati: rigenerare gli intervalli di {subject}")
    rows = []

    # Usa solo intervalli con entrambi i sensori e una fase valida.
    for riga in intervalli.loc[intervalli.valido].itertuples(index=False):
        timestamp, stage = riga.epoch_start_seconds, riga.source_stage
        # me/je/he: movimento, variazioni e battito dei 30 secondi.
        # m2/m5/m10, h5/h10, j5: statistiche dei minuti precedenti.
        groups = {
            "me": calcola_statistiche(magnitude[riga.movimento_da:riga.movimento_a]),
            "je": calcola_variazioni_movimento(mt, magnitude, timestamp, timestamp + 30),
            "he": calcola_statistiche(heart[riga.battito_da:riga.battito_a]),
        }
        for seconds, suffix in [(120, "2"), (300, "5"), (600, "10")]:
            # Usa solo i campioni precedenti ai 30 secondi correnti.
            groups[f"m{suffix}"] = calcola_statistiche(seleziona_intervallo(mt, magnitude, max(0, timestamp-seconds), timestamp)) or statistiche_vuote()
            if seconds != 120:
                past = heart[ht < timestamp]
                last_hr = float(past[-1]) if len(past) else 60.
                groups[f"h{suffix}"] = calcola_statistiche(seleziona_intervallo(ht, heart, max(0, timestamp-seconds), timestamp)) or statistiche_vuote(last_hr)
        groups["j5"] = calcola_variazioni_movimento(mt, magnitude, max(0, timestamp-300), timestamp)
        if any(v is None for v in groups.values()):
            raise ValueError(f"Intervallo vuoto indicato come valido: {subject}")
        row = {"subject_id": subject, "epoch_start_seconds": timestamp,
               "source_stage": int(stage), "target": FASI_SONNO[int(stage)]}
        for group, measures in groups.items():
            row.update({f"{group}_{key}": value for key, value in measures.items()})
        rows.append(row)
    return pd.DataFrame(rows)


def calcola_variabili_modello(a: pd.DataFrame) -> pd.DataFrame:
    """Dalle statistiche costruisce le 25 variabili e aggiunge la fase del sonno."""
    if a.empty:
        raise ValueError("No complete epochs")
    elapsed = a.epoch_start_seconds.to_numpy() - float(a.epoch_start_seconds.iloc[0])

    # Ore dalla prima riga valida.
    hours = formatta_sei_decimali(elapsed / 3600)
    last_jump_index = None
    since_jump = []

    # Dopo un salto conta le righe valide: eventuali buchi non vengono contati.
    for i, mean in enumerate(a.he_mean):
        since_jump.append(float(hours[i] * 60) if last_jump_index is None
                          else (i - last_jump_index) * .5)
        if i and abs(mean - a.he_mean.iloc[i-1]) >= 5:
            last_jump_index = i
    log = np.log1p  # log(1 + valore): comprime i valori grandi, accetta anche zero.

    # Costruisce le colonne richieste dal modello.
    f = pd.DataFrame({
        "motion_hist5m_mag_max_log1p": log(a.m5_max),
        "motion_hist10m_mag_std_log1p": log(a.m10_std),
        "motion_hist5m_jerk_std_log1p": log(a.j5_std),
        "motion_hist5m_mag_std_log1p": log(a.m5_std),
        "hr_hist10m_cv_raw": a.h10_std / (a.h10_mean + EPSILON),
        "hr_hist5m_cv_raw": a.h5_std / (a.h5_mean + EPSILON),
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
        "hr_epoch_mean_div_hist10m_mean": a.he_mean / (a.h10_mean + EPSILON),
        "motion_epoch_mag_minus_hist2m_mean": a.me_mean-a.m2_mean,
        "hr_hist10m_mean_raw": a.h10_mean,
        "motion_epoch_mag_max_log1p": log(a.me_max),
        "target": a.target.astype(int),
    })
    f = f[COLONNE_MODELLO + ["target"]]
    for key in ["subject_id", "epoch_start_seconds", "source_stage"]:
        f[key] = a[key].to_numpy()
    if not np.isfinite(f[COLONNE_MODELLO].to_numpy()).all():
        raise ValueError("Nonfinite feature value")
    return f


def dividi_training_test(tabella, quota_training=QUOTA_TRAINING, seed=None):
    """Estrae persone a caso e avvicina il rapporto di righe alla quota richiesta."""
    if not 0 < quota_training < 1:
        raise ValueError("La quota training deve essere compresa tra 0 e 1 esclusi.")
    chiavi = ["subject_id", "epoch_start_seconds"]
    if tabella[chiavi].isna().any().any() or tabella.duplicated(chiavi).any():
        raise ValueError("Persona e tempo mancanti o duplicati.")
    conteggi = tabella.groupby("subject_id").size()
    if len(conteggi) < 2:
        raise ValueError("Servono almeno due persone per separare training e test.")
    casuale = np.random.default_rng(seed)

    # Prova gruppi casuali e tiene quello col rapporto di righe piu vicino.
    migliore = None
    for _ in range(100):
        ordine = conteggi.iloc[casuale.permutation(len(conteggi))]
        scarti = abs(ordine.cumsum().to_numpy()[:-1] - len(tabella) * quota_training)
        taglio = int(np.argmin(scarti)) + 1
        if migliore is None or scarti[taglio - 1] < migliore[0]:
            migliore = (scarti[taglio - 1], ordine.index[:taglio])

    # Una persona resta interamente in uno dei due insiemi.
    nel_training = tabella.subject_id.isin(migliore[1])
    training, test = tabella.loc[nel_training], tabella.loc[~nel_training]
    if not training[COLONNE_MODELLO].merge(test[COLONNE_MODELLO], how="inner").empty:
        raise ValueError("Righe con variabili identiche tra training e test.")

    # Mescola anche l'ordine delle righe di ciascuna tabella.
    return tuple(parte.iloc[casuale.permutation(len(parte))].reset_index(drop=True)
                 for parte in [training, test])


def salva_training_test(tabella, uscita, quota_training=QUOTA_TRAINING, seed=None):
    """Divide a caso, salva i CSV e annota la provenienza delle righe estratte."""
    training, test = dividi_training_test(tabella, quota_training, seed)
    provenienza = []
    for split, parte in [("train", training), ("test", test)]:
        parte[COLONNE_MODELLO + ["target"]].to_csv(uscita / f"{split}.csv", index=False)
        righe = parte[["subject_id", "epoch_start_seconds"]].copy()
        righe.insert(0, "riga_csv", range(len(righe)))
        righe.insert(0, "split", split)
        provenienza.append(righe)
        print(f"{split}: {len(parte)} righe ({len(parte) / len(tabella):.2%}), {parte.subject_id.nunique()} persone", flush=True)
    # E un resoconto dell'estrazione, non una selezione da rileggere al prossimo avvio.
    pd.concat(provenienza, ignore_index=True).to_csv(uscita / "suddivisione.csv", index=False)


def esegui_tabelle() -> None:
    """Calcola le variabili di tutte le persone, le unisce e salva i CSV finali."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=CARTELLA_DATI / "intervalli_30s")
    parser.add_argument("--output-dir", type=Path, default=CARTELLA_DATI / "tabelle")
    parser.add_argument("--clean-dir", type=Path, default=CARTELLA_DATI / "puliti")
    parser.add_argument("--train-ratio", type=float, default=QUOTA_TRAINING)
    parser.add_argument("--seed", type=int, help="Facoltativo: ripete la stessa estrazione")
    parser.add_argument("--no-splits", action="store_true")
    args = parser.parse_args()
    if not args.no_splits and not 0 < args.train_ratio < 1:
        parser.error("--train-ratio deve essere compreso tra 0 e 1 esclusi")
    ingresso, uscita = args.input_dir.resolve(), args.output_dir.resolve()
    repo = Path(__file__).resolve().parents[2]
    protette = [CARTELLA_DATI.parent / "dataset finale", repo / "Ninety", args.clean_dir.resolve()]
    if uscita == ingresso or ingresso in uscita.parents or any(
        uscita == cartella or cartella in uscita.parents for cartella in protette
    ):
        parser.error("Usare una cartella di uscita separata dagli ingressi e dai CSV originali")
    percorsi = sorted(ingresso.glob("*.csv"))
    if not percorsi:
        parser.error("Nessun intervallo: eseguire prima crea_intervalli.py")
    tabelle = []
    for percorso in percorsi:
        intervalli = pd.read_csv(percorso, dtype={"subject_id": str}, float_precision="round_trip")
        statistiche = calcola_statistiche_persona(args.clean_dir, percorso.stem, intervalli)
        # Le statistiche intermedie restano in memoria, non vengono salvate.
        tabelle.append(calcola_variabili_modello(statistiche))
        print(f"{percorso.stem}: calcolate le variabili di {len(statistiche)} intervalli", flush=True)

    # Unisce le persone in una sola tabella.
    completa = pd.concat(tabelle, ignore_index=True)
    uscita.mkdir(parents=True, exist_ok=True)
    completa.to_csv(uscita / "all_features_with_provenance.csv", index=False)
    if not args.no_splits:
        salva_training_test(completa, uscita, args.train_ratio, args.seed)
    print(f"Salvate {len(completa)} righe con 25 variabili in {uscita}", flush=True)

if __name__ == "__main__":
    esegui_tabelle()
