"""C01：超长首轮不能永久阻塞摘要边界推进。"""

from types import SimpleNamespace

from app.services import summary_service


def make_turn(last_message_no: int):
    return SimpleNamespace(
        turn_id=last_message_no,
        status='COMPLETED',
        last_message_no=last_message_no,
        messages=(object(),),
    )


def test_oversized_first_turn_advances_boundary(monkeypatch):
    huge = '约束：每周至少运动三次。' + '很长的历史内容' * 2000
    monkeypatch.setattr(
        summary_service,
        'messages_for_turn',
        lambda turn: [{'role': 'user', 'content': huge}],
    )
    transcript, boundary = summary_service._transcript([make_turn(5)], 1000)
    assert boundary == 5
    assert len(transcript) <= 1000
    assert '约束：每周至少运动三次。' in transcript
    assert '已截断' in transcript


def test_normal_turn_is_not_truncated(monkeypatch):
    monkeypatch.setattr(
        summary_service,
        'messages_for_turn',
        lambda turn: [{'role': 'user', 'content': '今天完成了阅读'}],
    )
    transcript, boundary = summary_service._transcript([make_turn(3)], 5000)
    assert boundary == 3
    assert '已截断' not in transcript


def test_later_oversized_turn_keeps_previous_boundary(monkeypatch):
    payloads = {
        1: [{'role': 'user', 'content': '短内容'}],
        2: [{'role': 'user', 'content': '超长' * 5000}],
    }
    monkeypatch.setattr(
        summary_service, 'messages_for_turn', lambda turn: payloads[turn.turn_id]
    )
    transcript, boundary = summary_service._transcript([make_turn(1), make_turn(2)], 800)
    assert boundary == 1
    assert '超长' not in transcript


def test_tiny_budget_does_not_advance_boundary(monkeypatch):
    monkeypatch.setattr(
        summary_service,
        'messages_for_turn',
        lambda turn: [{'role': 'user', 'content': '超长' * 5000}],
    )
    transcript, boundary = summary_service._transcript([make_turn(9)], 64)
    assert boundary is None
    assert transcript == ''