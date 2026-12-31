# rip-tidal

Kompletny przewodnik instalacji **streamrip** do pobierania muzyki z Tidal na Windows — ze wszystkimi problemami, które po drodze napotkaliśmy. Od 18.09.2026 także **spotDL** do linków Spotify (sekcja na końcu).

---

## Stack

- Python 3.12
- [streamrip](https://github.com/nathom/streamrip) 2.1.0
- [tidalapi](https://github.com/tamland/python-tidal) — do autoryzacji
- [spotDL](https://github.com/spotDL/spotify-downloader) 4.5.2 — linki Spotify (dźwięk z YouTube Music)

---

## Historia zmagań

### 1. Pierwsze podejście — tidal-dl

Zaczęliśmy od `tidal-dl` (2022.10.31.1). Instalacja poszła gładko, ale logowanie przez device flow kończyło się błędem:

```
[ERR] Login failed. Expecting value: line 1 column 1 (char 0)
```

Przyczyna: Tidal zmienił API od 2022 roku. Stare klucze API w tidal-dl są zablokowane — endpoint `https://auth.tidal.com/v1/oauth2/token` zwraca 403 z pustym body zamiast JSON.

### 2. Python 3.14 — za nowy

Próba instalacji `streamrip` na Pythonie 3.14 (najnowszym dostępnym) zakończyła się:

```
RuntimeWarning: Pillow 10.4.0 does not support Python 3.14
RequiredDependencyException: zlib
```

Rozwiązanie: zainstalować Python 3.12 obok 3.14 i używać launchera `py -3.12`.

### 3. streamrip — problem z PATH

Po instalacji przez `py -3.12 -m pip install streamrip` plik `rip.exe` wylądował w:

```
C:\Users\banam\AppData\Local\Programs\Python\Python312\Scripts
```

…który nie był w PATH. Trzeba go dodać ręcznie przez Environment Variables.

### 4. Autoryzacja Tidal — 403 na token refresh

streamrip ma własne klucze API (client_id/client_secret zakodowane w base64). Tidal blokuje te kredencjale — każda próba odświeżenia tokena kończyła się:

```
ContentTypeError: 403, message='Attempt to decode JSON with unexpected mimetype: text/html',
url='https://auth.tidal.com/v1/oauth2/token'
```

### 5. Rozwiązanie — tidalapi do autoryzacji

`tidalapi` używa innych, działających kredencjali. Autoryzacja:

```python
import tidalapi
session = tidalapi.Session()
session.login_oauth_simple()
# → otwiera link w przeglądarce, czeka na potwierdzenie

print(session.access_token)
print(session.refresh_token)
print(session.user.id)
print(session.country_code)
```

Tokeny wklejamy ręcznie do `config.toml` streamrip.

### 6. Patch #1 — podmiana CLIENT_ID w streamrip

streamrip nie mógł odświeżać tokenu bo używał własnych zablokowanych kredencjali. Patch w `tidal.py`:

```python
# Przed:
CLIENT_ID = base64.b64decode("elU0WEhWVmtjMnREUG80dA==").decode("iso-8859-1")
CLIENT_SECRET = base64.b64decode("VkpLaERGcUpQcXZzUFZOQlY2dWtYVEptd2x2YnR0UDd3bE1scmM3MnNlND0=").decode("iso-8859-1")

# Po (kredencjale z tidalapi):
CLIENT_ID = base64.b64decode(
    base64.b64decode(b"WmxneVNuaGtiVzUw")
    + base64.b64decode(b"V2xkTE1HbDRWQT09")
).decode("utf-8")
CLIENT_SECRET = base64.b64decode(
    base64.b64decode(b"TVU1dU9VRm1SRUZxZUhKblNrWktZa3RPVjB4bFFY")
    + base64.b64decode(b"bExSMVpIYlVsT2RWaFFVRXhJVmxoQmRuaEJaejA9")
).decode("utf-8")
```

### 7. Patch #2 — lyrics crashują download

streamrip próbuje pobrać teksty piosenek z `https://listen.tidal.com/v1/tracks/{id}/lyrics`. Endpoint zwraca 401. Kod łapał tylko `TypeError`, więc 401 propagował się w górę i crashował cały download tracka.

Patch w `tidal.py`:

```python
# Przed:
except TypeError as e:
    logger.warning(f"Failed to get lyrics for {item_id}: {e}")

# Po:
except Exception as e:
    logger.warning(f"Failed to get lyrics for {item_id}: {e}")
```

---

## Instalacja aktualna — laptop `Miko`, 29.08.2026

Wersja odtworzona od zera na nowym laptopie. Różni się od pierwotnej trzema rzeczami:
**Python 3.13 wystarczy** (3.12 nie jest potrzebny), **wszystko siedzi w venv projektu**
zamiast w globalnym Pythonie, a **patche nakłada skrypt**, nie ręczna edycja.

Powód venv: streamrip przypina `Pillow 10.4.0`, co przy instalacji globalnej cofa Pillow
i wywala `pdfplumber` używany w innych projektach IOMJB.

```cmd
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install streamrip tidalapi spotdl
.venv\Scripts\python.exe patch.py
.venv\Scripts\python.exe -m spotdl --download-deno
.venv\Scripts\rip.exe config path
.venv\Scripts\python.exe zaloguj.py
```

| plik | co robi |
|---|---|
| `patch.py` | nakłada oba patche na `streamrip\client\tidal.py`; idempotentny — puszczasz po każdej aktualizacji streamripa. CLIENT_ID/SECRET bierze dynamicznie z tidalapi |
| `zaloguj.py` | OAuth przez tidalapi i zapis tokenów prosto do `%APPDATA%\streamrip\config.toml` — koniec ręcznego przeklejania |
| `rip.cmd` | streamrip z venv, bez ruszania globalnego PATH-a: `rip.cmd url <link>` |
| `na-mp3.py` | konwersja pobranego albumu na MP3 320 z tagami i okładką, po udanej kasuje m4a (wymaga ffmpeg: `winget install Gyan.FFmpeg`) |
| `spot.py` / `spot.cmd` | linki Spotify na MP3 320: najpierw Tidal, braki z YouTube — `spot.cmd <link> [<link>...]`; szczegóły w sekcji *Spotify* na końcu |

### Czego się nauczyliśmy 29.08.2026

- **FLAC nie wchodzi na tym koncie.** Odpytanie API o jakości 3, 2 i 1 zwraca za każdym razem
  strumień `m4a` — sufitem jest AAC LC 320 kbps. To poziom subskrypcji/kluczy, nie konfiguracji.
  `[16B-44100kHz]` w nazwie katalogu to metadana albumu, nie tego, co przyszło.
- **Patch #2 zarabia na siebie przy każdym albumie** — 10 ostrzeżeń „lyrics 401" na album,
  zero przerwanych tracków.
- **Token z `zaloguj.py` żyje kilka godzin**, nie tydzień jak pisaliśmy pierwotnie; dalej odnawia
  się sam przez `refresh_token` (po to jest patch #1). Ręczne logowanie dopiero przy 401.

### Czego się nauczyliśmy 04.10.2026

- **Playlista na pendrive:** Miko trzyma sety w `D:\BABLIN2026\<nazwa playlisty>` (pendrive FAT32,
  15 GB, zwykle mało wolnego miejsca). Kolejność: `rip url` → `na-mp3.py` → kopia katalogu `[MP3]`
  na pendrive pod nazwą playlisty bez sufiksu. Streamrip nie pisze bezpośrednio na pendrive.
- **Rozmiar playlisty przed ripem** — tidalapi z tokenami z `config.toml`
  (`session.load_oauth_session(...)`, `session.playlist(uuid)` → `num_tracks`, `duration`). AAC 320
  to ok. 2,4 MB/min, MP3 320 tyle samo.
- **„Failed to get manifest … Retrying with lower quality"** nie musi oznaczać gorszego pliku — w
  `_set 717` po tym ostrzeżeniu wszystkie 7 plików miało 320 kbps (ffprobe). Sprawdzaj bitrate,
  zanim uznasz, że utwór przyszedł w gorszej jakości.

---

## Instalacja pierwotna (laptop `banam`, 16.05.2026) — instalacja globalna

Zostaje jako zapis drogi; na nowym laptopie używamy wersji wyżej.

### Wymagania

- Windows 10/11
- Python 3.12: https://www.python.org/downloads/release/python-3129/ → `Windows installer (64-bit)`
  - Podczas instalacji: zaznacz **"Add python.exe to PATH"**

### 1. Instalacja streamrip

```cmd
py -3.12 -m pip install streamrip tidalapi
```

### 2. Dodaj Scripts do PATH

Dodaj do zmiennych środowiskowych użytkownika (Environment Variables → User variables → Path → New):

```
C:\Users\<twoja_nazwa>\AppData\Local\Programs\Python\Python312\Scripts
```

### 3. Zastosuj patche

W pliku `C:\Users\<twoja_nazwa>\AppData\Local\Programs\Python\Python312\Lib\site-packages\streamrip\client\tidal.py`:

**Patch 1** — zamień CLIENT_ID i CLIENT_SECRET (linie ~21-24) na wersję z tidalapi (patrz wyżej).

**Patch 2** — zamień `except TypeError` na `except Exception` przy fetchowaniu lyrics.

### 4. Zaloguj się do Tidal przez tidalapi

```cmd
py -3.12
```

```python
import tidalapi
session = tidalapi.Session()
session.login_oauth_simple()
# Otwórz link z terminala w przeglądarce i zatwierdź
print(session.access_token)
print(session.refresh_token)
print(session.user.id)
print(session.country_code)
```

### 5. Uzupełnij config streamrip

Otwórz `C:\Users\<twoja_nazwa>\AppData\Roaming\streamrip\config.toml` i w sekcji `[tidal]` wklej:

```toml
user_id = "<user.id>"
country_code = "<country_code>"
access_token = "<access_token>"
refresh_token = "<refresh_token>"
token_expiry = "<unix_timestamp_wygaśnięcia>"  # np. 1778956156
```

### 6. Pobieranie

```cmd
rip.exe url <link_tidal>
```

Przykład:
```cmd
rip.exe url https://tidal.com/playlist/8ed34e24-3753-4dfd-882b-5c17edfd5e7a
```

Pliki lądują w `C:\Users\<twoja_nazwa>\StreamripDownloads\`.

---

## Odnawianie tokena

Token wygasa po ok. 1 tygodniu. Żeby odnowić — powtórz krok 4 i 5.

---

## Format plików

Domyślnie streamrip pobiera w M4A (AAC) lub FLAC zależnie od dostępnej jakości. Aby konwertować do MP3, w `config.toml`:

```toml
[conversion]
enabled = true
codec = "MP3"
lossy_bitrate = 320
```

---

## Spotify — `spot.cmd` (18.09.2026, od 27.12.2026 najpierw Tidal)

**To nie jest rip ze Spotify.** Spotify szyfruje audio (DRM), a narzędzia łamiące szyfrowanie
(Zotify/librespot) kończą się banem konta. Ze Spotify bierzemy **tylko metadane** (kolejność, tagi,
okładkę), bez logowania.

```cmd
spot.cmd https://open.spotify.com/playlist/...
spot.cmd https://open.spotify.com/playlist/... https://open.spotify.com/album/...
spot.cmd <link> --folder D:\gdzies        (inny katalog niż OneDrive\Muzyka)
spot.cmd <link> --bez-tidala              (wszystko przez spotDL, np. gdy Tidal nie działa)
```

Co się dzieje po kolei (decyzja Miko 27.12.2026: najpierw Tidal):

1. `spotdl save` czyta listę utworów.
2. Każdy utwór szukany jest na Tidalu. Muszą się zgadzać naraz: artysta, tytuł razem z wersją
   (remix, live) i długość do 3 s.
3. Trafienie pobiera streamrip, ffmpeg robi MP3 320 z tagami i okładką ze Spotify.
4. Braki dobiera spotDL (YouTube Music → YouTube → SoundCloud), do trzech przebiegów.
5. Raport w `OneDrive\Muzyka\_raporty\{katalog}.txt`: źródło każdego utworu i braki.

Ponowne puszczenie linku dociąga tylko braki. Gdy playlista zmieniła kolejność, istniejące pliki
dostają nowe numery. Utwory usunięte z playlisty zostają na dysku, skrypt niczego nie kasuje.

```
Album / utwór → {artysta} - {album} ({rok}) [Spotify]\{nr} - {tytuł}.mp3
Playlista     → {nazwa playlisty} [Spotify]\{poz} - {artyści} - {tytuł}.mp3
```

### Czego się nauczyliśmy 27.12.2026

- **ISRC ze spotDL jest pusty** (klient bez oficjalnego API Spotify go nie oddaje), więc szukanie
  po kodzie nagrania odpada. Artysta + tytuł + długość dały 35/35 na „Tomasz uro set".
- **Pierwszy wynik wyszukiwarki to za mało.** „Sin Parar" ma na górze wersję 355 s zamiast 222 s;
  rozstrzyga długość.
- **Wersja na Tidalu bywa w osobnym polu** (`version`: „Live", „Brunello Remix"), nie w nazwie.
  Porównanie samej nazwy przepuściłoby wersję live.
- **MP3 320 potrafi maskować słabe źródło.** „Transition" (Galaxy 2 Galaxy, 2005) Tidal ma tylko
  w AAC 96 kbps, przy każdym ustawieniu jakości. Raport oznacza pliki poniżej 256 kbps jako
  „SŁABA JAKOŚĆ"; źródło siedzi też w tagu `TXXX:zrodlo`.
- **Czas:** 35 utworów z Tidala to 7 min 18 s razem z odczytem listy.

### Czego się nauczyliśmy 30.12.2026

- **Link do utworu, a chodzi o cały album:** `spotdl save <link utworu> --save-file lista.spotdl` oddaje
  `album_id`; `spot.cmd https://open.spotify.com/album/<album_id>` pobiera całe wydanie. Sam link utworu
  daje jeden plik w katalogu nazwanym jak album. Przy linkach do utworów pytaj Miko: utwór czy album.

### Czego się nauczyliśmy 28.12.2026

- **Kilka linków Tidala bez powtórek:** porównuj ID i ISRC przed pobraniem. Ten sam utwór z singla
  i z kompilacji ma różne ID, a wspólny ISRC („I Dance Alone": 184793837 i 184803077).
- **Utwór „niedostępny" (`available=False`) zwykle jest na Tidalu na innym wydaniu.** Z 9 takich
  dobraliśmy wszystkie 9. Tytuł na playliście bywa bez wersji: „Leave Me Now" 341 s to Recloose Mix,
  „It's Only" 504 s to DJ Koze Mix; wersję zdradza długość.
- **Wszystkie ripy leżą w `C:\Users\Miko\OneDrive\Muzyka`** (decyzja Miko 28.12.2026), jedna kopia,
  same MP3. `StreamripDownloads` nie istnieje; ścieżka siedzi w `config.toml` streamripa i w `spot.py`.
- **Ten katalog czyta DJUCED na drugim laptopie (`banam`) i dopisuje do MP3 cue, BPM i tonację**
  (ramki `GEOB:DJUCED_*`). Istniejących plików tam nie nadpisujemy i nie podmieniamy starą kopią.
  Baza DJUCED trzyma pełne ścieżki, więc zmiana nazwy folderu lub pliku odpina cue.
- **„-DESKTOP-EVSEMMF" w nazwie to kopia konfliktowa OneDrive**: oba komputery ruszyły plik naraz.

### Czego się nauczyliśmy 18.09.2026

- **Instalacja jest bezbolesna** — `pip install spotdl` do tego samego venv, nie rusza Pillow ani streamripa.
  Żadnych patchy. ffmpeg bierze ten sam co `na-mp3.py` (`spot.py` szuka go w katalogach wingeta, bo nie
  jest w PATH).
- **„320 kbps" to bitrate kontenera, nie źródła.** YouTube serwuje ~128–256 kbps (Opus/AAC), spotDL
  przekodowuje na MP3 320. Realna jakość jest niższa niż AAC 320 z Tidala. Do słuchania w aucie bez różnicy;
  jeśli album jest na Tidalu — bierz z Tidala.
- **YT Music czasem nie odpowiada** (`YouTube Music returned no usable results after 3 attempts`) — spotDL
  sam przechodzi na zwykły YouTube. Na teście trafił w oryginalny klip. Nic nie robić.
- **Złe dopasowanie zdarza się** (kilka procent na dużej playliście — cover zamiast oryginału, wersja live).
  `--print-errors` wypisze, czego nie znalazł; podejrzane sprawdzasz na ucho.
- `--overwrite skip` — ponowne puszczenie tego samego linku dociąga tylko brakujące utwory.
- **Underground (tech-house, sety) w samym YT Music prawie nie istnieje.** Pierwsza playlista (34 utwory):
  domyślne źródło dało 9/34. Po dołożeniu `--audio youtube-music youtube soundcloud` — 21/34; SoundCloud
  wyciągnął rzeczy, których nie było nigdzie indziej. Reszta to `LookupError: No results` — dopasowywacz
  spotDL odrzuca wynik, gdy długość/tytuł nie zgadza się z wersją ze Spotify (radio edit vs. 8-minutowy
  extended na YT). Puszczaj listę 2–3 razy — część błędów to chwilowe 504 i „Could not get song info".
- **Niektóre filmy YT wymagają Deno** (`Some YouTube downloads require Deno`) — jednorazowo
  `.venv\Scripts\python.exe -m spotdl --download-deno`; ląduje w `%USERPROFILE%\.spotdl\deno.exe`
  (exit code 2 po pobraniu jest normalny — brak query).
- **Czego spotDL nie znajdzie, dobierz z Tidala.** Z 34 utworów playlisty tech-house 13 zostało
  z `LookupError` — wszystkie 13 były na Tidalu, pierwszy wynik `rip search tidal track "<artysta> <tytuł>"`
  trafiał za każdym razem, długości zgadzały się co do sekundy. Procedura: `rip search ... -o wyniki.json`
  (bez menu), `rip id tidal track <ID>` (jedno ID na wywołanie), `ffmpeg -map 0 -c:v copy -c:a libmp3lame
  -b:a 320k` do katalogu playlisty pod numerem pozycji ze Spotify (`spotdl save <link> --save-file
  lista.spotdl` daje kolejność). Oryginalne AAC z Tidala są w `Tomasz uro set [Tidal]`.
- **`rip` z Git Bash: ścieżka `-f /c/Users/...` ląduje w `C:\c\Users\...`** — streamrip nie rozumie
  formatu POSIX, a Bash nie tłumaczy go w argumencie. Podawaj `C:\Users\...` (w cudzysłowie
  pojedynczym). Do tego `PYTHONIOENCODING=utf-8`, inaczej spinner (Braille) wywala
  `UnicodeEncodeError` na cp1250 bez TTY.
- **„Skipping track — marked as downloaded in the database"** — streamrip pamięta ID w bazie nawet
  gdy plik poszedł w złe miejsce; ponowne pobranie wymaga `--no-db` (`-ndb`).
