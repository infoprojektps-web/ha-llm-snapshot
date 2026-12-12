# HA LLM Snapshot Exporter

Dodatek tworzy paczkę analityczną, którą można ręcznie wysłać do zewnętrznego
modelu LLM.

## Użycie

1. Uruchom dodatek i otwórz jego panel.
2. Wybierz **Utwórz snapshot**.
3. Po zakończeniu wybierz **Pobierz ZIP**.

Archiwa są również dostępne w `/share/ha-llm-snapshots/`.

## Zawartość

- wszystkie wpisy rejestru encji, również wyłączone i ukryte;
- encje istniejące tylko w bieżącym stanie oraz przefiltrowane stany;
- urządzenia, obszary, piętra, etykiety i bezpieczne podsumowania integracji;
- dostępne akcje/usługi Home Assistant;
- wszystkie oczyszczone pliki YAML/YML z konfiguracji, również z nowych
  katalogów utworzonych przez użytkownika;
- wszystkie pulpity Lovelace pobrane przez API, również utworzone w edytorze
  graficznym i zapisane w pamięci Home Assistanta, wraz z zasobami Lovelace;
- opcjonalnie: przefiltrowane pliki JSON z katalogu `.storage`;
- indeks odwołań do encji i usług;
- raport zdrowia z priorytetami, diagnostyką dostępności oraz potencjalnie
  brakującymi odwołaniami;
- przy wykryciu problemu: przefiltrowane logi systemowe oraz diagnostyka
  powiązanych integracji i urządzeń;
- manifest i instrukcja analizy dla odbierającego modelu.

Plik `config-export-report.json` zawiera pełny wykaz znalezionych i
wyeksportowanych plików, pominiętych katalogów oraz celów dyrektyw `!include`.
Pozwala sprawdzić, czy np. `packages/sonos_zaplanowany.yaml` był rzeczywiście
widoczny dla dodatku w chwili tworzenia snapshotu.

Rozszerzona diagnostyka jest domyślnie włączona. Jeżeli pojawi się niedostępna
encja albo integracja w stanie błędu, eksporter próbuje zebrać dodatkowe dane
tylko dla najbardziej istotnych wpisów. Brak obsługi któregoś punktu API w
danej wersji Home Assistant zostanie zapisany jako informacja w paczce i nie
przerwie tworzenia ZIP.

## Prywatność

Eksporter nigdy nie dołącza `secrets.yaml`, baz danych, kopii zapasowych ani
multimediów. Od wersji 0.3.0 katalog `.storage` można dołączyć osobną opcją,
która jest domyślnie wyłączona. Każdy plik musi być poprawnym JSON-em i jest
rekurencyjnie filtrowany przed zapisaniem; surowe pliki `.storage` nie są
kopiowane. Filtr zawsze usuwa typowe hasła, tokeny, PIN-y, klucze API,
identyfikatory webhooków i dane logowania zapisane w adresach URL.
Filtr obejmuje również pola sesji iCloud3 wykryte podczas testu na rzeczywistym
snapshotcie.

Przed utworzeniem paczki do pełnej analizy otwórz kartę **Konfiguracja** dodatku,
włącz **Dołącz przefiltrowany katalog .storage**, zapisz ustawienia i uruchom
dodatek ponownie.

Pełne identyfikatory encji i urządzeń, lokalne adresy IP, adresy MAC, numery VIN
oraz numery seryjne są celowo zachowywane, ponieważ pozwalają modelowi poprawnie
łączyć zależności. Ukrywanie lokalizacji jest osobną opcją i domyślnie pozostaje
wyłączone.

Automatyczny filtr nie rozpozna każdego rodzaju danych osobowych wpisanych w
nazwach i opisach. Przed wysłaniem poza dom zawsze przejrzyj gotową paczkę.

## Bezpieczeństwo

Konfiguracja Home Assistant jest zamontowana wyłącznie do odczytu. Jedynym
zapisywalnym miejscem jest `/share`, używane tylko dla wygenerowanych archiwów.


## Historical data (0.4.0)

Enable **history_profile: energy** for energy-related Recorder statistics or
**full** for broader numeric sensor statistics. **standard** preserves the
previous export without historical data. These are add-on configuration options.
Historical data is opt-in because it may reveal household routines even when
location and presence identifiers are filtered. The filter is heuristic, not
an anonymization guarantee.

| Option | Default |
| --- | --- |
| history_profile | standard |
| statistics_hourly_days | 365 |
| statistics_daily_days | 1095 |
| statistics_monthly_days | 3650 |
| statistics_five_minute_days | 7 |
| history_state_days | 7 |
| history_max_mb | 200 |
| archive_pv_forecasts | false |
| forecast_retention_days | 365 |

The history budget limits uncompressed JSONL data (not total ZIP size).
A configurable collection deadline (20 minutes by default), per-request timeouts and batching limit
Recorder load. Missing, failed or truncated exports are reported in
statistics/coverage-report.json. Raw databases are never copied.
Statistics are exported only when Recorder provides them. Older detailed
state history may already have been purged. Numeric state history excludes
free text and attributes. Automation on/off history is not execution history.

Enable archive_pv_forecasts separately to record supported numeric solar
forecast attributes once per hour in persistent add-on storage, independently
of snapshot creation. This only records observations while the add-on is
running; it cannot recreate historical forecast vintages. Review the archive
before sharing. To stop collection, disable the option; previously recorded
data remains until retention cleanup or manual deletion from add-on data.


## 0.4.1: historical export priorities

The default archive retention is one ZIP (including its statistics). Existing
custom settings are preserved on upgrade. Set keep_snapshots: 1 to apply the
new default to an existing installation. Old ZIPs are pruned after successful
generation; the Recorder database and the independent forecast observation
archive are not deleted.

The history budget defaults to 200 MiB (configurable up to 500 MiB). Separate
JSONL budgets: hourly 50%, daily 15%, monthly 5%, five-minute 15%, state
history 10%, forecast archive 5%. Unused shares are not transferred. Metadata
and the current forecast are outside this JSONL budget. The collection time
budget defaults to 20 minutes and can be set between 1 and 60 minutes.
Individual API calls remain limited to 45 seconds. Compression and basic
snapshot collection are outside the history time budget.

history_priority_entities accepts comma-separated entity IDs or glob patterns
(default: inverter, Deye, Solcast, Nibe, go-e, solar, PV and battery sensors).
Priority entities are collected before other energy sensors, followed by
remaining eligible sensors in full mode. Within each tier recent windows
are collected first. Sort JSONL records by timestamp when analyzing them.
The coverage report records per-resolution limits and usage. A partial
export can still occur; the budgets do not guarantee complete history.
