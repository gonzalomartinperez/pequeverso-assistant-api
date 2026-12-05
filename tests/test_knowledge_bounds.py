"""Exact messages and inclusive boundaries of the public knowledge value objects."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Any

import pytest

from app.domain import knowledge as k
from app.domain.knowledge import (
    ChunkKind,
    EmbeddingSpec,
    EntityKind,
    KnowledgeChunk,
    KnowledgeCorpus,
    KnowledgeEntity,
    KnowledgeHit,
    KnowledgeRelation,
    KnowledgeRevision,
    ProjectionStamp,
    RelationKind,
    RetrievalStrategy,
    validate_vector,
)
from tests.test_knowledge_values import corpus

SPEC = EmbeddingSpec("fixture", "hash64-v1", 64)


def _chunk(text: str = "ok", **changes: Any) -> KnowledgeChunk:
    base = {
        "id": "c",
        "kind": ChunkKind.DOCUMENT,
        "source_id": "s",
        "title": "t",
        "text": text,
        "url": "https://pequeverso.com/",
        "product_ids": (),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "source_pointer": "/p",
    }
    return KnowledgeChunk(**{**base, **changes})


def test_limits_are_the_documented_constants() -> None:
    assert k.MAX_PUBLIC_BODY_BYTES == 1_048_576
    assert k.MAX_KNOWLEDGE_CHUNKS == 2048
    assert k.MAX_KNOWLEDGE_ENTITIES == 4096
    assert k.MAX_KNOWLEDGE_RELATIONS == 8192
    assert k.MAX_CHUNK_TEXT_BYTES == 2_097_152
    assert {p.value for p in k.EmbeddingPurpose} == {"index", "query"}
    assert {p.value for p in RetrievalStrategy} == {"lexical", "vector", "graph"}


def test_supported_embedding_identities_and_vector_checks() -> None:
    EmbeddingSpec("openai", "text-embedding-3-small", 1536)
    with pytest.raises(ValueError, match=r"^unsupported embedding identity$"):
        EmbeddingSpec("fixture", "hash64-v1", 63)
    message = r"^embedding must match its declared dimensions and contain finite values$"
    with pytest.raises(ValueError, match=message):
        validate_vector((1.0,) * 63, SPEC)
    with pytest.raises(ValueError, match=message):
        validate_vector((1.0,) * 65, SPEC)
    with pytest.raises(ValueError, match=message):
        validate_vector((1.0,) * 63 + (float("-inf"),), SPEC)
    with pytest.raises(ValueError, match=r"^cosine embeddings require a finite nonzero norm$"):
        validate_vector((0.0,) * 64, SPEC)
    # Finite components whose norm overflows are rejected too.
    with pytest.raises(ValueError, match=r"^cosine embeddings require a finite nonzero norm$"):
        validate_vector((1e308,) * 64, SPEC)
    validate_vector((0.0,) * 63 + (-1e-300,), SPEC)


def test_revision_validates_every_fingerprint_and_the_source_revision() -> None:
    sha = "a" * 64
    ok = KnowledgeRevision(sha, sha, "b" * 40, "p1", SPEC)
    msg = r"^knowledge fingerprints must be sha256 values$"
    for bad in ("a" * 63, "a" * 65, "A" * 64, "a" * 64 + "\n", ""):
        with pytest.raises(ValueError, match=msg):
            replace(ok, version=bad)
        with pytest.raises(ValueError, match=msg):
            replace(ok, catalog_sha256=bad)
    rev = r"^knowledge requires an exact source revision and parser version$"
    for bad in ("b" * 39, "b" * 41, "B" * 40, "b" * 40 + "\n"):
        with pytest.raises(ValueError, match=rev):
            replace(ok, source_revision=bad)
    with pytest.raises(ValueError, match=rev):
        replace(ok, parser_version="")


def test_chunk_identity_and_byte_budget_are_exact() -> None:
    for field in ("id", "source_id", "source_pointer"):
        with pytest.raises(ValueError, match=r"^a chunk requires stable source identity$"):
            _chunk(**{field: ""})
    assert len(_chunk("a" * 8000).text) == 8000
    with pytest.raises(ValueError, match=r"^a chunk must contain at most 8000 UTF-8 bytes$"):
        _chunk("a" * 8001)
    with pytest.raises(ValueError, match=r"^a chunk must contain at most 8000 UTF-8 bytes$"):
        _chunk("")
    with pytest.raises(ValueError, match=r"^chunk content hash mismatch$"):
        _chunk("ok", sha256="0" * 64)


def test_corpus_counts_bytes_and_structure_boundaries() -> None:
    base = corpus()
    body_ok = b"x" * k.MAX_PUBLIC_BODY_BYTES
    revision = replace(base.revision, catalog_sha256=hashlib.sha256(body_ok).hexdigest())
    assert replace(base, catalog_body=body_ok, revision=revision).catalog_body == body_ok
    bounds = r"^public knowledge exceeds its ingestion bounds$"
    # Total chunk text is summed in bytes against the inclusive cap.
    chunks = tuple(_chunk("a" * 8000, id=f"c{n}", sha256=_sha("a" * 8000)) for n in range(263))
    entity = KnowledgeEntity("e", EntityKind.PRODUCT, "E", ("c0",))
    with pytest.raises(ValueError, match=bounds):
        replace(base, chunks=chunks, entities=(entity,), relations=())
    ok_chunks = chunks[:262]
    assert sum(len(c.text) for c in ok_chunks) <= k.MAX_CHUNK_TEXT_BYTES
    replace(base, chunks=ok_chunks, entities=(entity,), relations=())
    # Counts: the cap itself is accepted, one more is rejected.
    many = tuple(_chunk("t", id=f"c{n}", sha256=_sha("t")) for n in range(k.MAX_KNOWLEDGE_CHUNKS))
    replace(base, chunks=many, entities=(entity,), relations=())
    with pytest.raises(ValueError, match=bounds):
        replace(
            base,
            chunks=(*many, _chunk("t", id="extra", sha256=_sha("t"))),
            entities=(entity,),
            relations=(),
        )
    ents = tuple(
        KnowledgeEntity(f"e{n}", EntityKind.TOPIC, "E", ("c0",))
        for n in range(k.MAX_KNOWLEDGE_ENTITIES)
    )
    replace(base, chunks=many[:1], entities=ents, relations=())
    with pytest.raises(ValueError, match=bounds):
        replace(base, chunks=many[:1], entities=(*ents, replace(ents[0], id="x")), relations=())


def test_relation_count_cap_is_inclusive() -> None:
    base = corpus()
    chunk_id = base.chunks[0].id
    subjects = tuple(
        KnowledgeEntity(f"p{n}", EntityKind.PRODUCT, "P", (chunk_id,)) for n in range(2)
    )
    res = base.entities[1]
    relations = tuple(
        KnowledgeRelation(f"p{n % 2}", RelationKind.INCLUDES, res.id, chunk_id, f"/r/{n}")
        for n in range(k.MAX_KNOWLEDGE_RELATIONS + 1)
    )
    entities = (*subjects, res)
    replace(base, entities=entities, relations=relations[:-1])
    with pytest.raises(ValueError, match=r"^public knowledge exceeds its ingestion bounds$"):
        replace(base, entities=entities, relations=relations)


def test_corpus_identity_rules_have_their_own_messages() -> None:
    base = corpus()
    chunk = base.chunks[0]
    with pytest.raises(
        ValueError, match=r"^knowledge chunks must be nonempty and uniquely identified$"
    ):
        replace(base, chunks=())
    with pytest.raises(
        ValueError, match=r"^knowledge chunks must be nonempty and uniquely identified$"
    ):
        replace(base, chunks=(chunk, chunk))
    entity_msg = r"^knowledge entity ids must be nonempty and unique$"
    with pytest.raises(ValueError, match=entity_msg):
        replace(base, entities=(), relations=())
    with pytest.raises(ValueError, match=entity_msg):
        replace(base, entities=(base.entities[0], base.entities[0]), relations=())
    with pytest.raises(ValueError, match=entity_msg):
        replace(base, entities=(replace(base.entities[0], id=""), base.entities[1]), relations=())
    with pytest.raises(ValueError, match=r"^entity evidence must belong to this corpus$"):
        replace(
            base,
            entities=(replace(base.entities[0], supporting_chunk_ids=("zz",)), base.entities[1]),
        )
    with pytest.raises(ValueError, match=r"^knowledge relationships must be unique$"):
        replace(base, relations=base.relations * 2)


def test_every_relation_predicate_needs_its_own_target_kind() -> None:
    base = corpus()
    chunk_id = base.chunks[0].id
    targets = {
        RelationKind.INCLUDES: EntityKind.RESOURCE,
        RelationKind.HAS_DOCUMENT: EntityKind.DOCUMENT,
        RelationKind.HAS_LINK: EntityKind.LINK,
        RelationKind.HAS_TOPIC: EntityKind.TOPIC,
    }
    msg = r"^relationship evidence must belong to this corpus$"
    for predicate, kind in targets.items():
        entities = (
            base.entities[0],
            KnowledgeEntity("target", kind, "T", (chunk_id,)),
            KnowledgeEntity("wrong", EntityKind.PRODUCT, "W", (chunk_id,)),
        )

        def relation(
            subject: str, obj: str, predicate: RelationKind = predicate
        ) -> KnowledgeRelation:
            return KnowledgeRelation(subject, predicate, obj, chunk_id, "/x")

        replace(base, entities=entities, relations=(relation("product:kit", "target"),))
        for subject, obj in (
            ("product:kit", "wrong"),
            ("product:kit", "missing"),
            ("target", "target"),
        ):
            with pytest.raises(ValueError, match=msg):
                replace(base, entities=entities, relations=(relation(subject, obj),))


def test_projection_stamp_bounds_are_inclusive_per_count() -> None:
    top = (k.MAX_KNOWLEDGE_CHUNKS, k.MAX_KNOWLEDGE_ENTITIES, k.MAX_KNOWLEDGE_RELATIONS)
    ProjectionStamp("b" * 64, "c" * 64, *top)
    ProjectionStamp("b" * 64, "c" * 64, 0, 0, 0)
    msg = r"^projection counts must be bounded nonnegative integers$"
    for index, maximum in enumerate(top):
        for bad in (-1, maximum + 1, 1.0):
            counts = [1, 1, 1]
            counts[index] = bad
            with pytest.raises(ValueError, match=msg):
                ProjectionStamp("b" * 64, "c" * 64, *counts)
    for field in ("version", "catalog_sha256"):
        with pytest.raises(ValueError, match=r"^projections require exact knowledge fingerprints$"):
            replace(ProjectionStamp("b" * 64, "c" * 64, 1, 1, 1), **{field: "z"})


def test_hit_rules_cover_every_field() -> None:
    ok = KnowledgeHit("b" * 64, "chunk", "a" * 64, 0.5, RetrievalStrategy.LEXICAL)
    assert ok.relations == ()
    msg = r"^retrieval hits require versioned content fingerprints$"
    with pytest.raises(ValueError, match=msg):
        replace(ok, sha256="nope")
    with pytest.raises(ValueError, match=msg):
        replace(ok, version="a" * 64 + "\n")
    stable = r"^retrieval hits require stable ids and finite scores$"
    with pytest.raises(ValueError, match=stable):
        replace(ok, chunk_id="")
    with pytest.raises(ValueError, match=stable):
        replace(ok, score=float("inf"))
    assert replace(ok, score=-3.0).score == -3.0
    assert KnowledgeCorpus is not None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
