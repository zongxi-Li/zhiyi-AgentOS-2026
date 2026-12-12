"""Keep the maintained source guides navigable without requiring a Markdown package."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[3]
CORE = ROOT / "apps/agentOS/src"
PARTS = CORE / "components"


def test_component_guides_are_indexed():
    index = (PARTS / "README.md").read_text(encoding="utf-8")
    # environment also owns TypeScript engines and has no Python __init__.py.
    for directory in sorted(PARTS.iterdir()):
        if not directory.is_dir() or directory.name.startswith((".", "_")):
            continue
        name = directory.name
        assert f"]({name}/README.md)" in index, f"Missing component link: {name}"
        assert (directory / "README.md").read_text(encoding="utf-8").strip(), name


def test_architecture_readme_navigation():
    guides = [
        ROOT / "README.md",
        ROOT / "TEST/README.md",
        ROOT / "docs/README.md",
        ROOT / "docs/架构设计/README.md",
        ROOT / "docs/架构设计/kinlin-agentos-current-architecture.md",
        ROOT / "apps/README.md",
        ROOT / "apps/agent/app/README.md",
        ROOT / "apps/backend/src/README.md",
        ROOT / "apps/frontend/src/workbench/README.md",
        *sorted((ROOT / "apps").glob("*/README.md")),
        CORE / "README.md",
        *sorted(CORE.glob("*/README.md")),
        CORE / "runtime/orchestration/README.md",
        *sorted(PARTS.glob("*/README.md")),
        PARTS / "environment/content/README.md",
    ]
    errors = []
    for guide in guides:
        relative = guide.relative_to(ROOT)
        text = guide.read_text(encoding="utf-8")
        if guide != ROOT / "README.md" and not text.startswith("# "):
            errors.append(f"{relative}: missing title")
        # Check literal paragraph escapes in prose, preserving examples inside code.
        prose = re.sub(r"```.*?```|`[^`\n]+`", "", text, flags=re.DOTALL)
        if r"\n\n" in prose or r"\n" in text.partition("\n")[0]:
            errors.append(f"{relative}: escaped newline in Markdown")
        for target in re.findall(r"\]\(([^)\s]+)\)", prose):
            url = urlsplit(target)
            if url.scheme in {"https", "http", "mailto"} or not url.path:
                continue
            path = (guide.parent / unquote(url.path)).resolve()
            if not path.is_relative_to(ROOT) or not path.exists():
                errors.append(f"{relative}: broken local link {target}")
    assert not errors, "\n".join(errors)
