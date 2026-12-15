"""C02：向量无命中时，相关事实应能通过关键词回退召回，无关事实不得进入上下文。"""

from types import SimpleNamespace

from app.services.memory_service import (
    _memory_keywords,
    _rank_by_keywords,
    _select_context_rows,
)


def _memory(memory_id: int, kind: str, content: str):
    return SimpleNamespace(id=memory_id, kind=kind, content=content)


def test_keywords_split_chinese_runs_and_drop_stopwords() -> None:
    keywords = _memory_keywords("我的项目用什么数据库？")

    assert "项目" in keywords
    assert "数据" in keywords
    assert "据库" in keywords
    assert "我的" not in keywords
    assert "什么" not in keywords


def test_fallback_recalls_related_fact_without_unrelated_noise() -> None:
    rows = [
        _memory(1, "FACT", "项目使用 PostgreSQL 17 作为主数据库"),
        _memory(2, "FACT", "用户喜欢喝美式咖啡"),
        _memory(3, "PREFERENCE", "回答尽量简洁"),
        _memory(4, "GOAL_CONTEXT", "目标是春节前完成作品集"),
    ]

    selected, status = _select_context_rows(rows, [], "项目用什么数据库")

    ids = [row.id for row in selected]
    assert status == "FALLBACK"
    assert 1 in ids
    assert 2 not in ids
    assert 3 in ids
    assert 4 not in ids


def test_no_match_keeps_only_stable_memories() -> None:
    rows = [
        _memory(1, "FACT", "项目使用 PostgreSQL 17"),
        _memory(2, "CONSTRAINT", "不要编造引用"),
    ]

    selected, status = _select_context_rows(rows, [], "今天天气怎么样")

    assert status == "NO_MATCH"
    assert [row.id for row in selected] == [2]


def test_semantic_hits_take_priority_and_keep_constraints() -> None:
    rows = [
        _memory(1, "FACT", "无关事实"),
        _memory(2, "CONSTRAINT", "必须说明数据来源"),
        _memory(9, "FACT", "语义命中的事实"),
    ]
    matches = [_memory(9, "FACT", "语义命中的事实")]

    selected, status = _select_context_rows(rows, matches, "任意查询")

    assert status == "HIT"
    assert [row.id for row in selected] == [9, 2]


def test_english_keywords_match_case_insensitively() -> None:
    rows = [
        _memory(1, "FACT", "Backend runs on Spring Boot 3.5"),
        _memory(2, "FACT", "Frontend uses Vue 3"),
    ]

    ranked = _rank_by_keywords(rows, ["spring", "boot"])

    assert [row.id for row in ranked] == [1]