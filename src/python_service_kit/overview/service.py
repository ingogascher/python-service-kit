"""Das Modell eines Python-Service, das die Seiten der Übersicht zeigen."""

from pathlib import Path

from pydantic import BaseModel

from python_service_kit.overview.contract import Event, route_descriptions, service_events
from python_service_kit.overview.datamodel import Migrations, find_migrations
from python_service_kit.overview.project import read_project
from python_service_kit.overview.routes import Route, read_routes
from python_service_kit.overview.slices import ServiceParts, Slice, read_slices
from python_service_kit.overview.testrefs import TestReference, find_tests


class DescribedRoute(BaseModel, frozen=True):
    """Ein Weg mit der Beschreibung aus dem Vertrag; None, wenn der Vertrag ihn nicht kennt."""

    route: Route
    description: str | None


class Service(BaseModel, frozen=True):
    """Alles, was die Übersicht eines Service zeigt."""

    name: str
    purpose: str
    slices: tuple[Slice, ...]
    routes: tuple[DescribedRoute, ...]
    events: tuple[Event, ...]
    migrations: Migrations
    bookkeeping: str
    tables: tuple[str, ...]
    tests: tuple[TestReference, ...]


def read_service(root: Path) -> Service:
    """Liest den Service unter `root`: Code, Verträge, Migrationen und Tests."""
    project = read_project(root)
    source_root = root / "src" if (root / "src").is_dir() else root
    migrations = find_migrations(root)
    parts = ServiceParts(
        routes=read_routes(source_root, project.app),
        events=service_events(root, project.name),
        tables=[table for table in migrations.tables() if table != project.bookkeeping],
    )
    descriptions = route_descriptions(root, project.name)
    return Service(
        name=project.name,
        purpose=project.description,
        slices=read_slices(source_root, parts),
        routes=tuple(
            DescribedRoute(route=route, description=descriptions.get((route.method, route.path)))
            for route in parts.routes
        ),
        events=tuple(parts.events),
        migrations=migrations,
        bookkeeping=project.bookkeeping,
        tables=tuple(parts.tables),
        tests=tuple(find_tests(root)),
    )
