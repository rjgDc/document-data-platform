"""Transform raw Markdown documents into validated search data."""

from __future__ import annotations

import re
from datetime import date

from src.embeddings.hash_provider import (
    EMBEDDING_MODEL,
    embed_text,
)
from src.models import (
    PreparedChunk,
    PreparedDocument,
    RawDocument,
)


HEADING_PATTERN = re.compile(
    r"^ {0,3}#{1,6}[ \t]+(.+?)\s*$"
)


def _parse_frontmatter(
    lines: list[str],
) -> tuple[dict[str, str], list[str]]:
    """Extract simple key-value metadata and Markdown body.

    The supported frontmatter format is intentionally limited
    to single-line key-value pairs.
    """
    if not lines or lines[0].strip() != "---":
        raise ValueError("Missing opening frontmatter delimiter")

    end = next(
        (
            index
            for index in range(1, len(lines))
            if lines[index].strip() == "---"
        ),
        None,
    )

    if end is None:
        raise ValueError("Missing closing frontmatter delimiter")

    metadata: dict[str, str] = {}

    for line in lines[1:end]:
        if not line.strip():
            continue

        key, separator, value = line.partition(":")

        key = key.strip()

        if not separator or not key:
            raise ValueError(
                f"Invalid frontmatter entry: {line}"
            )

        if key in metadata:
            raise ValueError(
                f"Duplicate metadata key: {key}"
            )

        metadata[key] = value.strip()

    return metadata, lines[end + 1:]


def _required_metadata(
    metadata: dict[str, str],
    name: str,
) -> str:
    """Return a mandatory non-empty metadata value."""
    value = metadata.get(name, "").strip()

    if not value:
        raise ValueError(
            f"Missing required metadata: {name}"
        )

    return value


def _find_title(
    metadata: dict[str, str],
    body: list[str],
    doc_id: str,
) -> str:
    """Determine the title from metadata or a Markdown heading."""
    title = metadata.get("title", "").strip()

    if title:
        return title

    for line in body:
        heading = HEADING_PATTERN.match(line)

        if heading:
            return re.sub(
                r"\s+#+$",
                "",
                heading.group(1).strip(),
            )

    return doc_id


def _split_sections(
    body: list[str],
    default_section: str,
) -> list[tuple[str, str]]:
    """Split Markdown content into non-empty heading sections."""
    sections: list[tuple[str, str]] = []

    current_section = default_section
    current_lines: list[str] = []

    for line in body:
        heading = HEADING_PATTERN.match(line)

        if heading:
            text = " ".join(
                entry.strip()
                for entry in current_lines
                if entry.strip()
            )

            if text:
                sections.append((current_section, text))

            current_section = re.sub(
                r"\s+#+$",
                "",
                heading.group(1).strip(),
            )

            current_lines = []

        else:
            current_lines.append(line)

    text = " ".join(
        entry.strip()
        for entry in current_lines
        if entry.strip()
    )

    if text:
        sections.append((current_section, text))

    return sections


def transform_document(
    document: RawDocument,
    *,
    document_key_override: str | None = None,
) -> PreparedDocument:
    """Validate and transform raw Markdown into Silver and Gold data.

    The original raw document is not modified.

    Args:
        document: Raw document containing the original bytes.
        document_key_override: Optional externally supplied
            logical document identity for legacy data sources.

    Returns:
        A validated document with searchable chunks.

    Raises:
        ValueError: If decoding, metadata validation,
            chunking or embedding generation fails.
    """
    raw_text = document.raw_content.decode("utf-8-sig")

    metadata, body = _parse_frontmatter(
        raw_text.splitlines()
    )

    doc_id = _required_metadata(metadata, "doc_id")

    tenant_id = _required_metadata(
        metadata,
        "tenant_id",
    )

    if tenant_id != document.tenant_id:
        raise ValueError(
            "Document tenant does not match import tenant"
        )

    if "allowed_groups" not in metadata:
        raise ValueError(
            "Missing required metadata: allowed_groups"
        )

    explicit_key = metadata.get("document_key", "").strip()

    if document_key_override is not None:
        override = document_key_override.strip()

        if not override:
            raise ValueError("Empty document key override")

        if explicit_key and explicit_key != override:
            raise ValueError(
                "Conflicting document key definitions"
            )

        document_key = override

    else:
        document_key = explicit_key or doc_id

    stand_date = metadata.get("stand_datum")

    if stand_date is not None:
        if date.fromisoformat(stand_date).isoformat() != stand_date:
            raise ValueError("Invalid stand_datum format")

    title = _find_title(
        metadata,
        body,
        doc_id,
    )

    normalized_metadata: dict[str, object] = dict(metadata)

    normalized_metadata["document_key"] = document_key

    normalized_metadata["allowed_groups"] = [
        group.strip()
        for group in metadata["allowed_groups"].split(",")
        if group.strip()
    ]

    sections = _split_sections(body, title)

    if not sections:
        raise ValueError("Document contains no searchable content")

    chunks = tuple(
        PreparedChunk(
            chunk_index=index,
            section=section,
            text=text,
            embedding=embed_text(f"{section} {text}"),
            embedding_model=EMBEDDING_MODEL,
        )
        for index, (section, text) in enumerate(sections)
    )

    return PreparedDocument(
        tenant_id=document.tenant_id,
        document_key=document_key,
        title=title,
        metadata=normalized_metadata,
        chunks=chunks,
    )