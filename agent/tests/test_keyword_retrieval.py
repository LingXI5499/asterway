"""R02：中文查询按二元词切分，关键词回退按命中数量加权而不是逐词 AND。"""

import pytest
from sqlalchemy.dialects import postgresql

from app.repositories import knowledge_repository as repository
from app.services.knowledge_service import keyword_terms


class _FakeSession:
    def __init__(self) -> None:
        self.query = None

    async def scalars(self, query):
        self.query = query
        return []


def test_chinese_sentence_is_split_into_terms() -> None:
    terms = keyword_terms('项目用什么数据库')

    assert '项目' in terms
    assert '数据库' in terms
    assert '据库' in terms
    assert '什么' not in terms
    assert '用什' in terms or '数据' in terms


def test_mixed_language_and_stopwords() -> None:
    terms = keyword_terms('Spring Boot 的数据库怎么配置')

    assert 'spring' in terms
    assert 'boot' in terms
    assert '数据库' in terms
    assert '怎么' not in terms
    assert len(terms) <= 10


@pytest.mark.asyncio
async def test_keyword_sql_scores_each_term_and_orders_by_score() -> None:
    session = _FakeSession()

    rows = await repository.keyword_chunks(session, 1, ['数据', '据库'], 5, [2])

    assert rows == []
    sql = str(session.query.compile(dialect=postgresql.dialect()))
    upper = sql.upper()
    assert upper.count('ILIKE') == 4
    assert 'CASE WHEN' in upper
    assert 'ORDER BY' in upper and 'DESC' in upper
    assert 'LIMIT' in upper
    assert 'deleted_at IS NULL' in sql