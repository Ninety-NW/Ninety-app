"""Raggruppa movimento, battito ed etichette in intervalli da 30 secondi."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np  # Tempi e posizioni dei campioni.
import pandas as pd  # Tabelle e CSV.

from pulisci_dati import CARTELLA_DATI  # Riusa il percorso del primo script.

# 0: veglia, 1: leggero, 2: profondo, 3: REM.
FASI_SONNO = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3}


def allinea_persona(puliti: Path, persona: str) -> pd.DataFrame:
    """Dal NPZ di una persona crea la tabella degli intervalli."""
    with np.load(puliti / f"{persona}.npz", allow_pickle=False) as dati:
        tempi_movimento = dati["movimento"][:, 0]
        tempi_battito = dati["battito"][:, 0]
        fasi = dati["fasi"]
    return crea_indice_intervalli(persona, tempi_movimento, tempi_battito, fasi)


def crea_indice_intervalli(persona, tempi_movimento, tempi_battito, fasi):
    """Abbina campioni ed etichette ogni 30 secondi, senza calcolare statistiche."""
    fasi = fasi[np.isfinite(fasi).all(axis=1) & (fasi[:, 0] >= 0)]
    if not len(fasi):
        raise ValueError(f"Nessuna etichetta: {persona}")
    tempi = fasi[:, 0]
    if tempi[0] != 0 or np.any(np.diff(tempi) != 30):
        raise ValueError(f"Etichette non consecutive ogni 30 secondi: {persona}")

    # searchsorted trova il primo campione a partire dal tempo indicato.
    movimento_da = np.searchsorted(tempi_movimento, tempi, side="left")
    movimento_a = np.searchsorted(tempi_movimento, tempi + 30, side="left")
    battito_da = np.searchsorted(tempi_battito, tempi, side="left")
    battito_a = np.searchsorted(tempi_battito, tempi + 30, side="left")

    # Converte le fasi originali nei quattro codici del modello; -1 = sconosciuto.
    target = pd.Series(fasi[:, 1]).map(FASI_SONNO).fillna(-1).astype(int)

    # Tiene traccia degli intervalli utilizzabili.
    valido = ((tempi > 0) & (target.to_numpy() >= 0)
              & (movimento_a > movimento_da) & (battito_a > battito_da))

    # Una riga per intervallo, condivisa dai due sensori e dall'etichetta.
    return pd.DataFrame({
        "subject_id": persona, "epoch_start_seconds": tempi,
        "source_stage": fasi[:, 1].astype(int), "target": target,
        "movimento_da": movimento_da, "movimento_a": movimento_a,
        "battito_da": battito_da, "battito_a": battito_a, "valido": valido,
    })


def esegui_intervalli() -> None:
    """Legge i NPZ puliti e salva un CSV di intervalli per persona."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=CARTELLA_DATI / "puliti")
    parser.add_argument("--output-dir", type=Path, default=CARTELLA_DATI / "intervalli_30s")
    parser.add_argument("--subjects", nargs="+")
    args = parser.parse_args()
    ingresso, uscita = args.input_dir.resolve(), args.output_dir.resolve()
    if uscita == ingresso or ingresso in uscita.parents:
        parser.error("Usare una cartella di uscita separata dai campioni puliti")
    persone = args.subjects or sorted(p.stem for p in ingresso.glob("*.npz"))
    if not persone:
        parser.error("Nessun campione pulito: eseguire prima pulisci_dati.py")
    uscita.mkdir(parents=True, exist_ok=True)
    for persona in persone:
        tabella = allinea_persona(ingresso, persona)
        # Salva solo gli indici dei campioni e le etichette.
        tabella.to_csv(uscita / f"{persona}.csv", index=False)
        print(f"{persona}: {len(tabella)} intervalli allineati, {tabella.valido.sum()} validi", flush=True)


if __name__ == "__main__":
    esegui_intervalli()
