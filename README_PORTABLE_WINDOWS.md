# Genome Manager 0.3 — Windows 11 portable x64

Ta paczka zawiera aplikację Genome Manager 0.3 przygotowaną dla 64-bitowego Windows 11. Nie wymaga osobnej instalacji Pythona.

## Uruchamianie

1. Rozpakuj archiwum do wybranego katalogu. Archiwum tworzy folder Genome_Manager_Portable.
2. Pozostaw plik Genome_Manager.exe razem z folderem _internal.
3. Uruchom Genome_Manager.exe.
4. W oknie aplikacji wskaż istniejący folder kolekcji albo pusty folder przeznaczony na nową kolekcję.

Przykład: jeśli rozpakujesz paczkę do I:\\Genome_Manager_Test, aplikacja będzie w I:\\Genome_Manager_Test\\Genome_Manager_Portable\\Genome_Manager.exe. Kolekcję wybierz osobno, np. I:\\Genome_Manager_Test\\Kolekcja_01.

Folder _internal zawiera biblioteki potrzebne programowi i musi pozostać obok pliku EXE. Można przenieść cały folder Genome_Manager_Portable w inne miejsce.

## Dane kolekcji

Program zapisuje dane w wybranym folderze kolekcji, w tym w bazie catalog.sqlite oraz podfolderze genomes. Oryginalne pliki wskazane do importu nie są modyfikowane. Nie wybieraj folderu Genome_Manager_Portable jako nowej kolekcji.

## Wersja

Genome Manager 0.3.0, Python 3.12 x64, Windows x64. Archiwum zawiera aplikację i wymagane biblioteki Qt oraz Pythona.
