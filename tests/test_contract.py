"""Vertrag mit dem Auth-Service des Templates: seine aufgezeichneten Antworten (055 S-011).

`recordings/auth-service.json`: Schlüsselliste, Antwort der Anmeldung und Sitzung (aus der Datenbank) des
echten Auth-Service, signiert mit einem weggeworfenen Testschlüssel, Token 100 Jahre gültig; `source` nennt
Stand und Skript.
"""

import json
from pathlib import Path

from python_service_kit.auth import TokenVerifier, User
from python_service_kit.jwks import JwksSource
from tests.support import auth_service_answering

RECORDING = Path(__file__).parent / "recordings" / "auth-service.json"


def test_tc_055_009_given_recorded_keys_and_login_when_verifying_its_token_then_the_signed_in_user() -> None:
    # given
    recording = json.loads(RECORDING.read_text())
    login = recording["login"]
    with auth_service_answering(200, json.dumps(recording["jwks"])) as url:
        verifier = TokenVerifier(JwksSource(url), recording["issuer"])

        # when
        user = verifier.verify(login["access_token"])

    # then
    assert user == User(
        id=login["user_id"], name=login["name"], role=login["role"], session_id=recording["session_id"]
    )
