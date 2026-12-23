import pytest

from scripts.affected import ALL, affected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("apps/web/app/page.tsx", {"web"}),
        ("services/worker/main.py", {"worker"}),
        ("services/api/schema.py", {"api", "contract", "web"}),
        ("packages/api-client/index.ts", {"web", "contract"}),
        ("packages/service-runtime/src/app.py", {"web", "api", "worker", "contract"}),
        ("packages/financial-core/domain.py", {"api", "worker"}),
        ("packages/providers/mock.py", {"api", "worker"}),
        ("database/migrations/001.py", {"api", "worker"}),
        ("Makefile", ALL),
        ("uv.lock", ALL),
        (".github/workflows/ci.yml", ALL),
        ("future/unknown", ALL),
        ("docs/adr/example.md", set()),
    ],
)
def test_selection(path: str, expected: set[str]) -> None:
    assert affected([path]) == expected


def test_move_includes_old_and_new_consumers() -> None:
    assert affected(["services/worker/old.py", "apps/web/new.ts"]) == {"worker", "web"}
