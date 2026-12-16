"""Rebuild one user's current vectors for the embedding profile in the environment."""

import argparse
import asyncio

from sqlalchemy import select

from app.core.config import get_settings
from app.db.embedding_models import KnowledgeChunkVector, MemoryVector
from app.db.models import KnowledgeChunk, KnowledgeDocument, Memory
from app.db.session import Database
from app.services.embedding_profile import current_profile, ensure_profile_registered
from app.services.embedding_service import close_embedding_client
from app.services.knowledge_service import index_document, index_memory


async def pending(db: Database, user_id: int, limit: int) -> tuple[list[int], list[int]]:
    profile = current_profile()
    async with db.session() as session:
        await ensure_profile_registered(session, profile)
        documents = await session.scalars(
            select(KnowledgeDocument.id).where(
                KnowledgeDocument.user_id == user_id,
                KnowledgeDocument.deleted_at.is_(None),
                KnowledgeDocument.status == "READY",
                select(KnowledgeChunk.id).where(
                    KnowledgeChunk.user_id == user_id,
                    KnowledgeChunk.document_id == KnowledgeDocument.id,
                    KnowledgeChunk.revision_id == KnowledgeDocument.current_revision_id,
                    ~select(KnowledgeChunkVector.chunk_id).where(
                        KnowledgeChunkVector.chunk_id == KnowledgeChunk.id,
                        KnowledgeChunkVector.profile_code == profile.code,
                    ).exists(),
                ).exists(),
            ).order_by(KnowledgeDocument.id).limit(limit)
        )
        memories = await session.scalars(
            select(Memory.id).where(
                Memory.user_id == user_id, Memory.status == "CONFIRMED", Memory.deleted_at.is_(None),
                ~select(MemoryVector.memory_id).where(
                    MemoryVector.memory_id == Memory.id, MemoryVector.profile_code == profile.code,
                ).exists(),
            ).order_by(Memory.id).limit(limit)
        )
        return list(documents), list(memories)


async def rebuild(user_id: int, limit: int) -> None:
    db = Database(get_settings())
    try:
        documents, memories = await pending(db, user_id, limit)
        for document_id in documents:
            await index_document(db, user_id, document_id)
        for memory_id in memories:
            await index_memory(db, user_id, memory_id)
        remaining_documents, remaining_memories = await pending(db, user_id, limit)
        print(f"Processed documents={len(documents)} memories={len(memories)} "
              f"pending_documents>={len(remaining_documents)} pending_memories>={len(remaining_memories)}")
    finally:
        await close_embedding_client()
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=int, required=True)
    parser.add_argument("--limit", type=int, default=100, help="maximum documents and memories per run")
    args = parser.parse_args()
    if args.user_id < 1 or not 1 <= args.limit <= 1000:
        parser.error("user ID must be positive and limit must be between 1 and 1000")
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(rebuild(args.user_id, args.limit))


if __name__ == "__main__":
    main()
