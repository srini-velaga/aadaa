import ast
import sys
import tomllib
from pathlib import Path

import pytest

CORE = Path("packages/financial-core")


@pytest.mark.parametrize(
    "root", [*Path("services").glob("*/src"), *Path("packages").glob("*/src")]
)
def test_imports(root: Path) -> None:
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module or ""]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top in {"finance_api", "finance_worker", "services"}:
                    assert top == f"finance_{root.parent.name}", (path, name)
                if root.parent == CORE:
                    assert top in sys.stdlib_module_names | {"financial_core"}, (
                        path,
                        name,
                    )


def test_core_has_no_external_dependencies() -> None:
    project = tomllib.loads((CORE / "pyproject.toml").read_text())["project"]
    assert not project.get("dependencies")
