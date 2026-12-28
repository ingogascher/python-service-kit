"""Jeder Teil lädt ohne die Pakete der anderen (003 S-028)."""

import subprocess
import sys
from importlib.metadata import requires

import pytest
from packaging.requirements import Requirement

# Je Zusatz: was ein Service lädt, seine Pakete und die Module, unter denen sie laden.
PARTS: dict[str, tuple[str, dict[str, str]]] = {
    "": ("python_service_kit.auth", {"pydantic": "pydantic"}),
    "logs": ("python_service_kit.logs", {"opentelemetry-api": "opentelemetry"}),
    "messaging": (
        "python_service_kit.messaging.receiver",
        {"opentelemetry-api": "opentelemetry", "pika": "pika", "pydantic": "pydantic"},
    ),
    "cache": (
        "python_service_kit.cache",
        {"opentelemetry-api": "opentelemetry", "redis": "redis", "pydantic": "pydantic"},
    ),
    "database": (
        "python_service_kit.repository, python_service_kit.seeding",
        {"sqlalchemy": "sqlalchemy", "alembic": "alembic", "pydantic": "pydantic"},
    ),
}
BASE = {"pyjwt", "pydantic"}
OTHERS = {"fastapi": "fastapi", "jsonschema": "jsonschema"}
ALL = OTHERS | {package: module for _, packages in PARTS.values() for package, module in packages.items()}


@pytest.mark.parametrize("extra", PARTS, ids=lambda extra: extra or "token check")
def test_tc_003_028_given_the_package_when_loading_one_part_then_nothing_of_the_others(extra: str) -> None:
    # given
    module, packages = PARTS[extra]
    code = f"import sys, {module}; print(*sorted(set({list(ALL.values())}) & set(sys.modules)))"

    # when
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603

    # then
    assert loaded.returncode == 0, loaded.stderr
    assert set(loaded.stdout.split()) == set(packages.values())
    required = [Requirement(line) for line in requires("python-service-kit") or []]
    listed = {
        req.name.lower() for req in required if req.marker is None or req.marker.evaluate({"extra": extra})
    }
    assert listed == BASE | set(packages)
