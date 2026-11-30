# Genome_Manager

## Wersja 0.2 · etap 4

Polska aplikacja okienkowa dla Windows i Linux. Wersja 0.2 dodaje lokalny katalog snapshotów metadanych, kontrolę paginacji, rozpoznawanie scalonych TaxID i powiązania rekordów w grupy. Przycisk **Wczytaj syntetyczny snapshot** używa wyłącznie fikcyjnych danych demonstracyjnych. Nie wykonuje połączeń z NCBI ani innymi źródłami.

Zadanie testowe trwa około 10 sekund i zapisuje postęp w SQLite. **Zatrzymaj** oraz zamknięcie okna kończą zadanie po bieżącej transakcji. Stara kolekcja utworzona przez wersję 0.1 jest rozszerzana przy pierwszym otwarciu, z zachowaniem wcześniejszych wpisów zadań.

### Uruchomienie w Windows 11

Użyj 64-bitowego Pythona 3.12. Dostępne instalacje sprawdzisz przez `py -0p`. Jeśli brakuje wersji 3.12, zainstaluj ją poleceniem `winget install -e --id Python.Python.3.12` i otwórz nowy PowerShell. W katalogu zawierającym `pyproject.toml` wykonaj:

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install .
.\.venv312\Scripts\python.exe -m genome_manager.ui
```

Na Lubuntu utwórz środowisko poleceniem `python3 -m venv .venv`, następnie użyj `.venv/bin/python -m pip install .` i `.venv/bin/python -m genome_manager.ui`. Wymagany jest Python w wersji od 3.10 do 3.13.

Wybierz folder kolekcji, np. `I:\Genome_Manager_Test\Kolekcja_01`. Wersja 0.2 może otworzyć kolekcję utworzoną już podczas testów 0.1. **Wczytaj syntetyczny snapshot** zapisuje dwa fikcyjne rekordy w dwóch stronach i łączy je w jedną grupę. Jeden rekord zawiera stary TaxID, który fixture mapuje przez dwa wpisy `merged` na aktualny TaxID. Ponowny import tego samego fixture rozpoznaje istniejący snapshot i nie dodaje duplikatów.

### Testy deweloperskie

W repozytorium, po zainstalowaniu zależności, uruchom:

```powershell
.\.venv312\Scripts\python.exe -m unittest discover -s tests -v
```

Testy używają wyłącznie fikcyjnych danych. Obejmują scalone, usunięte i nieznane TaxID, pełną i powtórzoną stronę, niezgodny kursor, brakującą stronę, sprzeczne metadane, idempotentny ponowny import oraz kontrolę członków grup w obrębie snapshotu.
