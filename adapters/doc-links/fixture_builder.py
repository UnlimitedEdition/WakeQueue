"""Reproducible invented input for the offline documentation evaluator."""
from __future__ import annotations

import json
from pathlib import Path


def golden() -> dict:
    mark = chr(96)
    return {
        "schema_version": 1,
        "source": "synthetic",
        "files": ["README.md", "docs/guide.md", "docs/missing-snapshot.md",
                  "docs/complex.markdown", "assets/chart.svg", "LICENSE"],
        "documents": [
            {"path": "README.md", "markdown": "\n".join([
                "# Synthetic project",
                "[Guide](docs/guide.md) [License](LICENSE)",
                "[Missing](docs/absent.md)",
                "[Outside](../private.md)",
                "[External](https://example.test/reference)",
                "[Anchor](docs/guide.md#intro)",
                "[Directory](docs/)",
                "[Encoded](docs/my%20guide.md)",
                "[Omitted snapshot](docs/missing-snapshot.md)",
                mark * 3 + "text",
                "[not a link](fake-target.md)",
                mark * 3,
                "Example " + mark + "[not a link](ignore.md)" + mark,
            ])},
            {"path": "docs/guide.md", "markdown": "\n".join([
                "# Guide",
                "[Home](../README.md)",
                "[Image file](../assets/chart.svg)",
                "[Current](./guide.md)",
                "[Root escape](../../not-allowed.md)",
                "[Wrong case](Guide.md)",
            ])},
            {"path": "docs/complex.markdown", "markdown":
                "[Ordinary](guide.md)\n[Reference][key]\n\n[key]: guide.md"},
        ],
    }


def eighty() -> dict:
    docs = ["docs/target.txt", "docs/index.md"]
    return {
        "schema_version": 1,
        "source": "synthetic",
        "files": docs,
        "documents": [{"path": docs[1], "markdown": "\n".join(
            f"- [Target {index}](target.txt)" for index in range(1, 81))}],
    }


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent / "fixtures"
    for name, value in (("golden.json", golden()), ("eighty-links.json", eighty())):
        (folder / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
