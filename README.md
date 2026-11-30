# Genome_Manager

## Wersja 0.1 · etap 3

Polska aplikacja okienkowa dla Windows i Linux. Zadanie syntetyczne przez około 10 sekund zapisuje postęp w lokalnej bazie SQLite. Przycisk **Zatrzymaj** lub zamknięcie okna kończy pracę po bieżącej transakcji.

### Uruchomienie w Windows 11

Użyj 64-bitowego Pythona 3.12. Dostępne instalacje sprawdzisz przez `py -0p`. Jeśli brakuje wersji 3.12, zainstaluj ją poleceniem `winget install -e --id Python.Python.3.12` i otwórz nowy PowerShell. W katalogu zawierającym pyproject.toml wykonaj:

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install .
.\.venv312\Scripts\python.exe -m genome_manager.ui
```

Na Lubuntu utwórz środowisko poleceniem `python3 -m venv .venv`, następnie użyj `.venv/bin/python -m pip install .` i `.venv/bin/python -m genome_manager.ui`. Wymagany jest Python w wersji od 3.10 do 3.13.

Utwórz pusty folder na dane, np. `I:\Genome_Manager_Test\Kolekcja_01`. Wybierz go w oknie programu i uruchom zadanie. Kolejne uruchomienia rozpoznają kolekcję po UUID i pliku catalog.sqlite. W czasie pracy druga instancja otrzyma komunikat o zajętej kolekcji. Po awarii procesu następne zadanie oznaczy przerwane wykonanie jako INTERRUPTED. Niekompletna inicjalizacja wymaga wyboru nowego pustego folderu.
