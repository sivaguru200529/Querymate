"""Shared pytest classification hook based on actual test dependencies."""

import pytest

_LIVE_DB_FIXTURES: frozenset[str] = frozenset(
    {"db_engine", "live_db_settings", "live_schema", "live_settings"}
)


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Assign exactly one primary marker (e2e, integration, or unit) by dependency."""
    del config
    for item in items:
        if (
            item.get_closest_marker("e2e") is not None
            or item.get_closest_marker("integration") is not None
            or item.get_closest_marker("unit") is not None
        ):
            continue

        fixture_names = set(getattr(item, "fixturenames", ()))
        if fixture_names & _LIVE_DB_FIXTURES:
            item.add_marker(pytest.mark.integration)
        else:
            item.add_marker(pytest.mark.unit)
