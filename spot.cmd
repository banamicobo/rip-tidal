@echo off
REM Spotify -> MP3 320: najpierw Tidal, braki z YouTube/SoundCloud.
REM Uzycie: spot.cmd https://open.spotify.com/playlist/... [kolejne linki]
"%~dp0.venv\Scripts\python.exe" "%~dp0spot.py" %*
