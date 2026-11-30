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
from crea_tabelle import COLONNE_MODELLO, dividi_training_test, salva_training_test, calcola_variabili_modello, calcola_statistiche_persona, calcola_variazioni_movimento, calcola_statistiche, seleziona_intervallo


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

    def tabella_per_split(self):
        tabella = pd.DataFrame(0., index=range(60), columns=COLONNE_MODELLO)
        tabella[COLONNE_MODELLO[0]] = np.arange(60, dtype=float)
        tabella["subject_id"] = [str(i // 5) for i in range(60)]
        tabella["epoch_start_seconds"] = [(i % 5) * 30 for i in range(60)]
        tabella["target"] = [i % 4 for i in range(60)]
        return tabella

    def test_split_separa_persone_e_conserva_tutte_le_righe(self):
        tabella = self.tabella_per_split()
        train, test = dividi_training_test(tabella, .6, seed=1)
        self.assertFalse(set(train.subject_id) & set(test.subject_id))
        self.assertEqual(len(train) + len(test), len(tabella))
        self.assertLessEqual(abs(len(train) / len(tabella) - .6), 5 / len(tabella))
        self.assertEqual(set(pd.concat([train, test])[COLONNE_MODELLO[0]]), set(range(60)))
        ripetuti = dividi_training_test(tabella, .6, seed=1)
        pd.testing.assert_frame_equal(train, ripetuti[0])
        pd.testing.assert_frame_equal(test, ripetuti[1])

    def test_seed_diversi_cambiano_la_selezione(self):
        tabella = self.tabella_per_split()
        primo, _ = dividi_training_test(tabella, .6, seed=1)
        secondo, _ = dividi_training_test(tabella, .6, seed=2)
        self.assertNotEqual(set(primo.subject_id), set(secondo.subject_id))

    def test_split_rifiuta_quote_errate_e_identificativi_duplicati(self):
        tabella = self.tabella_per_split()
        for quota in [0, 1, -1, float("nan")]:
            with self.assertRaises(ValueError):
                dividi_training_test(tabella, quota)
        with self.assertRaisesRegex(ValueError, "duplicati"):
            dividi_training_test(pd.concat([tabella, tabella.iloc[[0]]]), .6)
        with self.assertRaisesRegex(ValueError, "due persone"):
            dividi_training_test(tabella[tabella.subject_id == "0"], .6)

    def test_split_rifiuta_variabili_identiche_tra_i_due_insiemi(self):
        tabella = self.tabella_per_split().iloc[[0, 5]].copy()
        tabella.loc[:, COLONNE_MODELLO] = 0.
        with self.assertRaisesRegex(ValueError, "identiche"):
            dividi_training_test(tabella, .5)

    def test_esportazione_salva_la_provenienza_nell_ordine_del_csv(self):
        tabella = self.tabella_per_split()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            salva_training_test(tabella, root, .6, seed=4)
            righe = pd.read_csv(root / "suddivisione.csv", dtype={"subject_id": str})
            for split in ["train", "test"]:
                output = pd.read_csv(root / f"{split}.csv", float_precision="round_trip")
                selezione = righe[righe.split == split]
                self.assertEqual(selezione.riga_csv.tolist(), list(range(len(output))))
                sorgenti = tabella.set_index(["subject_id", "epoch_start_seconds"])
                chiavi = list(zip(selezione.subject_id, selezione.epoch_start_seconds))
                attesi = sorgenti.loc[chiavi, COLONNE_MODELLO + ["target"]].reset_index(drop=True)
                pd.testing.assert_frame_equal(output, attesi)


if __name__ == "__main__":
    unittest.main()
