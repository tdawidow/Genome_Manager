# Genome Manager 0.4.1 — Windows 11 x64 portable

Paczka zawiera Genome Manager 0.4.1 przygotowany dla 64-bitowego Windows 11. Nie wymaga osobnej instalacji Pythona.

## Uruchamianie

1. Rozpakuj całe archiwum do wybranego katalogu, np. `I:\Genome_Manager_Test`.
2. Otwórz folder `Genome_Manager_Portable`.
3. Uruchom `Genome_Manager.exe`.

Przykładowa pełna ścieżka:

```text
I:\Genome_Manager_Test\Genome_Manager_Portable\Genome_Manager.exe
```

Folder `_internal` zawiera biblioteki potrzebne programowi i musi pozostać obok pliku EXE. Można przenosić cały folder `Genome_Manager_Portable` do innego katalogu.

## Zakres tej wersji

Program otwiera zmaksymalizowane, responsywne okno główne. Aktywna jest grupa **Wirusy**. **Bakterie**, **Grzyby** i **Human Reference** są pozycjami poglądowymi. **Archeony**, **Protisty** i **Wektory** należą do przyszłego rozszerzenia Extended. Przycisk **Zamknij Program** zamyka aplikację.

Pozostałe przyciski i pola operacji pozostają nieaktywne. Ta wersja nie pobiera ani nie zapisuje danych i nie wymaga wskazywania katalogu kolekcji.

Import FASTA z wersji 0.3 pozostaje w kodzie źródłowym jako oddzielny, niepodłączony moduł. Będzie przenoszony po zatwierdzeniu wyglądu okna głównego.
