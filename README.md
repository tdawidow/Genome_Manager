# Genome_Manager

## Wersja 0.1 · etap 3

Polska aplikacja okienkowa dla Windows i Linux. Zadanie syntetyczne przez około 10 sekund zapisuje postęp w lokalnej bazie SQLite. Przycisk **Zatrzymaj** lub zamknięcie okna kończy pracę po bieżącej transakcji.

### Uruchomienie w Windows 11

W PowerShell, w katalogu pobranego projektu, wykonaj:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m genome_manager.ui
```

Na Lubuntu utwórz środowisko poleceniem `python3 -m venv .venv`, następnie użyj `.venv/bin/python -m pip install .` i `.venv/bin/python -m genome_manager.ui`. Wymagany jest Python 3.10 lub nowszy zgodny z podaną wersją Qt.

Wybierz pusty lokalny folder testowy, np. `I:\Genome_Manager_Test\`, i uruchom zadanie. Kolejne uruchomienia rozpoznają kolekcję po UUID i pliku catalog.sqlite. W czasie pracy druga instancja otrzyma komunikat o zajętej kolekcji. Po awarii procesu następne zadanie oznaczy przerwane wykonanie jako INTERRUPTED. Niekompletna inicjalizacja wymaga wyboru nowego pustego folderu.
