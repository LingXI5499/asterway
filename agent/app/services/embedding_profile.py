"""R03：向量空间 profile 标识与登记校验。

向量的身份由 provider/model/dimension 共同决定（model 名称已包含版本，如 text-embedding-v4）。
- 写入与检索都从 `current_profile()` 取同一份标识，不再在查询里硬编码模型名称或 1024 维。
- 检索前要求该 profile 已登记在 `agent.embedding_profile`；未登记（例如只改了 provider 但
  没有重建索引）时拒绝向量检索并交由关键词回退，不推测旧向量身份、不混用不同向量空间。
- 不修改数据库结构，不自动回填或重建索引。
"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.errors import AgentError


@dataclass(frozen=True)
class EmbeddingProfile:
    provider: str
    model: str
    dimension: int

    @property
    def code(self) -> str:
        return f'{self.provider.lower()}:{self.model}:{self.dimension}'


def current_profile() -> EmbeddingProfile:
    settings = get_settings()
    provider = (getattr(settings, 'embedding_provider', '') or 'DASHSCOPE').strip() or 'DASHSCOPE'
    return EmbeddingProfile(provider=provider, model=settings.embedding_model, dimension=settings.embedding_dimension)


def profile_unregistered() -> AgentError:
    return AgentError(409, 'EMBEDDING_PROFILE_UNREGISTERED', '当前向量配置尚未登记，旧向量需要重建后才能检索')


async def ensure_profile_registered(session, profile: EmbeddingProfile) -> None:
    """profile 未在 agent.embedding_profile 登记时拒绝向量检索（标记待重建，不推测身份）。"""
    try:
        row = (
            await session.execute(
                text(
                    'SELECT 1 FROM agent.embedding_profile '
                    'WHERE lower(provider) = lower(:provider) AND model = :model AND dimension = :dimension LIMIT 1'
                ),
                {'provider': profile.provider, 'model': profile.model, 'dimension': profile.dimension},
            )
        ).first()
    except SQLAlchemyError as error:
        raise profile_unregistered() from error
    if row is None:
        raise profile_unregistered()


def pending_rebuild_reason(profile: EmbeddingProfile) -> str:
    """用于状态说明：该 profile 对应的旧向量需要重建（不修改数据）。"""
    return f'profile={profile.code} unregistered'