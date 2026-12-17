"""Deterministic hash-based text embeddings."""

from __future__ import annotations

import hashlib
import math
import re


EMBEDDING_DIMENSIONS = 64
EMBEDDING_MODEL = "hash:64"


def embed_text(text: str) -> tuple[float, ...]:
    """Generate a normalized 64-dimensional hash embedding.

    This deterministic lexical representation is not a
    trained semantic embedding model.

    Args:
        text: Input text to encode.

    Returns:
        A normalized vector with 64 dimensions.

    Raises:
        ValueError: If no non-zero embedding can be generated.
    """
    vector = [0.0] * EMBEDDING_DIMENSIONS

    tokens = re.findall(
        r"[A-Za-zÄÖÜäöüß0-9]{3,}",
        text.lower(),
    )

    for token in tokens:
        for gram in {token, token[:5]}:
            digest = hashlib.blake2b(
                gram.encode("utf-8"),
                digest_size=8,
            ).digest()

            index = (
                int.from_bytes(digest[:4], "little")
                % EMBEDDING_DIMENSIONS
            )

            sign = 1.0 if digest[4] % 2 == 0 else -1.0

            vector[index] += sign

    norm = math.sqrt(sum(value * value for value in vector))

    if norm == 0:
        raise ValueError("Cannot generate a non-zero embedding")

    return tuple(
        round(value / norm, 6)
        for value in vector
    )