# Changelog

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
