"""Chroma vector storage derived from canonical workspace records (FR-29)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
from itertools import batched
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
import threading
from typing import Any, TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.evidence_config import _get_platform_data_dir

if TYPE_CHECKING:
    from chromadb.api.client import Client as ChromaClient
    from chromadb.api.models.Collection import Collection

DEFAULT_EMBEDDING_MODEL = "deterministic-v1"
DEFAULT_EMBEDDING_DIM = 128
VERIFIED_FACT_STATES = (
    FactVerificationState.USER_VERIFIED.value,
    FactVerificationState.DOCUMENT_SUPPORTED.value,
)
FactRecord = tuple[str, dict[str, str]]
logger = logging.getLogger(__name__)


def get_default_vector_store_dir() -> Path:
    """Get the default vector store directory outside repository."""
    raw = (os.getenv("VECTOR_STORAGE_ROOT") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (_get_platform_data_dir() / "HireSteward" / "workspace" / "vector_store").resolve()


def generate_deterministic_embedding(text: str, dimension: int = DEFAULT_EMBEDDING_DIM) -> list[float]:
    """Generate a deterministic unit-normalized vector for text using n-gram feature hashing."""
    if not text:
        vec = [0.0] * dimension
        vec[0] = 1.0
        return vec

    norm_text = text.strip().lower()
    vec = [0.0] * dimension

    # Word and character 3-gram feature hashing
    tokens = norm_text.split()
    for tok in tokens:
        h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest(), 16)
        idx = h % dimension
        sign = 1.0 if ((h >> 8) & 1) else -1.0
        vec[idx] += sign

    for i in range(len(norm_text) - 2):
        trigram = norm_text[i : i + 3]
        h = int(hashlib.md5(trigram.encode("utf-8")).hexdigest(), 16)
        idx = h % dimension
        sign = 1.0 if ((h >> 4) & 1) else -1.0
        vec[idx] += sign * 0.5

    # L2 normalize
    norm = math.sqrt(sum(x * x for x in vec))
    if norm < 1e-12:
        vec[0] = 1.0
        return vec
    return [round(x / norm, 8) for x in vec]


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Calculate cosine similarity between two unit vectors (dot product)."""
    if len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    return max(-1.0, min(1.0, dot))


def _is_unit_embedding(vector: object, dimension: int) -> bool:
    if not isinstance(vector, list) or len(vector) != dimension:
        return False
    if any(type(component) not in (int, float) for component in vector):
        return False
    try:
        # A finite L2 norm near one also rejects NaN and infinite components.
        return math.isclose(math.hypot(*vector), 1.0, rel_tol=1e-6)
    except OverflowError:
        return False


class VectorIndexUnavailable(RuntimeError):
    """The local index could not complete an operation."""


class VectorIndexDamaged(VectorIndexUnavailable):
    """The derived Chroma state needs to be recreated from canonical records."""


def _embedding_hash(embedding: list[float]) -> str:
    return hashlib.sha256(struct.pack(f"<{len(embedding)}f", *embedding)).hexdigest()


def _chroma_filter(where: dict[str, Any] | None) -> dict[str, Any] | None:
    if not where:
        return None
    clauses = [{key: {"$in": value} if isinstance(value, list) else value} for key, value in where.items()]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses}


