"""Identifies a registered vector space independently of the chat model."""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AgentError
from app.db.embedding_models import EmbeddingProfileRow


@dataclass(frozen=True)
class EmbeddingProfile:
    provider: str
    model: str
    dimension: int
    revision: str = ""

    @property
    def code(self) -> str:
        identity = (self.provider.lower(), self.model, self.revision, self.dimension)
        if identity == ("dashscope", "text-embedding-v4", "", 1024):
            return "dashscope:text-embedding-v4:1024"
        return "v2:" + hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def current_profile() -> EmbeddingProfile:
    settings = get_settings()
    provider = (getattr(settings, "embedding_provider", "") or "").strip() or "DASHSCOPE"
    revision = getattr(settings, "embedding_revision", "").strip()
    return EmbeddingProfile(provider, settings.embedding_model, settings.embedding_dimension, revision)


def profile_unregistered() -> AgentError:
    return AgentError(409, "EMBEDDING_PROFILE_UNREGISTERED", "当前向量配置尚未登记，需要登记并重建向量")


async def ensure_profile_registered(session: AsyncSession, profile: EmbeddingProfile) -> None:
    try:
        code = await session.scalar(
            select(EmbeddingProfileRow.code).where(
                EmbeddingProfileRow.code == profile.code,
                func.lower(EmbeddingProfileRow.provider) == profile.provider.lower(),
                EmbeddingProfileRow.model == profile.model,
                EmbeddingProfileRow.revision == profile.revision,
                EmbeddingProfileRow.dimension == profile.dimension,
            )
        )
    except SQLAlchemyError as error:
        raise profile_unregistered() from error
    if code is None:
        raise profile_unregistered()
