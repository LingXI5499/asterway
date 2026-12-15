# 从当前用户的已确认记忆和知识文档中检索相关片段。
# 知识检索与来源引用：向量优先、关键词降级，结果只作为背景资料注入。
# 检索状态与内容一起返回，避免把“未选库 / 无匹配 / 降级 / 故障”混成同一种空结果。

import logging
from dataclasses import dataclass
from enum import Enum

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db.knowledge_models import KnowledgeBase
from app.db.models import KnowledgeDocument
from app.db.session import Database
from app.services import knowledge_service

logger = logging.getLogger(__name__)


class RetrievalStatus(str, Enum):
    """本轮检索的确定状态，写入轮次元数据并驱动提示语。"""

    NOT_SELECTED = 'NOT_SELECTED'
    HIT = 'HIT'
    DEGRADED = 'DEGRADED'
    NO_MATCH = 'NO_MATCH'
    ERROR = 'ERROR'


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: int
    revision_id: int
    chunk_id: int
    page_number: int | None
    heading: str | None
    title: str
    chunk_no: int
    content: str
    score: float

    knowledge_base_id: int | None = None
    knowledge_base_name: str = ''


@dataclass(frozen=True)
class RetrievalOutcome:
    status: RetrievalStatus
    chunks: tuple[RetrievedChunk, ...] = ()
    detail: str | None = None
    block: str | None = None

    @property
    def has_evidence(self) -> bool:
        return bool(self.chunks)


async def retrieve_outcome(db: Database, user_id: int, query: str, knowledge_base_ids: list[int] | None = None) -> RetrievalOutcome:
    if not knowledge_base_ids:
        return RetrievalOutcome(RetrievalStatus.NOT_SELECTED)
    if not query.strip():
        return RetrievalOutcome(RetrievalStatus.NO_MATCH, detail='empty_query')
    settings = get_settings()
    try:
        scored, vector_failed = await knowledge_service.search_chunks_ranked(db, user_id, query, settings.agent_retrieval_max_chunks, knowledge_base_ids)
    except SQLAlchemyError:
        logger.warning('agent_retrieval_unavailable user=%s', user_id)
        return RetrievalOutcome(RetrievalStatus.ERROR, detail='search_failed')
    if not scored:
        status = RetrievalStatus.DEGRADED if vector_failed else RetrievalStatus.NO_MATCH
        return RetrievalOutcome(status, detail='vector_failed_no_match' if vector_failed else 'no_chunk')
    document_ids = list({chunk.document_id for chunk, _ in scored})
    try:
        async with db.session() as session:
            rows = await session.execute(select(KnowledgeDocument, KnowledgeBase.name).join(KnowledgeBase,
                KnowledgeBase.id == KnowledgeDocument.knowledge_base_id).where(
                KnowledgeDocument.user_id == user_id, KnowledgeDocument.id.in_(document_ids),
                KnowledgeDocument.knowledge_base_id.in_(knowledge_base_ids), KnowledgeDocument.deleted_at.is_(None),
                KnowledgeDocument.status == 'READY', KnowledgeBase.user_id == user_id, KnowledgeBase.deleted_at.is_(None)))
            documents = {row.id: (row.title, row.knowledge_base_id, base_name) for row, base_name in rows}
    except SQLAlchemyError:
        logger.warning('agent_retrieval_document_lookup_failed user=%s', user_id)
        return RetrievalOutcome(RetrievalStatus.ERROR, detail='document_lookup_failed')
    chunks = tuple(RetrievedChunk(document_id=chunk.document_id, revision_id=chunk.revision_id, chunk_id=chunk.id,
        page_number=chunk.page_number, heading=chunk.heading, title=documents[chunk.document_id][0],
        chunk_no=chunk.chunk_no, content=chunk.content, score=score,
        knowledge_base_id=documents[chunk.document_id][1], knowledge_base_name=documents[chunk.document_id][2])
        for chunk, score in scored if chunk.content.strip() and chunk.document_id in documents)
    if not chunks:
        status = RetrievalStatus.DEGRADED if vector_failed else RetrievalStatus.NO_MATCH
        return RetrievalOutcome(status, detail='filtered')
    status = RetrievalStatus.DEGRADED if vector_failed else RetrievalStatus.HIT
    return RetrievalOutcome(status, chunks, detail='vector_failed_keyword_hit' if vector_failed else None)


