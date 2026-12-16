from typing import Any, ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


class EmbeddingProfileRow(Base):
    __tablename__ = "embedding_profile"
    __table_args__: ClassVar[dict[str, str]] = {"schema": "agent"}

    code: Mapped[str] = mapped_column(String(100), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    revision: Mapped[str] = mapped_column(String(100), nullable=False, server_default="")
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)


class KnowledgeChunkVector(Base):
    __tablename__ = "knowledge_chunk_vector"
    __table_args__: ClassVar[dict[str, str]] = {"schema": "agent"}

    chunk_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("agent.knowledge_chunk.id", ondelete="CASCADE"), primary_key=True
    )
    profile_code: Mapped[str] = mapped_column(
        String(100), ForeignKey("agent.embedding_profile.code"), primary_key=True
    )
    vector_value: Mapped[Any] = mapped_column(Vector(1024), nullable=False)


class MemoryVector(Base):
    __tablename__ = "memory_vector"
    __table_args__: ClassVar[dict[str, str]] = {"schema": "agent"}

    memory_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("agent.memory.id", ondelete="CASCADE"), primary_key=True
    )
    profile_code: Mapped[str] = mapped_column(
        String(100), ForeignKey("agent.embedding_profile.code"), primary_key=True
    )
    vector_value: Mapped[Any] = mapped_column(Vector(1024), nullable=False)
