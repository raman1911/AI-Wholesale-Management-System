"""Every "from our_module import name" must exist. Needs no database. """
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP = {"test", "venv", ".venv", "env"}


def tree(path):
    return ast.parse(path.read_text(encoding="utf-8-sig"))


def defined(path):
    names = set()
    for node in tree(path).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(a.asname or a.name.split(".")[0] for a in node.names)
        else:
            names.update(n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
    return names


def test_every_local_import_exists():
    problems = []
    for file in ROOT.rglob("*.py"):
        if SKIP & set(file.relative_to(ROOT).parts):
            continue
        for node in ast.walk(tree(file)):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            base = ROOT if node.level == 0 else file.parents[node.level - 1]
            target = base.joinpath(*node.module.split("."))
            source = target.with_suffix(".py") if target.with_suffix(".py").exists() else target / "__init__.py"
            if not source.exists():
                continue        # an installed library
            if source == file:
                problems.append(f"{file.relative_to(ROOT)}: imports from itself")
                continue
            for alias in node.names:
                if alias.name != "*" and alias.name not in defined(source) and not (target / f"{alias.name}.py").exists():
                    problems.append(f"{file.relative_to(ROOT)}: '{alias.name}' is not in {node.module}")

    assert not problems, "\n".join(problems)