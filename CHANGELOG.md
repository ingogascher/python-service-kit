# Changelog

## 0.7.0 — 2026-12-28

- `[cache]`: merkt sich Antworten fremder Quellen in Redis, höchstens eine Woche. Fragen mehrere zugleich dasselbe, geht nur eine Anfrage
  hinaus; ein Fehler der Quelle gilt 10 Sekunden. Ohne Redis fragt der Service direkt die Quelle.
- Gate: `make test-integration` nutzt dazu ein Wegwerf-Redis.

## 0.6.2 — 2026-12-27

- `open_pool` verbindet auch nach einem langen Ausfall der Datenbank wenige Sekunden nach ihrer Rückkehr. Bisher wuchs die Pause
  zwischen zwei Versuchen auf bis zu fünf Minuten.
- Verstummt die Datenbank, ohne die Verbindung zu trennen, meldet der Pool das nach wenigen Sekunden; bisher wartete die Anfrage ohne Ende.

## 0.6.1 — 2026-12-27

- `logs.configure(settings=…)` nennt fehlende Einstellungen des Service und der Logs auf einmal. Eine Ausnahme, die den Prozess beendet,
  steht jetzt als Zeile nach dem Vertrag auf stdout statt als Text auf stderr.
- `Settings.address` nimmt eine Vorgabe (`default=…`).
- Kann der Empfänger ein Event nicht erledigen, nennt die Zeile dessen Name und Kennung.

## 0.6.0 — 2026-12-27

Alles, was ein Python-Service außer seinem Fachgebiet braucht; jeder Teil lädt allein, mit einem eigenen Zusatz.

- Einstellungen (`settings`): meldet alle fehlenden und ungültigen Variablen auf einmal, nie einen Wert.
- `[logs]`: jede Zeile nach dem Log-Vertrag `log-entry.v1`, mit Trace und Span.
- `[database]`: Migrationen, neuester Stand bei doppelten und verspäteten Events, Testdaten nur in `dev` und `test`.
- `[messaging]`: Events senden und empfangen im selben Aufbau wie `messaging` aus go-service-kit; Events, die zu einer
  Änderung gehören, über die Tabelle `event_outbox`.
- `[fastapi]`: dazu `GET /healthz` (`health`) und Antworten, Fehler und Medientyp von JSON:API (`jsonapi`).
- `[contracts]`: Tests prüfen Events, Antworten und Logzeilen gegen das Vertrags-Repo.
- Gate: `make test-integration` nutzt dazu ein Wegwerf-RabbitMQ, aufgebaut mit `rabbitmq-setup` aus go-service-kit v0.14.0.

## 0.5.0 — 2026-12-26

- Übersicht eines Python-Service (`python_service_kit.overview`, Zusatz `[overview]`): `generate` schreibt sie unter
  `docs/overview/`, `check` prüft im Gate ohne Datenbank, ob sie aktuell ist (Vorhaben 054 der Workbench). Das Haupt-Repo
  liest sie wie die eines Go-Service. Wer nur die Token-Prüfung einbindet, bekommt keine weiteren Pakete.
- `require_roles(…)` liefert ein `RequiredRoles` statt einer Funktion, damit die Übersicht die Rollen lesen kann; die
  Verwendung in `Depends` bleibt gleich.
- Gate: ein Wegwerf-PostgreSQL neben dem Dev-Container, `make test-integration` prüft das Datenmodell dagegen.

## 0.4.0 — 2026-12-25

Die Token-Prüfung passt zu Gateway und Auth-Service von my-claude-template ab v3.0.0 und folgt den Regeln von
`tokencheck` aus go-service-kit (Vorhaben 055 der Workbench).

- **Inkompatibel:** `TokenVerifier` holt die öffentlichen Schlüssel vom Auth-Service (`/.well-known/jwks.json`, Modul
  `python_service_kit.jwks`) statt eines festen Schlüssels; neu `TokenVerifier.from_env`. Ein Token braucht eine bekannte
  Schlüssel-ID, eine Sitzung (`sid`) und eine Rolle aus dem Rollensatz (Vorgabe `admin`, `user`, `guest`).
- **Inkompatibel:** `current_user` liest das Token nur noch aus dem Header `Authorization: Bearer`; `TOKEN_COOKIE`
  entfällt.
