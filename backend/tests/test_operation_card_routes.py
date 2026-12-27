"""The operation cards of the web console classify every change that the API offers.

``frontend/src/lib/operations/__tests__/mutationRoutes.json`` lists them; ``catalog.test.ts`` refuses a
route without a decision. After adding a route, run this module as a script to renew the list, then
decide in ``frontend/src/lib/operations/catalog.ts``.
"""

import json
from pathlib import Path

import pytest

ROUTES = Path(__file__).resolve().parents[2] / "frontend/src/lib/operations/__tests__/mutationRoutes.json"


def _mutation_routes() -> list[str]:
    from app.main import app

    routes = {
        f"{method.upper()} {path}"
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        # Pass-through routes of other services answer every method; the frontend scan covers their real paths.
        if method in ("post", "put", "patch", "delete") and path.startswith("/api/v1/") and "options" not in operations
    }
    return sorted(routes)


def test_the_list_for_the_operation_cards_is_current():
    if not ROUTES.exists():
        pytest.skip("frontend sources are not part of this checkout")
    assert json.loads(ROUTES.read_text()) == _mutation_routes()


if __name__ == "__main__":
    import tests.conftest  # noqa: F401 - enables every optional service, like the test

    ROUTES.write_text(json.dumps(_mutation_routes(), indent="\t") + "\n")
