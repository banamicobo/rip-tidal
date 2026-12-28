"""Playlisty, albumy i utwory ze Spotify jako MP3 320 — najpierw z Tidala, braki z YouTube.

    spot.cmd <link Spotify> [...więcej linków] [--folder KATALOG] [--bez-tidala]

Spotify daje tylko metadane (kolejność, tagi, okładka). Każdy utwór szukamy na
Tidalu po artyście, tytule i długości naraz; trafienie pobiera streamrip, a ffmpeg
robi z niego MP3 320. Czego na Tidalu nie ma, dobiera spotDL z YouTube Music ->
YouTube -> SoundCloud. Ponowne puszczenie linku dociąga tylko braki, a po zmianie
kolejności playlisty przenumerowuje pliki, które już są.

Playlista    -> OneDrive\\Muzyka\\{playlista} [Spotify]\\{poz} - {artyści} - {tytuł}.mp3
Album/utwór  -> OneDrive\\Muzyka\\{artysta} - {album} ({rok}) [Spotify]\\{nr} - {tytuł}.mp3
Raport       -> OneDrive\\Muzyka\\_raporty\\{katalog}.txt
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unicodedata
import urllib.request
from pathlib import Path

KATALOG_POBRAN = Path(os.environ.get("OneDrive") or Path.home() / "OneDrive") / "Muzyka"
CONFIG_STREAMRIP = Path(os.environ["APPDATA"]) / "streamrip" / "config.toml"
SZABLON_ALBUM = "{album-artist} - {album} ({year}) [Spotify]/{track-number} - {title}.{output-ext}"
SZABLON_PLAYLISTA = "{list-name} [Spotify]/{list-position} - {artists} - {title}.{output-ext}"

TOLERANCJA_S = 3        # dopuszczalna różnica długości Spotify vs Tidal
MIN_KBPS = 256          # poniżej tego raport oznacza plik z Tidala jako słabą jakość
PRZEBIEGI_SPOTDL = 3    # część błędów spotDL to chwilowe 504, ponowienie je domyka

SLABA = "SŁABA JAKOŚĆ, lepszej Tidal nie ma"

# Słowa, którymi serwisy różnie opisują to samo nagranie. Wersję i tak rozstrzyga
# długość; "remix", "live", "acoustic" itp. celowo tu NIE są — muszą się zgadzać.
SZUM = {"original", "mix", "version", "edit", "radio", "extended", "remaster",
        "remastered", "album", "single", "and", "the", "a"}


def znajdz_ffmpeg() -> str:
    sciezka = shutil.which("ffmpeg")
    if sciezka:
        return sciezka
    # winget instaluje do Links albo do Packages — poszukaj tam
    baza = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet"
    for kandydat in list((baza / "Links").glob("ffmpeg.exe")) + list(
        (baza / "Packages").glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe")
    ):
        return str(kandydat)
    raise SystemExit("Nie znalazłem ffmpeg — zainstaluj: winget install Gyan.FFmpeg")


# --- Spotify: lista utworów -------------------------------------------------

def pobierz_liste(link: str, tmp: Path) -> list[dict]:
    plik = tmp / "lista.spotdl"
    plik.unlink(missing_ok=True)
    print("Czytam listę ze Spotify (przy długiej playliście kilka minut)...")
    wynik = subprocess.run(
        [sys.executable, "-m", "spotdl", "save", link, "--save-file", str(plik)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if not plik.exists():
        raise RuntimeError(f"spotDL nie odczytał listy:\n{(wynik.stdout + wynik.stderr)[-1500:]}")
    utwory = json.loads(plik.read_text(encoding="utf-8"))
    if not utwory:
        raise RuntimeError("Spotify oddał pustą listę — sprawdź, czy playlista jest publiczna")
    return sorted(utwory, key=lambda u: u.get("list_position") or u["track_number"])


def sciezka_docelowa(utwor: dict, szablon: str, folder: Path) -> Path:
    # nazwy liczy spotDL, żeby pliki z obu źródeł nazywały się identycznie
    from spotdl.types.song import Song
    from spotdl.utils.formatter import create_file_name

    return Path(create_file_name(Song.from_dict(utwor), str(folder / szablon), "mp3"))


# --- Tidal: dopasowanie -----------------------------------------------------

def zaloguj_tidal():
    import tidalapi

    t = tomllib.loads(CONFIG_STREAMRIP.read_text(encoding="utf-8"))["tidal"]
    sesja = tidalapi.Session()
    try:
        ok = sesja.load_oauth_session("Bearer", t["access_token"], t["refresh_token"])
        ok = ok and sesja.check_login()
    except Exception as e:
        print(f"Tidal: {e}")
        ok = False
    if not ok:
        raise SystemExit(
            "Tidal nie przyjął logowania. Puść: .venv\\Scripts\\python.exe zaloguj.py\n"
            "(albo dodaj --bez-tidala, wtedy wszystko idzie z YouTube)"
        )
    return sesja


def znormalizuj(tekst: str) -> str:
    tekst = unicodedata.normalize("NFKD", tekst.casefold())
    tekst = "".join(z for z in tekst if not unicodedata.combining(z))
    return " ".join(re.findall(r"\w+", tekst)) or tekst.strip()


def slowa_tytulu(tytul: str) -> set[str]:
    tytul = re.sub(r"[(\[](feat|ft|with)\b[^)\]]*[)\]]", " ", tytul, flags=re.I)
    tytul = re.sub(r"\b(feat|ft)\.? .*$", " ", tytul, flags=re.I)
    tytul = re.sub(r"\b\d{4}\b(?=\W+remaster)|(?<=remaster )\d{4}\b|(?<=remastered )\d{4}\b",
                   " ", tytul, flags=re.I)
    wszystkie = set(znormalizuj(tytul).split())
    return (wszystkie - SZUM) or wszystkie


def pasuje(utwor: dict, kandydat) -> bool:
    if not kandydat.available or abs(kandydat.duration - utwor["duration"]) > TOLERANCJA_S:
        return False
    if not {znormalizuj(a) for a in utwor["artists"]} & {znormalizuj(a.name) for a in kandydat.artists}:
        return False
    # wersja ("Live", "X Remix") bywa w osobnym polu, więc zawsze liczy się razem z nazwą
    return slowa_tytulu(utwor["name"]) == slowa_tytulu(f"{kandydat.name} {kandydat.version or ''}")


def znajdz_na_tidalu(sesja, utwor: dict):
    import tidalapi

    prosty = re.sub(r"\s+-\s+.*$|[(\[].*?[)\]]", "", utwor["name"]).strip()
    zapytania = [f"{utwor['artist']} {utwor['name']}", f"{utwor['artist']} {prosty}"]
    zapytania += [f"{a} {prosty}" for a in utwor["artists"][1:3]]
    for zapytanie in dict.fromkeys(zapytania):
        for proba in range(3):
            try:
                wyniki = sesja.search(zapytanie, models=[tidalapi.Track], limit=25)["tracks"]
                break
            except Exception as e:
                if proba == 2:
                    raise RuntimeError(f"wyszukiwanie na Tidalu: {e}") from e
                time.sleep(5 * (proba + 1))
        trafienia = [k for k in wyniki if pasuje(utwor, k)]
        if trafienia:
            return min(trafienia, key=lambda k: (abs(k.duration - utwor["duration"]),
                                                 k.explicit != utwor["explicit"]))
    return None


# --- Tidal: pobranie i MP3 --------------------------------------------------

def pobierz_z_tidala(id_utworu: int, utwor: dict, cel: Path, ffmpeg: str) -> str:
    """Pobiera utwór do katalogu tymczasowego i zapisuje jako MP3; zwraca opis źródła."""
    import mutagen

    with tempfile.TemporaryDirectory(prefix="spot_") as t:
        tmp = Path(t)
        rip = Path(sys.executable).with_name("rip.exe")
        wynik = subprocess.run(
            [str(rip), "-f", str(tmp), "-ndb", "id", "tidal", "track", str(id_utworu)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        pliki = [p for p in tmp.rglob("*") if p.suffix.lower() in (".m4a", ".flac", ".mp3")]
        if len(pliki) != 1:
            raise RuntimeError(f"streamrip nie oddał pliku: {(wynik.stdout + wynik.stderr).strip()[-300:]}")
        info = mutagen.File(pliki[0]).info
        if abs(info.length - utwor["duration"]) > TOLERANCJA_S + 2:
            raise RuntimeError(f"plik ma {info.length:.0f} s zamiast {utwor['duration']} s")

        kbps = round(info.bitrate / 1000)
        zrodlo = f"Tidal {id_utworu}, {pliki[0].suffix[1:]} {kbps} kbps"
        if kbps < MIN_KBPS:
            zrodlo += f" - {SLABA}"

        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(pliki[0])]
        okladka = tmp / "okladka.jpg"
        try:
            with urllib.request.urlopen(utwor["cover_url"], timeout=30) as odp:
                okladka.write_bytes(odp.read())
            cmd += ["-i", str(okladka), "-map", "0:a:0", "-map", "1:v", "-c:v", "mjpeg",
                    "-metadata:s:v", "title=Album cover",
                    "-metadata:s:v", "comment=Cover (front)", "-disposition:v", "attached_pic"]
        except Exception as e:
            print(f"      bez okładki ({e})")
            cmd += ["-map", "0:a:0"]
        tagi = {
            "title": utwor["name"], "artist": "/".join(utwor["artists"]),
            "album": utwor["album_name"], "album_artist": utwor["album_artist"],
            "date": utwor["date"] or utwor["year"],
            "track": f"{utwor['track_number']}/{utwor['tracks_count']}",
            "zrodlo": zrodlo,  # TXXX, żeby raport znał źródło także przy ponownym przebiegu
        }
        cmd += ["-map_metadata", "-1"]
        for klucz, wartosc in tagi.items():
            cmd += ["-metadata", f"{klucz}={wartosc}"]
        gotowy = tmp / "gotowy.mp3"
        cmd += ["-id3v2_version", "3", "-c:a", "libmp3lame", "-b:a", "320k", str(gotowy)]
        konwersja = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if konwersja.returncode != 0:
            raise RuntimeError(f"ffmpeg: {konwersja.stderr.strip()[:300]}")
        cel.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(gotowy, cel)
        return zrodlo


def zrodlo_istniejacego(plik: Path) -> str:
    from mutagen.id3 import ID3, ID3NoHeaderError

    try:
        tag = ID3(plik).get("TXXX:zrodlo")
    except ID3NoHeaderError:
        tag = None
    return f"już było ({tag})" if tag else "już było"


# --- YouTube: braki ---------------------------------------------------------

def pobierz_spotdl(utwory: list[dict], szablon: str, folder: Path, ffmpeg: str, tmp: Path) -> None:
    braki = tmp / "braki.spotdl"
    braki.write_text(json.dumps(utwory, ensure_ascii=False), encoding="utf-8")
    subprocess.run([
        sys.executable, "-m", "spotdl", "download", str(braki),
        "--ffmpeg", ffmpeg,
        # kolejność = kolejność szukania; SoundCloud ratuje underground (tech-house, sety),
        # którego YT Music nie ma
        "--audio", "youtube-music", "youtube", "soundcloud",
        "--max-retries", "5",
        "--format", "mp3",
        "--bitrate", "320k",
        "--output", str(folder / szablon),
        "--overwrite", "skip",
        "--print-errors",
    ])


# --- Całość -----------------------------------------------------------------

def przenumeruj(cele: list[Path]) -> int:
    """Playlista zmieniła kolejność: ten sam utwór pod starym numerem dostaje nowy."""
    zajete, ile = set(cele), 0
    for cel in cele:
        if cel.exists() or not cel.parent.is_dir():
            continue
        reszta = re.sub(r"^\d+ - ", "", cel.name)
        for stary in cel.parent.glob("*.mp3"):
            if stary not in zajete and re.sub(r"^\d+ - ", "", stary.name) == reszta:
                stary.rename(cel)
                ile += 1
                break
    return ile


def obsluz_link(link: str, folder: Path, sesja, ffmpeg: str) -> int:
    """Zwraca liczbę utworów, których nie udało się pobrać."""
    szablon = SZABLON_PLAYLISTA if "/playlist/" in link else SZABLON_ALBUM
    with tempfile.TemporaryDirectory(prefix="spot_lista_") as t:
        tmp = Path(t)
        utwory = pobierz_liste(link, tmp)
        cele = [sciezka_docelowa(u, szablon, folder) for u in utwory]
        zmienione = przenumeruj(cele) if "/playlist/" in link else 0
        zrodla = {c: zrodlo_istniejacego(c) for c in cele if c.exists()}
        print(f"[{cele[0].parent.name}] utworów: {len(utwory)}, już jest: {len(zrodla)}, "
              f"przenumerowane: {zmienione}\n")

        do_spotdl = []
        for nr, (utwor, cel) in enumerate(zip(utwory, cele), 1):
            if cel in zrodla:
                continue
            opis = f"{nr:>3}/{len(utwory)} {cel.stem}"
            if sesja is None:
                do_spotdl.append(utwor)
                continue
            try:
                trafienie = znajdz_na_tidalu(sesja, utwor)
                if trafienie is None:
                    print(f"{opis}\n      brak na Tidalu -> YouTube")
                    do_spotdl.append(utwor)
                    continue
                zrodla[cel] = pobierz_z_tidala(trafienie.id, utwor, cel, ffmpeg)
                print(f"{opis}\n      {zrodla[cel]}")
            except Exception as e:
                print(f"{opis}\n      Tidal zawiódł ({e}) -> YouTube")
                do_spotdl.append(utwor)

        cel_utworu = {u["url"]: c for u, c in zip(utwory, cele)}
        for przebieg in range(1, PRZEBIEGI_SPOTDL + 1):
            do_spotdl = [u for u in do_spotdl if not cel_utworu[u["url"]].exists()]
            if not do_spotdl:
                break
            print(f"\nspotDL, przebieg {przebieg}/{PRZEBIEGI_SPOTDL}: {len(do_spotdl)} utworów")
            pobierz_spotdl(do_spotdl, szablon, folder, ffmpeg, tmp)

    for cel in cele:
        if cel not in zrodla:
            zrodla[cel] = "YouTube/SoundCloud (sprawdź na ucho)" if cel.exists() else "BRAK"
    ile = {n: sum(z.startswith(n) for z in zrodla.values()) for n in ("Tidal", "YouTube", "już było", "BRAK")}
    podsumowanie = (f"Tidal {ile['Tidal']}, YouTube/SoundCloud {ile['YouTube']}, "
                    f"już było {ile['już było']}, brak {ile['BRAK']}")
    raport = folder / "_raporty" / f"{cele[0].parent.name}.txt"
    raport.parent.mkdir(parents=True, exist_ok=True)
    raport.write_text("\n".join([link, podsumowanie, ""] + [f"{c.stem}\n    {zrodla[c]}" for c in cele]) + "\n",
                      encoding="utf-8")
    print(f"\n{podsumowanie}")
    for cel in cele:
        if zrodla[cel].startswith(("YouTube", "BRAK")) or SLABA in zrodla[cel]:
            print(f"  {cel.stem}: {zrodla[cel]}")
    print(f"-> {cele[0].parent}\n-> {raport}\n")
    return ile["BRAK"]


def main() -> int:
    for strumien in (sys.stdout, sys.stderr):
        strumien.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    os.environ["PYTHONIOENCODING"] = "utf-8"

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("linki", nargs="+", metavar="link")
    parser.add_argument("--folder", type=Path, default=KATALOG_POBRAN)
    parser.add_argument("--bez-tidala", action="store_true", help="wszystko przez spotDL, bez Tidala")
    arg = parser.parse_args()
    zle = [link for link in arg.linki if "open.spotify.com/" not in link]
    if zle:
        parser.error(f"to nie jest link open.spotify.com: {', '.join(zle)}")

    ffmpeg = znajdz_ffmpeg()
    sesja = None if arg.bez_tidala else zaloguj_tidal()
    niepelne = []
    for link in arg.linki:
        try:
            if obsluz_link(link, arg.folder.resolve(), sesja, ffmpeg):
                niepelne.append(link)
        except Exception as e:  # jedna zepsuta playlista nie zatrzymuje pozostałych
            print(f"BŁĄD przy {link}: {e}\n")
            niepelne.append(link)
    if niepelne:
        print("Niekompletne (puść ponownie):\n  " + "\n  ".join(niepelne))
    return 1 if niepelne else 0


if __name__ == "__main__":
    raise SystemExit(main())