async def retrieve(db: Database, user_id: int, query: str, knowledge_base_ids: list[int] | None = None) -> list[RetrievedChunk]:
    """兼容入口：只返回片段，状态请使用 retrieve_outcome。"""
    outcome = await retrieve_outcome(db, user_id, query, knowledge_base_ids)
    return list(outcome.chunks)


TRUNCATION_MARK = '\n…（片段已截断）'
MIN_TRUNCATED_BODY = 60


def _header(index: int, chunk: RetrievedChunk) -> str:
    return f'[资料{index}｜来源：{chunk.title}｜第{chunk.chunk_no + 1}段]\n'


def _cite(metadata: dict | None, index: int, chunk: RetrievedChunk, excerpt: str, truncated: bool) -> None:
    if metadata is None:
        return
    metadata.setdefault('citations', []).append({'label': f'资料{index}', 'documentId': str(chunk.document_id), 'knowledgeBaseId': str(chunk.knowledge_base_id), 'knowledgeBaseName': chunk.knowledge_base_name, 'revisionId': str(chunk.revision_id), 'chunkId': str(chunk.chunk_id), 'title': chunk.title, 'pageNumber': chunk.page_number, 'heading': chunk.heading, 'chunkNo': chunk.chunk_no, 'excerpt': excerpt[:400], 'truncated': truncated})


async def context_outcome(db: Database, user_id: int, query: str, *, max_chars: int | None=None, metadata: dict | None=None, knowledge_base_ids: list[int] | None=None) -> RetrievalOutcome:
    if not query.strip():
        return RetrievalOutcome(RetrievalStatus.NO_MATCH, detail='empty_query')
    settings = get_settings()
    budget = max_chars if max_chars is not None else settings.agent_retrieval_max_chars
    outcome = await retrieve_outcome(db, user_id, query, knowledge_base_ids)
    if not outcome.chunks:
        return outcome
    lines: list[str] = []
    used = 0
    oversized: list[RetrievedChunk] = []
    for chunk in outcome.chunks:
        body = chunk.content.strip()
        line = _header(len(lines) + 1, chunk) + body
        if used + len(line) + 2 > budget:
            # 先跳过超预算片段，继续尝试后续更短候选，避免因头部片段过长丢掉全部证据。
            oversized.append(chunk)
            continue
        lines.append(line)
        _cite(metadata, len(lines), chunk, body, False)
        used += len(line) + 2
    if not lines and oversized:
        # 所有候选都超预算时，对排名最高的片段做安全截断，引用与注入内容保持一致。
        chunk = oversized[0]
        header = _header(1, chunk)
        room = budget - len(header) - 2 - len(TRUNCATION_MARK)
        if room >= MIN_TRUNCATED_BODY:
            body = chunk.content.strip()[:room] + TRUNCATION_MARK
            lines.append(header + body)
            _cite(metadata, 1, chunk, body, True)
    if not lines:
        # 有候选但预算放不下：明确告知，不能当作“没有资料”。
        return RetrievalOutcome(outcome.status, outcome.chunks, detail='budget_exceeded', block=None)
    detail = 'truncated' if any(line.endswith(TRUNCATION_MARK) for line in lines) else outcome.detail
    return RetrievalOutcome(outcome.status, outcome.chunks, detail=detail, block='\n\n'.join(lines))


async def context_block(db: Database, user_id: int, query: str, *, max_chars: int | None=None, metadata: dict | None=None, knowledge_base_ids: list[int] | None=None) -> str | None:
    """兼容入口：只返回文本块，状态请使用 context_outcome。"""
    outcome = await context_outcome(db, user_id, query, max_chars=max_chars, metadata=metadata, knowledge_base_ids=knowledge_base_ids)
    return outcome.block