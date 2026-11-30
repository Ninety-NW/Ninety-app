NINETY - ELABORAZIONE DATI DEL SONNO

ORDINE DEI TRE SCRIPT
1. pulisci_dati.py: grezzi -> campioni puliti.
2. crea_intervalli.py: campioni puliti -> intervalli da 30 secondi allineati.
3. crea_tabelle.py: campioni e intervalli -> statistiche, 25 variabili e tabella unica.

Tutti i percorsi predefiniti dipendono dalla posizione degli script,
non dalla cartella da cui viene eseguito il comando.

CARTELLE DI USCITA (dentro elaborazione dati/dati)
- puliti/: un file .npz per persona, con movimento, battito e fasi del sonno.
  NPZ e un formato NumPy che conserva i numeri senza perdere precisione.
- intervalli_30s/: un CSV per persona con tempi, indici dei campioni ed etichette.
  Non contiene medie, deviazioni standard o altri indici statistici.
- tabelle/: training, test e tabella completa con persona e tempo.
- extracted/: dati grezzi scaricati, che non vengono modificati.

I CSV originali train6.csv e test6.csv sono in elaborazione dati/dataset finale/,
accanto a script py/ e dati/, e restano tracciati da Git.

ESECUZIONE (dalla radice Ninety-app)
python -m pip install -r "elaborazione dati/script py/requirements.txt"
python "elaborazione dati/script py/pulisci_dati.py"
python "elaborazione dati/script py/crea_intervalli.py"
python "elaborazione dati/script py/crea_tabelle.py"

Il primo script cerca automaticamente il dataset dentro dati/extracted/.
Per indicarlo manualmente: --raw-dir "CARTELLA_GREZZI".
La cartella dei grezzi deve contenere motion/, heart_rate/ e labels/.
Ogni script accetta --output-dir per cambiare la destinazione.
Il secondo e il terzo accettano --input-dir per cambiare gli ingressi.
Il terzo legge anche i campioni puliti, indicabili con --clean-dir.
Se si cambiano le cartelle, indicare l'uscita del passaggio precedente.

PASSAGGIO 1: PULIZIA
Legge i file di ciascuna persona, scarta valori non finiti e tempi negativi,
formatta i numeri a sei decimali, ordina e rimuove i tempi duplicati.
Scarta il primo campione non negativo di ogni sensore, come nei CSV di riferimento.
Non azzera separatamente i tempi dei sensori: il loro allineamento resta intatto.
Conserva le annotazioni del sonno insieme ai campioni puliti.

PASSAGGIO 2: INTERVALLI ALLINEATI
Crea una riga ogni 30 secondi da zero fino alla fine della registrazione.
Ogni riga contiene il tempo, l'etichetta e gli indici iniziale/finale dei campioni
di movimento e battito da leggere nel file pulito. Gli indici finali sono esclusi.
I campioni restano nei file puliti: nessuna media viene calcolata qui.
Movimento, battito ed etichette condividono le stesse righe della stessa persona,
anche se il numero di campioni dentro ogni intervallo puo essere diverso.
Le persone possono avere numeri di righe diversi: non si forza la stessa durata.
La colonna valido segnala gli intervalli utilizzabili. L'intervallo iniziale a
zero, le fasi ignote e gli intervalli privi di un sensore sono mantenuti nell'indice
ma esclusi dalla tabella finale, come nei CSV di riferimento.

