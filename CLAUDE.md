# CLAUDE.md – MB GPS Emulator

Emulator nadajników GPS Teltonika: wirtualne urządzenia jeżdżą realistycznie po trasach GraphHoppera i wysyłają
dane AVL Codec 8 po TCP do Traccara. Wspólny rdzeń `core/`, interfejsy: `web/` (Flask, Docker) i `desktop/` (PySide6).
Dokumentacja dla użytkowników: `README.md`.

## Zanim zaczniesz – notatki lokalne (poza Gitem)

Notatki po polsku, celowo **poza Gitem** (`.gitignore`) – w publicznym repo i w świeżym klonie ich nie ma.
Jeśli nie istnieją, pomiń ten punkt i pracuj na kodzie, README i tym pliku. Nigdy nie dodawaj ich do repozytorium.

1. **`STAN.md`** (w katalogu projektu) – co jest zrobione, decyzje i ich powody, otwarte tematy, środowisko,
   pliki poza Gitem. Przeczytaj na początku każdej nowej sesji.
2. **`D:/dev/mb_referenz/gps_emulator/WZORCE.md`** (centralna referencja) – katalog rozwiązań (A–H) z odwołaniami do kodu i
   **pułapkami, które już raz wystąpiły** (tabela G). Przeczytaj odpowiedni punkt, zanim zmienisz dany obszar.
3. `D:/dev/mb_referenz/gps_emulator/CLAUDE.md` – zasady wzorca (także dla innych projektów).

`D:/dev/mb_referenz/gps_emulator/kod/` to tylko **migawka** kodu – pracuj zawsze na aktualnych plikach w katalogu projektu.
Po większych zmianach zaproponuj odświeżenie `STAN.md` oraz `WZORCE.md` i `kod/` w centrali.

## Polecenia

```bash
python -m unittest discover -s tests -t .   # testy (offline, szybkie) – uruchom na start sesji
python -m web                               # web na :5057
python -m desktop                           # desktop (requirements-desktop.txt)
python tools/fake_server.py                 # serwer testowy Teltoniki na :5055
python seed.py [--reset]                    # dane demo
docker compose up -d --build                # web w Dockerze (potrzebny .env)
```

Eksperymenty na osobnej bazie: `EMULATOR_DB=/tmp/x.db python -m web`. Bazy użytkownika (`emulator.db`) nie dotykaj;
migracje testuj na kopii zrobionej przez SQLite `backup()`.

## Zasady, które obowiązują zawsze

- Odpowiadaj użytkownikowi **po polsku**; kod, komentarze, UI i README **po angielsku**.
- Logika tylko w `core/` – web i desktop mają działać tak samo. Schemat bazy tylko przez nową migrację.
- **Realizm danych jest celem** (dane idą do analiz): bez przyspieszania czasu na żywo; czasy w bazie/protokole UTC,
  w UI strefa aplikacji (`config.TIMEZONE`).
- Przed większą zmianą **kopia zapasowa** do `backup/<data_godzina>/` (baza przez SQLite `backup()`).
- Zmiany weryfikuj naprawdę (testy, fake server, zrzuty Playwright, Qt offscreen) i mów wprost, czego nie sprawdziłeś.
- **Git: commit/push tylko na prośbę.** Przed commitem `git status`, pliki dodawane **jawnie** (nie `git add -A`),
  skan pod kątem klucza GraphHoppera. Nigdy do Gita: `.env`, `graphhopper_api.txt`, `elevenlabs_api.txt`,
  `Traccar_login.txt`, `emulator.db`, `backup/`, `presentation/`, `STAN.md`. Repozytorium jest **publiczne**.
- Prezentacja (`presentation/`) jest tylko lokalna – nie publikować w żadnej formie.
