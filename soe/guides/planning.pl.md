# Planowanie: Atlas, build i pliki .build

## Drzewka Atlasu
Zakładka **Atlas** (dział W grze) ma główne drzewko, drzewka Breach, Delirium, Ritual, Expedition, Abyss i Świątyni
oraz drzewka Genesis.

- Najedź na węzeł, żeby zobaczyć efekt i liczbę punktów potrzebnych, żeby do niego dojść. Kliknij, żeby wziąć
  najkrótszą drogę.
- Kliknij wzięty węzeł, żeby go oddać. Czerwony kolor pokazuje, co zniknie razem z nim.
- Szukaj po nazwie albo efekcie, np. `rarity`. Panel obok sumuje efekty.
- Zapisz plan albo skopiuj jego kod i wyślij znajomemu.

Dane gry nie mówią, ile masz punktów, więc planer ich nie ogranicza. Przy kilku węzłach Genesis brakuje opisu.

## Build Planner w grze
W panelu buildu kliknij **Do gry (.build)**. Plik trafi do folderu `BuildPlanner` gry i pojawi się w niej jako
wskazówki: pasywki, gemy z supportami i notatki o itemach. Gra tylko je pokazuje, niczego nie wybiera za Ciebie.
Istniejący plik nigdy nie jest nadpisywany. Po zapisie toolkit wypisze, czego plik nie mógł zawierać (np. meta
gemów). To format oznaczony przez GGG jako eksperymentalny, więc po patchu może się zmienić.

**Otwórz plik .build…** robi odwrotnie: wczytuje cudzy plik jako build. Nie ma w nim itemów, więc DPS i obrona są
bez ekwipunku.

## Build od zera
**Zmień build** → wybierz klasę, ascendancy i poziom → **Nowy build**. Zastąpi to wczytany build, więc najpierw
skopiuj jego kod przyciskiem **Kod PoB**. Zakładka **Klasy** pokazuje pasywki każdej ascendancy.
