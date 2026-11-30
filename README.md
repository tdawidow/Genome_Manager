# Genome_Manager

## Wersja 0.3 · etap 5

Polska aplikacja okienkowa dla Windows i Linux do prowadzenia lokalnej kolekcji genomów. Wersja 0.3 dodaje import plików FASTA, FASTA.GZ i archiwów ZIP z plikami FASTA. Waliduje sekwencje, sprawdza sumy SHA-256 i zapisuje oryginalne pliki w magazynie pod ścieżką wyliczoną z ich zawartości. Powtórny import identycznego pliku jest rozpoznawany.

Import ZIP nie rozpakowuje elementów według ścieżek z archiwum. Nazwy bezpiecznych elementów są zachowane jako informacja o źródle. Błędne pliki lub elementy są zgłaszane, a poprawne elementy z tego samego archiwum mogą zostać zaimportowane. Limity zabezpieczające wynoszą 20 GiB na plik FASTA, 100 GiB na archiwum i 100 GiB po rozpakowaniu FASTA.GZ. Pojedynczy FASTA może zawierać najwyżej 2 miliony rekordów. Aplikacja odrzuca m.in. nieprawidłowe ścieżki ZIP, powtórzone identyfikatory sekwencji, niepoprawne znaki i błędny CRC GZIP.

Zapis używa pliku tymczasowego oraz trwałego zamiaru publikacji. Po awarii aplikacja przy następnym otwarciu kolekcji dokańcza przerwany zapis albo wskazuje, że potrzebna jest naprawa. Aktualizacja schematu kolekcji z wersji 0.2 do 0.3 zachowuje wcześniejsze snapshoty i zadania.

Przyciski **Wczytaj syntetyczny snapshot** i **Uruchom zadanie testowe** pozostają narzędziami demonstracyjnymi z wcześniejszego etapu. Snapshot używa fikcyjnych danych i nie łączy się z NCBI ani innymi źródłami.

### Uruchomienie w Windows 11

Użyj 64-bitowego Pythona 3.12. Dostępne instalacje sprawdzisz przez `py -0p`. Jeśli brakuje wersji 3.12, zainstaluj ją poleceniem `winget install -e --id Python.Python.3.12` i otwórz nowy PowerShell. Rozpakuj projekt, przejdź do katalogu zawierającego `pyproject.toml` i wykonaj:

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install --upgrade .
.\.venv312\Scripts\python.exe -m genome_manager.ui
```

Na Lubuntu utwórz środowisko poleceniem `python3 -m venv .venv`, następnie użyj `.venv/bin/python -m pip install --upgrade .` i `.venv/bin/python -m genome_manager.ui`. Wymagany jest Python od 3.10 do 3.13.

Po uruchomieniu wybierz folder kolekcji, np. `I:\Genome_Manager_Test\Kolekcja_01`. Wybierz **Importuj FASTA / ZIP** i wskaż pliki. Program zapisze poprawne pliki w podfolderach `genomes`, a ich sumy i metadane importu w `catalog.sqlite`. Oryginalne pliki wybrane do importu nie są modyfikowane.

### Testy deweloperskie

W repozytorium, po zainstalowaniu zależności, uruchom:

```powershell
.\.venv312\Scripts\python.exe -m unittest discover -s tests -v
```

Testy używają fikcyjnych danych i lokalnych plików tymczasowych. Obejmują migrację schematu, snapshoty, walidację FASTA/GZIP/ZIP, wykrywanie powtórnego importu oraz odzyskiwanie zapisu przerwanego przed i po przeniesieniu pliku do magazynu.