PASSAGGIO 3: STATISTICHE E TABELLA UNICA
Legge gli indici e i campioni puliti, verificando che corrispondano.
Combina i tre assi: abs(sqrt(x*x + y*y + z*z) - 1).
Calcola le statistiche dei 30 secondi correnti e dei minuti precedenti:
movimento nei 2, 5 e 10 minuti precedenti, battito nei 5 e 10.
Le finestre storiche escludono l'intervallo corrente.
Calcola media, deviazione standard di popolazione, massimo, somma e range.
Le variazioni del movimento usano solo campioni interni alla finestra.
Storico vuoto: movimento a zero; battito con media dell'ultimo campione precedente.
Fasi del sonno: Wake=0, N1/N2=1, N3/N4=2, REM=3; stadi ignoti scartati.
Costruisce le 25 variabili con log1p, differenze e rapporti (epsilon 1e-6).
Le statistiche sono temporanee in memoria: non si salvano CSV statistici per persona.
L'uscita e direttamente la tabella unica con tutte le persone e le 25 colonne,
poi vengono selezionati training e test.
Il tempo relativo del modello parte dalla prima riga valida di ogni persona.
Dopo un salto del battito >=5 bpm, il contatore avanza per righe valide di 30 secondi:
in presenza di buchi non coincide sempre con il vero tempo trascorso.
Il salto aggiorna il contatore dopo la riga corrente.
I nomi delle colonne restano in inglese per compatibilita con il modello.

DIVISIONE CASUALE DI TRAINING E TEST
Ogni esecuzione estrae di nuovo le persone e mescola le righe dei due CSV.
La quota training predefinita e 12527 / 21357, circa 58.66%; test circa 41.34%.
Il rapporto proviene dal numero di righe dei CSV originali.
Le persone vengono tenute intere: il rapporto effettivo delle righe puo variare
leggermente, perche le registrazioni non hanno tutte la stessa durata.
Si provano 100 gruppi casuali, scegliendo quello col rapporto piu vicino;
la scelta usa solo i conteggi delle righe, non le prestazioni del modello.
Non si scartano righe per imporre una durata uguale o limitare una classe:
si usano tutte le 25.497 epoche valide disponibili.
Nessuna persona e nessun intervallo possono appartenere a entrambi gli insiemi.
Il codice controlla anche che non esistano vettori di variabili identici tra i due.
Per cambiare rapporto: --train-ratio 0.7 (70% training, 30% test).
Senza --seed l'estrazione e nuova. --seed 42 permette di ripeterla per una verifica.
Per generare solo le variabili, senza creare training e test: --no-splits.
Il terzo script non legge i CSV originali per selezionare o calcolare i dati.

OUTPUT FINALI (dati/tabelle/)
- train.csv: training casuale, 25 variabili + target.
- test.csv: test casuale, 25 variabili + target.
- all_features_with_provenance.csv: tutte le epoche valide con persona e tempo.
- suddivisione.csv: split, posizione nel CSV, persona e tempo di ogni riga.
  E un resoconto dell'estrazione appena fatta, non un ingresso del programma.

VERIFICHE FACOLTATIVE
Gli strumenti in verifiche/ non sono necessari per produrre i dati.
python -m unittest discover -s "elaborazione dati/script py/verifiche" -p test_pipeline.py -v
python "elaborazione dati/script py/verifiche/compare_reference.py" --features "elaborazione dati/dati/tabelle/all_features_with_provenance.csv" --reference-dir "elaborazione dati/dataset finale" --output-dir "elaborazione dati/dati/tabelle"

VERIFICA DEI TRE PASSAGGI
Verifica su 31 persone: 31 NPZ puliti e 31 CSV con gli intervalli allineati.
Le 25.497 epoche mantengono le stesse variabili dell'elaborazione verificata.
La divisione casuale conserva ogni epoca una sola volta e separa le persone.
La selezione dei due insiemi cambia, quindi non coincide con i vecchi train6/test6.
Quattordici test automatici controllano calcoli, allineamento e divisione casuale.

FONTE
Sleep-Accel 1.0.0, Olivia Walch (2019), University of Michigan, 31 partecipanti.
https://physionet.org/content/sleep-accel/1.0.0/
DOI: https://doi.org/10.13026/hmhs-py35
Licenza: Open Data Commons Attribution v1.0; licenza e checksum nei grezzi.
La cartella dati/ e esclusa da Git; dataset finale/ conserva i due CSV originali.
