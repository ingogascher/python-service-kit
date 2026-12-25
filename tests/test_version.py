"""Eine Version in Paket, README und CHANGELOG (055 S-016)."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent
# Jede Zeile, die das Kit einbindet; ohne Version ist der Treffer leer.
README_INCLUDE = re.compile(r"git\+https://\S+?/python-service-kit\.git(?:@v([^\"\s]+))?")
CHANGELOG_SECTION = re.compile(r"^## (\S+)", re.MULTILINE)


def test_tc_055_012_given_the_kit_when_reading_its_versions_then_package_readme_and_changelog_agree() -> None:
    # given
    pyproject, readme, changelog = (
        (ROOT / name).read_text() for name in ("pyproject.toml", "README.md", "CHANGELOG.md")
    )

    # when
    package = tomllib.loads(pyproject)["project"]["version"]
    included = README_INCLUDE.findall(readme)
    newest = CHANGELOG_SECTION.findall(changelog)[0]

    # then
    assert included
    assert {*included, newest} == {package}