class PersistentVectorStore:
    """Single-workspace Chroma collection. PostgreSQL remains authoritative."""

    storage_engine = "chroma"

    def __init__(
        self,
        storage_dir: Path | str | None = None,
        model_id: str = DEFAULT_EMBEDDING_MODEL,
        dimension: int = DEFAULT_EMBEDDING_DIM,
        *,
        collection_name: str = "facts",
    ) -> None:
        self.storage_dir = Path(storage_dir).resolve() if storage_dir else get_default_vector_store_dir()
        self.model_id = model_id
        self.dimension = dimension
        self.collection_name = collection_name
        self._lock = threading.RLock()
        self._client: ChromaClient | None = None
        self._collection: Collection | None = None

    @property
    def chroma_dir(self) -> Path:
        try:
            name = (self.storage_dir / ".chroma-current").read_text(encoding="ascii").strip()
        except FileNotFoundError:
            name = "chroma-v1"
        except UnicodeError:
            raise VectorIndexDamaged("Chroma generation marker is invalid") from None
        if not re.fullmatch(r"chroma-v1(?:-[a-f0-9]{32})?", name):
            raise VectorIndexDamaged("Chroma generation marker is invalid")
        directory = self.storage_dir / name
        if directory.is_symlink() or directory.is_junction():
            raise VectorIndexUnavailable("Chroma storage must stay in its local vector root")
        return directory

    def _open_collection(self) -> Collection:
        if self._collection is None:
            import chromadb
            from chromadb.config import Settings

            directory = self.chroma_dir
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "posix":
                directory.chmod(0o700)
            database = directory / "chroma.sqlite3"
            if database.is_file():
                try:
                    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as connection:
                        if connection.execute("PRAGMA quick_check").fetchone() != ("ok",):
                            raise VectorIndexDamaged("Chroma storage integrity check failed")
                except sqlite3.DatabaseError as exc:
                    code = getattr(exc, "sqlite_errorcode", 0) & 255
                    if code in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
                        raise VectorIndexDamaged("Chroma storage is corrupt") from None
                    raise VectorIndexUnavailable("Chroma storage cannot be opened") from None
            if self._client is None:
                self._client = chromadb.PersistentClient(
                    path=str(directory),
                    settings=Settings(
                        _env_file=None,
                        chroma_api_impl="chromadb.api.rust.RustBindingsAPI",
                        anonymized_telemetry=False,
                        chroma_otel_collection_endpoint="",
                        chroma_otel_granularity="none",
                    ),
                )
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                configuration={"hnsw": {"space": "cosine"}},
                embedding_function=None,
            )
        return self._collection

    @contextmanager
    def _access(self) -> Iterator[Collection]:
        from chromadb.errors import ChromaError, InternalError, NotFoundError

        with self._lock:
            try:
                yield self._open_collection()
            except (InternalError, NotFoundError) as exc:
                if isinstance(exc, NotFoundError) or any(
                    word in str(exc).casefold()
                    for word in ("corrupt", "malformed", "not a database", "hnsw", "failed to load segment")
                ):
                    raise VectorIndexDamaged("Chroma collection cannot be read") from None
                raise VectorIndexUnavailable("Chroma operation failed") from None
            except (ChromaError, OSError):
                raise VectorIndexUnavailable("Chroma operation failed") from None

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None
                self._collection = None

    def quarantine(self) -> None:
        """Retire the active generation without moving files held open by Chroma."""
        with self._lock:
            self.close()
            generation = uuid4().hex
            pending = self.storage_dir / f".chroma-current-{generation}"
            try:
                self.storage_dir.mkdir(parents=True, exist_ok=True)
                pending.write_text(f"chroma-v1-{generation}\n", encoding="ascii")
                pending.replace(self.storage_dir / ".chroma-current")
            except OSError:
                raise VectorIndexUnavailable("Chroma recovery generation cannot be selected") from None

    def get(
        self,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if ids == [] or (where and any(value == [] for value in where.values())):
            return {"ids": [], "documents": [], "embeddings": [], "metadatas": []}
        with self._access() as collection:
            result = collection.get(ids=ids, where=_chroma_filter(where),
                                    include=["documents", "embeddings", "metadatas"])
        vectors = result["embeddings"]
        return {
            "ids": result["ids"],
            "documents": result["documents"] or [],
            "embeddings": vectors.tolist() if vectors is not None else [],
            "metadatas": result["metadatas"] or [],
        }

    def _write(
        self, collection: Collection, ids: list[str], documents: list[str],
        embeddings: list[list[float]] | None, metadatas: list[dict[str, Any]] | None,
    ) -> None:
        vectors = embeddings if embeddings is not None else [
            generate_deterministic_embedding(document, self.dimension) for document in documents
        ]
        if not (len(ids) == len(documents) == len(vectors)) or (
            metadatas is not None and len(metadatas) != len(ids)
        ):
            raise ValueError("Vector IDs, documents, embeddings and metadata must align")
        if not all(_is_unit_embedding(vector, self.dimension) for vector in vectors):
            raise ValueError("Expected normalized embeddings of the configured dimension")
        now = datetime.now(timezone.utc).isoformat()
        metadata = [
            {
                **(metadatas[index] if metadatas else {}),
                "source_content_hash": hashlib.sha256(document.encode("utf-8")).hexdigest(),
                "embedding_hash": _embedding_hash(vectors[index]),
                "model_id": self.model_id,
                "dimension": self.dimension,
                "normalized": True,
                "updated_at": now,
            }
            for index, document in enumerate(documents)
        ]
        for start in range(0, len(ids), 256):
            window = slice(start, start + 256)
            collection.upsert(ids=ids[window], documents=documents[window],
                              embeddings=vectors[window], metadatas=metadata[window])

    def add(
        self,
        ids: list[str],
        documents: list[str],
        embeddings: list[list[float]] | None = None,
        metadatas: list[dict[str, Any]] | None = None,
        *,
        replace_collection: bool = False,
    ) -> None:
        if not ids and not replace_collection:
            return
        with self._access() as collection:
            obsolete = set(collection.get(include=[])["ids"]) - set(ids) if replace_collection else set()
            self._write(collection, ids, documents, embeddings, metadatas)
            for group in batched(sorted(obsolete), 256):
                collection.delete(ids=list(group))

    def reconcile(self, records: dict[str, FactRecord], *, prune: bool = True) -> None:
        """Update changed records and remove IDs absent from the canonical set."""
        with self._access() as collection:
            if prune:
                stored = self.get()
            else:
                stored = {key: [] for key in ("ids", "documents", "embeddings", "metadatas")}
                for group in batched(records, 256):
                    for key, items in self.get(ids=list(group)).items():
                        stored[key].extend(items)
            valid = set()
            for key, document, metadata, embedding in zip(
                stored["ids"], stored["documents"], stored["metadatas"], stored["embeddings"],
            ):
                record = records.get(key)
                if (
                    record is not None and document == record[0] and isinstance(metadata, dict)
                    and metadata.get("model_id") == self.model_id and metadata.get("dimension") == self.dimension
                    and metadata.get("normalized") is True
                    and metadata.get("source_content_hash") == hashlib.sha256(document.encode("utf-8")).hexdigest()
                    and all(metadata.get(name) == value for name, value in record[1].items())
                    and _is_unit_embedding(embedding, self.dimension)
                    and metadata.get("embedding_hash") == _embedding_hash(embedding)
                ):
                    valid.add(key)
            changed = [key for key in records if key not in valid]
            self._write(collection, changed, [records[key][0] for key in changed], None,
                        [records[key][1] for key in changed])
            if prune:
                for group in batched(sorted(set(stored["ids"]) - records.keys()), 256):
                    collection.delete(ids=list(group))

    def query(
        self,
        query_embeddings: list[list[float]] | None = None,
        query_texts: list[str] | None = None,
        n_results: int = 10,
        where: dict[str, Any] | None = None,
        *,
        ids: list[str] | None = None,
    ) -> dict[str, Any]:
        vectors = query_embeddings or [
            generate_deterministic_embedding(text, self.dimension) for text in (query_texts or [])
        ]
        if not vectors or n_results <= 0 or ids == [] or (where and any(value == [] for value in where.values())):
            return {key: [[] for _ in (vectors or [[]])] for key in ("ids", "documents", "metadatas", "distances")}
        with self._access() as collection:
            result = collection.query(
                query_embeddings=vectors, n_results=n_results, where=_chroma_filter(where), ids=ids,
                include=["documents", "metadatas", "distances"],
            )
        return dict(result)

    def delete(self, ids: list[str] | None = None, where: dict[str, Any] | None = None) -> None:
        if not ids and not where:
            return
        with self._access() as collection:
            if ids:
                for group in batched(ids, 256):
                    collection.delete(ids=list(group))
            elif not any(value == [] for value in where.values()):
                collection.delete(where=_chroma_filter(where))

    def count(self) -> int:
        with self._access() as collection:
            return collection.count()

    def wipe(self) -> None:
        self.add(ids=[], documents=[], replace_collection=True)

def _fact_to_document_text(fact: CandidateFact) -> str:
    """Format a CandidateFact into a search-optimized text representation."""
    val = fact.value_json or {}
    fact_type = fact.fact_type

    if isinstance(val, dict):
        if fact_type == "SKILL":
            name = val.get("name") or val.get("skill") or val.get("text") or ""
            cat = f" ({val.get('category')})" if val.get("category") else ""
            years = f" - {val.get('years')} years" if val.get("years") else ""
            return f"Skill: {name}{cat}{years}".strip()
        if fact_type == "EMPLOYMENT":
            title = val.get("title") or val.get("role") or ""
            emp = val.get("employer") or val.get("organization") or val.get("company") or ""
            summary = val.get("summary") or val.get("description") or ""
            return f"Employment: {title} at {emp}. {summary}".strip()
        if fact_type == "PROJECT":
            name = val.get("name") or val.get("title") or ""
            desc = val.get("description") or val.get("summary") or ""
            raw_skills = val.get("technologies") or val.get("skills") or []
            skills = ", ".join(map(str, raw_skills)) if isinstance(raw_skills, list) else str(raw_skills)
            tech_part = f" Technologies: {skills}." if skills else ""
            return f"Project: {name}. {desc}{tech_part}".strip()
        if fact_type == "EDUCATION":
            cred = val.get("credential") or val.get("degree") or ""
            inst = val.get("institution") or val.get("school") or ""
            field_study = f" in {val.get('field_of_study')}" if val.get("field_of_study") else ""
            return f"Education: {cred}{field_study} from {inst}.".strip()
        if fact_type == "CERTIFICATION":
            name = val.get("name") or ""
            issuer = f" by {val.get('issuer')}" if val.get("issuer") else ""
            return f"Certification: {name}{issuer}.".strip()

        # Fallback to flattened key-values
        return f"{fact_type}: " + " ".join(f"{k}: {v}" for k, v in val.items() if isinstance(v, (str, int, float)))
    return f"{fact_type}: {val}"


class VectorSyncService:
    """Service synchronizing PostgreSQL CandidateFact records with the persistent vector store."""

    def __init__(self, vector_store: PersistentVectorStore | None = None) -> None:
        self.vector_store = vector_store or PersistentVectorStore()

    @staticmethod
    def _record(fact: CandidateFact) -> FactRecord:
        return _fact_to_document_text(fact), {
            "fact_id": fact.id,
            "fact_type": fact.fact_type,
            "verification_state": fact.verification_state,
            "value_hash": fact.value_hash,
        }

    def _replace_records(self, records: dict[str, FactRecord]) -> int:
        self.vector_store.add(
            ids=list(records),
            documents=[document for document, _ in records.values()],
            metadatas=[metadata for _, metadata in records.values()],
            replace_collection=True,
        )
        return len(records)

    def _reconcile(self, records: dict[str, FactRecord]) -> None:
        try:
            self.vector_store.reconcile(records)
        except VectorIndexDamaged:
            self.vector_store.quarantine()
            self._replace_records(records)

    def query_verified_facts(
        self, facts: list[CandidateFact], question: str, limit: int, *, permitted_ids: set[str] | None = None,
    ) -> dict[str, float]:
        """Reconcile the derived index and return distances consistent with these canonical facts."""
        records = {
            fact.id: self._record(fact) for fact in facts if fact.verification_state in VERIFIED_FACT_STATES
        }
        with self.vector_store._lock:
            self._reconcile(records)
            if not records:
                return {}
            query_ids = sorted(permitted_ids.intersection(records)) if permitted_ids is not None else None
            try:
                result = self.vector_store.query(query_texts=[question], n_results=limit, ids=query_ids)
            except VectorIndexDamaged:
                self.vector_store.quarantine()
                self._replace_records(records)
                result = self.vector_store.query(query_texts=[question], n_results=limit, ids=query_ids)
        distances = {}
        for fact_id, document, metadata, distance in zip(
            result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0],
        ):
            # Another request can replace the index after our comparison. Treat its vectors as hints.
            record = records.get(fact_id)
            if record is not None and document == record[0] and isinstance(metadata, dict) and all(
                metadata.get(key) == value for key, value in record[1].items()
            ):
                distances[fact_id] = distance
        return distances

    def sync_fact(self, session: Session, fact_id: str) -> bool:
        """Synchronize a single CandidateFact with the vector index.

        - If USER_VERIFIED or DOCUMENT_SUPPORTED: index / upsert into vector store.
        - If REJECTED or SUPERSEDED: remove from vector store.
        - Returns True if indexed, False if removed/skipped.
        """
        with self.vector_store._lock:
            fact = session.get(CandidateFact, fact_id, populate_existing=True)
            if fact is None or fact.verification_state not in VERIFIED_FACT_STATES:
                self.vector_store.delete(ids=[fact_id])
                return False
            doc_text, meta = self._record(fact)
            self.vector_store.add(ids=[fact.id], documents=[doc_text], metadatas=[meta])
            return True

    def rebuild_from_postgres(self, session: Session) -> int:
        """Full rebuild repopulating index from PostgreSQL state without data loss.

        Loads all active DOCUMENT_SUPPORTED and USER_VERIFIED CandidateFacts.
        Replaces the collection only after reading and preparing the canonical facts.
        Returns total count of facts indexed.
        """
        with self.vector_store._lock:
            records = self._load_records(session)
            try:
                return self._replace_records(records)
            except VectorIndexDamaged:
                self.vector_store.quarantine()
                return self._replace_records(records)

    def _load_records(self, session: Session) -> dict[str, FactRecord]:
        query = (
            select(CandidateFact)
            .where(CandidateFact.verification_state.in_(VERIFIED_FACT_STATES))
            .order_by(CandidateFact.created_at, CandidateFact.id)
            .execution_options(populate_existing=True)
        )
        return {fact.id: self._record(fact) for fact in session.scalars(query)}

    def check_and_recover_index(self, session: Session) -> bool:
        """Verify vector index integrity; if corrupted or missing records, trigger full rebuild.

        Returns True if index is healthy/recovered.
        """
        try:
            with self.vector_store._lock:
                self._reconcile(self._load_records(session))
            return True
        except Exception:
            return False


# Global singleton instances
vector_store = PersistentVectorStore()
vector_sync_service = VectorSyncService(vector_store)
