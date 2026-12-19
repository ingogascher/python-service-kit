from importlib.metadata import version

import python_service_kit


def test_the_package_imports_and_names_its_installed_version() -> None:
    assert python_service_kit.__version__ == version("python-service-kit")
