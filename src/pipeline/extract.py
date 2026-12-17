"""Extract original Markdown file contents."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from src.models import RawDocument


def extract_markdown_documents(
    docs_dir: Path,
    *,
    tenant_id: str,
    source_name: str,
) -> Iterator[RawDocument]:
    """Read Markdown documents recursively as original bytes.

    Paths are stored relative to the source directory.
    Symbolic links to files are skipped.

    Args:
        docs_dir: Root directory containing Markdown files.
        tenant_id: Tenant assigned by the importing process.
        source_name: Stable name of the logical data source.

    Yields:
        Unmodified document data with source information.

    Raises:
        ValueError: If the input directory or source
            identifiers are invalid.
    """
    root = docs_dir.resolve()

    if not root.is_dir():
        raise ValueError(f"Invalid source directory: {root}")

    if not tenant_id.strip() or not source_name.strip():
        raise ValueError(
            "Tenant ID and source name must not be empty"
        )

    for path in sorted(root.rglob("*.md")):
        if path.is_symlink() or not path.is_file():
            continue

        yield RawDocument(
            tenant_id=tenant_id.strip(),
            source_name=source_name.strip(),
            source_path=path.relative_to(root).as_posix(),
            raw_content=path.read_bytes(),
        )