NINETY - RICOSTRUZIONE DELLA PREPARAZIONE DATI

Questi script sono stati scritti il 29 novembre 2026 per ricostruire la
lavorazione di Ninety. Non sono gli script originali perduti.

FONTE
Sleep-Accel, versione 1.0.0, Olivia Walch (2019), University of Michigan.
31 partecipanti: accelerazione Apple Watch, frequenza cardiaca e fasi PSG.
https://physionet.org/content/sleep-accel/1.0.0/
DOI: https://doi.org/10.13026/hmhs-py35
I dati restano soggetti alla Open Data Commons Attribution License v1.0.
La licenza e i checksum originali sono nella cartella del dataset scaricato.

FILE
- build_dataset.py: calcola le 25 variabili partendo esclusivamente dai grezzi.
- historical_rows.csv: identita e ordine delle righe dei CSV storici.
- compare_reference.py: confronto numerico indipendente con train6/test6.
- test_pipeline.py: test dei confini temporali, jerk, etichette e contatore.
- requirements.txt: dipendenze Python (NumPy e pandas).

LAVORAZIONE
1. Lettura dei file di movimento, battito e annotazioni.
2. Esclusione dei tempi negativi e dei valori non finiti, ordinamento e
   deduplicazione dei timestamp; serializzazione numerica a sei decimali.
3. Omissione della prima osservazione non negativa di ciascun sensore:
   comportamento ricostruito per corrispondere ai CSV esistenti.
4. Movimento: abs(sqrt(x*x + y*y + z*z) - 1).
5. Epoche da 30 secondi (esclusa l'epoca a tempo zero) e finestre storiche
   di 120, 300 e 600 secondi.
   Le finestre storiche terminano prima dell'epoca corrente.
6. Statistiche dei campioni grezzi: media, deviazione standard di popolazione,
   massimo, somma e intervallo. Jerk: abs(diff(movimento))/diff(tempo),
   ricalcolato separatamente dentro ciascuna finestra.
7. Etichette: Wake=0; N1/N2=1; N3/N4=2; REM=3. Scartati gli stadi ignoti.
8. Trasformazioni log1p, differenze, rapporti e 25 colonne nell'ordine storico.
9. Applicazione del manifesto per ricostruire train e test nello stesso ordine.

DETTAGLI DI COMPATIBILITA STORICA
- La formattazione %.6f e np.round non sono equivalenti nei casi a meta:
  si usa esplicitamente la prima, verificata sui CSV storici.
- Epoche senza campioni correnti di movimento o battito sono scartate.
- Una finestra di movimento vuota ha statistiche nulle; una finestra
  cardiaca vuota usa l'ultimo battito precedente come media e variabilita zero.
- Nei rapporti e presente un epsilon di 1e-6.
- Un salto cardiaco e una differenza tra medie di epoche consecutive >=5 bpm.
  L'evento aggiorna il contatore dopo avere prodotto la riga corrente.
- Il contatore storico avanza per righe trattenute (30 secondi ciascuna),
  anche quando tra le righe esistono intervalli scartati: non rappresenta
  sempre il vero tempo fisico. Questo comportamento viene preservato per
  compatibilita, non proposto come nuova scelta scientifica.

SCELTA DI TRAIN E TEST
Il codice originale di campionamento e il suo seed casuale non sono recuperati.
historical_rows.csv e stato ricostruito confrontando le tabelle esistenti con
le variabili calcolate dai grezzi. Contiene solo split, posizione della riga,
partecipante e tempo dell'epoca: NON contiene valori delle 25 variabili.
La generazione non legge train6.csv o test6.csv e non ne copia i valori.
Il manifesto riproduce la selezione storica, inclusa la classe leggera
limitata a 5.000 righe nel training. I partecipanti di train e test sono disgiunti.

ESECUZIONE (dalla radice Ninety-app)
python -m pip install -r python/sleep_pipeline/requirements.txt

python python/sleep_pipeline/build_dataset.py --raw-dir "PERCORSO_GREZZI" --output-dir "CARTELLA_RISULTATI"

PERCORSO_GREZZI deve contenere direttamente heart_rate/, motion/, labels/.
I risultati vengono salvati separatamente; i CSV originali non sono modificati.
La prima esecuzione richiede alcuni minuti e circa qualche centinaio di MB
di memoria. --reuse-cache accelera le successive esecuzioni solo quando
codice e metadati dei file di ingresso coincidono con quelli della cache.
Per limitare i partecipanti: --subjects ID1 ID2 --no-splits.

CONFRONTO CON LE TABELLE ORIGINALI
python python/sleep_pipeline/compare_reference.py --features "CARTELLA_RISULTATI/all_features_with_provenance.csv" --reference-dir dataset --output-dir "CARTELLA_RISULTATI"

Genera riepilogo JSON, errori per colonna, differenze per riga e provenienza.
Tolleranza predefinita: 1e-7 assoluta, senza tolleranza relativa.
Il confronto non pretende uguaglianza byte-per-byte della formattazione CSV.

TEST
python -m unittest discover -s python/sleep_pipeline -p test_pipeline.py -v

OUTPUT PRINCIPALI
- train6_reconstructed.csv: 25 variabili + target.
- test6_reconstructed.csv: 25 variabili + target.
- all_features_with_provenance.csv: tutte le epoche e relativa provenienza.
- build_metadata.json: parametri, partecipanti, classi e hash del manifesto.

VERIFICA ESEGUITA IL 29 NOVEMBRE 2026
Ricostruzione completa dai grezzi, senza riuso della cache:
- Training: 12.527 righe; test: 8.830 righe; 25 variabili per riga.
- Ordine delle righe e target coincidenti con train6.csv e test6.csv.
- Errore assoluto massimo sulle variabili: 8.881784197001252e-16.
- Nessun partecipante condiviso tra training e test; 9 test automatici passati.
Output e rapporti di questa esecuzione:
C:/Users/gabri/Documents/GitHub/Ninety/sleep-accel-recovery/verified_rebuild/

Una corrispondenza numerica documenta la ricostruzione dei dati, non prova
chi abbia scritto gli script originali o la validita clinica del modello.
