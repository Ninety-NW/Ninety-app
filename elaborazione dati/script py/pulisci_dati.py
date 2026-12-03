"""Pulisce i file dei sensori e salva un file per persona."""
from __future__ import annotations

import argparse  # Opzioni da terminale.
from pathlib import Path  # Percorsi dei file.

import numpy as np  # Campioni numerici e file NPZ.

CARTELLA_DATI = Path(__file__).resolve().parents[1] / "dati"


def formatta_sei_decimali(values: np.ndarray) -> np.ndarray:
    """Porta i valori a sei decimali."""
    return np.char.mod("%.6f", values).astype(np.float64)


def leggi_sensore(path: Path, delimiter: str | None) -> np.ndarray:
    """Dal file del sensore restituisce i campioni puliti, ordinati per tempo."""
    values = np.loadtxt(path, delimiter=delimiter, ndmin=2)

    # Toglie valori non validi e tempi negativi.
    values = values[np.isfinite(values).all(axis=1) & (values[:, 0] >= 0)]
    values = formatta_sei_decimali(values)

    # Ordina per tempo e rimuove i duplicati.
    values = values[np.argsort(values[:, 0], kind="stable")]
    if len(values):
        values = values[np.r_[True, np.diff(values[:, 0]) > 0]]
    return values


def pulisci_persona(grezzi: Path, persona: str) -> dict:
    """Legge i tre file di una persona e restituisce movimento, battito e fasi."""
    movimento = leggi_sensore(grezzi / "motion" / f"{persona}_acceleration.txt", None)
    battito = leggi_sensore(grezzi / "heart_rate" / f"{persona}_heartrate.txt", ",")
    fasi = np.loadtxt(grezzi / "labels" / f"{persona}_labeled_sleep.txt", ndmin=2)

    # Nel dataset lo zero delle etichette e comune ai due sensori.
    if not len(fasi) or fasi[0, 0] != 0:
        raise ValueError(f"Manca il riferimento iniziale a zero: {persona}")
    if len(movimento) < 2 or len(battito) < 2:
        raise ValueError(f"Campioni insufficienti: {persona}")

    # Salta il primo campione, come nelle tabelle di riferimento.
    return {"movimento": movimento[1:], "battito": battito[1:], "fasi": fasi}


def esegui_pulizia() -> None:
    """Per ogni persona pulisce i grezzi e salva un NPZ in puliti/."""
    # Senza opzioni usa le cartelle predefinite.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, default=CARTELLA_DATI / "puliti")
    parser.add_argument("--subjects", nargs="+")
    args = parser.parse_args()
    if args.raw_dir is None:
        cartelle = sorted(p.parent for p in (CARTELLA_DATI / "extracted").glob("*/labels"))
        if len(cartelle) != 1:
            parser.error("Indicare --raw-dir con la cartella dei dati grezzi")
        args.raw_dir = cartelle[0]
    grezzi, uscita = args.raw_dir.resolve(), args.output_dir.resolve()
    if uscita == grezzi or grezzi in uscita.parents:
        parser.error("Usare una cartella di uscita separata dai grezzi")
    persone = args.subjects or sorted(p.name.removesuffix("_labeled_sleep.txt")
                                     for p in (grezzi / "labels").glob("*_labeled_sleep.txt"))
    if not persone:
        parser.error("Nessun file delle fasi del sonno trovato")
    uscita.mkdir(parents=True, exist_ok=True)
    for persona in persone:
        dati = pulisci_persona(grezzi, persona)
        # NPZ conserva tutti i numeri senza perdere precisione.
        np.savez(uscita / f"{persona}.npz", **dati)
        print(f"{persona}: campioni puliti salvati", flush=True)


if __name__ == "__main__":
    # Parte solo se si esegue questo file, non quando viene importato.
    esegui_pulizia()
