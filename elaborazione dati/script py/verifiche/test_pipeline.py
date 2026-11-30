"""Test dell'elaborazione dati."""
import unittest
import tempfile
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pulisci_dati import formatta_sei_decimali, pulisci_persona
from crea_intervalli import FASI_SONNO, allinea_persona
from crea_tabelle import COLONNE_MODELLO, salva_training_test, calcola_variabili_modello, calcola_statistiche_persona, calcola_variazioni_movimento, calcola_statistiche, seleziona_intervallo


class PipelineTests(unittest.TestCase):
    def test_passaggi_con_file_intermedi(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for nome in ['motion', 'heart_rate', 'labels', 'puliti']:
                (root / nome).mkdir()
            tempi = np.array([-1., 0., 30., 31., 60., 61.])
            movimento = np.column_stack([tempi, np.zeros(6), np.zeros(6), np.ones(6)])
            battito = np.array([[-1., 60.], [0., 60.], [30., 61.], [60., 65.], [61., 67.]])
            np.savetxt(root / 'motion/a_acceleration.txt', movimento)
            np.savetxt(root / 'heart_rate/a_heartrate.txt', battito, delimiter=',')
            np.savetxt(root / 'labels/a_labeled_sleep.txt', [[0., 0.], [30., 0.], [60., 5.]])
            puliti = pulisci_persona(root, 'a')
            self.assertEqual(puliti['movimento'][0, 0], 30.)
            np.savez(root / 'puliti/a.npz', **puliti)
            intervalli = allinea_persona(root / 'puliti', 'a')
            self.assertEqual(intervalli.epoch_start_seconds.tolist(), [0., 30., 60.])
            self.assertEqual(intervalli.valido.tolist(), [False, True, True])
            self.assertEqual(intervalli.movimento_a.iloc[1] - intervalli.movimento_da.iloc[1], 2)
            self.assertEqual(intervalli.battito_a.iloc[1] - intervalli.battito_da.iloc[1], 1)
            self.assertFalse(any('mean' in nome or 'std' in nome for nome in intervalli.columns))
            intervalli.to_csv(root / 'intervalli.csv', index=False)
            riletto = pd.read_csv(root / 'intervalli.csv', dtype={'subject_id': str}, float_precision='round_trip')
            statistiche = calcola_statistiche_persona(root / 'puliti', 'a', riletto)
            risultato = calcola_variabili_modello(statistiche)
            self.assertEqual(risultato.target.tolist(), [0, 3])
            self.assertEqual(risultato.epoch_start_seconds.tolist(), [30., 60.])
            self.assertEqual(risultato.time_hours_from_start.tolist(), [0., .008333])
            self.assertEqual(risultato.shape[1], 29)
            modificati = riletto.copy()
            modificati.loc[1, 'battito_da'] += 1
            with self.assertRaisesRegex(ValueError, 'Campioni cambiati'):
                calcola_statistiche_persona(root / 'puliti', 'a', modificati)

    def test_allineamento_con_etichetta_sconosciuta_e_sensore_mancante(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            movimento = np.array([[30., 0., 0., 1.], [60., 0., 0., 1.], [90., 0., 0., 1.]])
            battito = np.array([[60., 60.], [90., 62.]])
            fasi = np.array([[0., 0.], [30., 0.], [60., -1.], [90., 2.]])
            np.savez(root / 'a.npz', movimento=movimento, battito=battito, fasi=fasi)
            intervalli = allinea_persona(root, 'a')
            self.assertEqual(len(intervalli), 4)
            self.assertEqual(intervalli.valido.tolist(), [False, False, False, True])
            risultato = calcola_statistiche_persona(root, 'a', intervalli)
            self.assertEqual(risultato.epoch_start_seconds.tolist(), [90.])
            self.assertEqual(risultato.target.tolist(), [1])

    def test_history_excludes_current_epoch(self):
        t = np.array([0., 29., 30., 59., 60.])
        np.testing.assert_array_equal(seleziona_intervallo(t, t, 0, 30), [0., 29.])
        np.testing.assert_array_equal(seleziona_intervallo(t, t, 30, 60), [30., 59.])

    def test_jerk_does_not_cross_window_boundary(self):
        t = np.array([0., 1., 2., 3.])
        magnitude = np.array([0., 100., 101., 102.])
        self.assertEqual(calcola_variazioni_movimento(t, magnitude, 1, 4)["mean"], 1.)
        self.assertEqual(calcola_variazioni_movimento(t, magnitude, 1, 4)["std"], 0.)

    def test_single_sample_jerk_is_zero(self):
        self.assertEqual(calcola_variazioni_movimento(np.array([0.]), np.array([1.]), 0, 30)["mean"], 0.)

    def test_population_standard_deviation(self):
        self.assertEqual(calcola_statistiche(np.array([1., 3.]))["std"], 1.)

    def test_six_decimal_serialization(self):
        source = np.array([.1234565, .9876545, 150.1234567])
        expected = np.array([float("%.6f" % x) for x in source])
        np.testing.assert_array_equal(formatta_sei_decimali(source), expected)

    def test_sleep_label_mapping(self):
        self.assertEqual([FASI_SONNO[s] for s in [0, 1, 2, 3, 4, 5]], [0, 1, 1, 2, 2, 3])
        self.assertNotIn(-1, FASI_SONNO)

    def test_counter_is_lagged_and_uses_retained_epochs(self):
        rows = []
        for t, hr in [(150., 60.), (180., 65.), (240., 66.)]:
            row = {f"{group}_{measure}": 0. for group in ["me", "je", "he", "m2", "m5", "m10", "h5", "h10", "j5"]
                   for measure in ["mean", "std", "max", "sum", "range"]}
            row.update(subject_id="example", epoch_start_seconds=t, source_stage=0, target=0)
            row.update(he_mean=hr, h5_mean=60., h10_mean=60.)
            rows.append(row)
        features = calcola_variabili_modello(pd.DataFrame(rows))
        np.testing.assert_allclose(np.expm1(features.minutes_since_last_hr_jump_log1p), [0., .49998, .5], atol=1e-12)
        # Il tempo relativo mantiene il buco di 60 secondi.
        self.assertEqual(features.time_hours_from_start.iloc[2], .025)

    def test_manifest_preserves_order_without_copying_features(self):
        features = pd.DataFrame(0., index=range(3), columns=COLONNE_MODELLO)
        features["subject_id"] = ["a", "b", "a"]
        features["epoch_start_seconds"] = [30., 30., 60.]
        features["target"] = [0, 2, 1]
        features["time_hours_from_start"] = [0., 0., .008333]
        manifest = pd.DataFrame([
            ["train", 0, "a", 60.], ["train", 1, "a", 30.], ["test", 0, "b", 30.]],
            columns=["split", "reference_row", "subject_id", "epoch_start_seconds"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest.to_csv(root / "manifest.csv", index=False)
            salva_training_test(features, root / "manifest.csv", root)
            output = pd.read_csv(root / "train6_reconstructed.csv")
            self.assertEqual(output.columns.tolist(), COLONNE_MODELLO + ["target"])
            self.assertEqual(output.target.tolist(), [1, 0])
            self.assertEqual(output.time_hours_from_start.tolist(), [.008333, 0.])

    def test_manifest_rejects_participant_leakage(self):
        features = pd.DataFrame(0., index=range(2), columns=COLONNE_MODELLO)
        features["subject_id"] = ["same", "same"]
        features["epoch_start_seconds"] = [30., 60.]
        features["target"] = [0, 1]
        manifest = pd.DataFrame([
            ["train", 0, "same", 30.], ["test", 0, "same", 60.]],
            columns=["split", "reference_row", "subject_id", "epoch_start_seconds"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest.to_csv(root / "manifest.csv", index=False)
            with self.assertRaisesRegex(ValueError, "leakage"):
                salva_training_test(features, root / "manifest.csv", root)


if __name__ == "__main__":
    unittest.main()
