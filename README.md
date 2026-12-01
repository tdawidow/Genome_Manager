# Genome Manager

## Wersja 0.4 · okno główne

Genome Manager to osobna aplikacja do budowy i obsługi biblioteki genomów WGS. Będzie wymieniać dane z Kombajnem WGS jako odrębny pakiet z manifestem, tak aby nie ingerować w moduł analizy bioinformatycznej.

Wersja 0.4 zawiera responsywne, jasne okno główne, które uruchamia się zmaksymalizowane. Aktywna jest grupa **Wirusy**. Pozycje **Bakterie**, **Grzyby** i **Human Reference** są widoczne poglądowo, ale nie można ich wybrać. **Archeony**, **Protisty** i **Wektory** są pokazane jako przyszłe rozszerzenie Extended.

To jest obecnie makieta interfejsu. Przyciski pobierania, weryfikacji, inwentaryzacji, raportów i pozostałe działania są nieaktywne. Aplikacja nie pobiera ani nie zapisuje danych.

Dotychczasowy kod importu FASTA, FASTA.GZ i ZIP z wersji 0.3 pozostaje w pakiecie źródłowym jako moduł `genome_manager.ui`. Nowe okno główne go jeszcze nie uruchamia; przeniesienie wcześniejszych funkcji nastąpi po sprawdzeniu okna.

### Uruchomienie w Windows 11

Użyj 64-bitowego Pythona 3.12. W katalogu projektu zawierającym `pyproject.toml` wykonaj:

```powershell
py -3.12 -m venv .venv312
.\\.venv312\\Scripts\\python.exe -m pip install --upgrade .
.\\.venv312\\Scripts\\python.exe -m genome_manager.shell
```

Aby jawnie uruchomić poprzedni interfejs importu FASTA ze źródeł, wykonaj:

```powershell
.\\.venv312\\Scripts\\python.exe -m genome_manager.ui
```

### Uruchomienie w Lubuntu

Utwórz środowisko poleceniem `python3 -m venv .venv`, następnie wykonaj:

```bash
.venv/bin/python -m pip install --upgrade .
.venv/bin/python -m genome_manager.shell
```

Wymagany jest Python od 3.10 do 3.13.