- `User` nennt dazu `role` und `session_id`.
- Neuer Fehler `KeysUnavailable`, wenn kein Schlüssel bekannt ist; `current_user` antwortet dann mit 503.
- Neue FastAPI-Abhängigkeit `require_roles(…)`: ein Weg nur für genannte Rollen, sonst 403.
- Gate: `secrets` prüft die Historie auch in einem Submodul (bisher null Commits, trotzdem grün); `outdated` meldet eine
  neuere Version erst ab sieben Tagen Alter, und `make update` nimmt nur solche.

### Umstieg vom festen Schlüssel
1. `TokenVerifier(os.environ["AUTH_JWT_PUBLIC_KEY"], os.environ["AUTH_JWT_ISSUER"])` durch
   `TokenVerifier.from_env(os.environ)` ersetzen, bei eigenen Rollen mit `roles=(…)`.
2. In Compose und `.env` `AUTH_JWT_PUBLIC_KEY` und `AUTH_JWT_ISSUER` streichen. `AUTH_SERVICE_URL` und
   `AUTH_TOKEN_ISSUER` nur setzen, wenn sie von `http://auth-service:8080` und `auth-service` abweichen; der Service
   muss den Auth-Service im internen Netz erreichen.
3. Wer `verify` selbst aufruft, behandelt auch `KeysUnavailable` (nicht prüfbar, kein abgelehntes Token). Wer `User`
   selbst baut (etwa in Tests), gibt auch `role` und `session_id` an.
4. Anfragen am Gateway vorbei (Tests, Werkzeuge) schicken `Authorization: Bearer <token>` statt des Cookies `auth_token`.

## 0.3.0 — 2026-12-20

- Dev-Container, Image und Builder tragen die Kennung des Clones im Namen
  (`python-service-kit-<kennung>-…`, Kennung: 8 Zeichen sha256 über den Pfad des Clones; `make test-namen`). Zwei Clones auf
  einem Host teilen nichts mehr (Vorhaben 044 der Workbench). Werte von der Befehlszeile gehen weiter vor. Der uv-Cache (`python-service-kit-uv`) bleibt je Kit geteilt.

### Umstieg
Einmalig die Reste unter den alten festen Namen entfernen (fehlt einer, überspringen):

```sh
docker rm -f python-service-kit-dev
docker rmi python-service-kit-build
docker buildx rm bau-python-service-kit
```

Wird ein Clone verschoben, ändert sich seine Kennung; die alten Reste findet `docker ps -a --filter name=python-service-kit-`.

## 0.2.1 — 2026-12-20

- Dev-Container (`Dockerfile`): das Aktualisieren der Systempakete ist wieder die erste Anweisung nach `FROM`; die
  `ARG`-Zeilen stehen danach (Prüfung der Systempakete aus my-claude-template, `pruefe-systempakete.sh`).

## 0.2.0 — 2026-12-20

- Token-Prüfung (`python_service_kit.auth`): `TokenVerifier` prüft das Token des Auth-Service (EdDSA/Ed25519, Pflicht
  `exp`, `iss`, `sub`, eingestellter Aussteller, 30 s Spielraum beim Ablauf) und liefert `User(id, name)`; Ablehnung mit
  `InvalidToken`. Übernommen ohne Logikänderung aus user-data-service in my-entertainment.
- FastAPI-Abhängigkeit `python_service_kit.fastapi.current_user`: Benutzer aus dem Cookie `auth_token`, sonst 401;
  die Prüfung kommt aus `app.state.verifier`. Nur mit dem Zusatz `python-service-kit[fastapi]`.
- Abhängigkeiten: `pyjwt[crypto]>=2.15.1`; `fastapi>=0.168.3` nur im Zusatz `fastapi`.

## 0.1.1 — 2026-12-19

- Repo öffentlich; die CI läuft jetzt auch beim Versions-Tag (`v*`), nicht nur von Hand. Einbinden im README per
  HTTPS statt SSH.

## 0.1.0 — 2026-12-19

Gerüst des Kits: Python-Paket `python-service-kit` (Import `python_service_kit`, src-Layout, verwaltet mit uv) ohne
eigene Bausteine, ein Test, der das Paket importiert, Quality Gate im Dev-Container und CI von Hand.
