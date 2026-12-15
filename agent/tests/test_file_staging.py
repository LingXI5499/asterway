"""A04：知识文档文件写入必须经过临时文件与原子替换，失败时不留半截文件。"""

from pathlib import Path

from app.services import knowledge_revision_service
from app.services.knowledge_service import _activate_file, _discard_file, _stage_bytes


def test_stage_bytes_keeps_target_absent_until_activation(tmp_path: Path) -> None:
    target = tmp_path / "42" / "doc.pdf"
    temp = _stage_bytes(target, b"%PDF-1.4 payload")

    assert temp.parent == target.parent
    assert temp.name.startswith(".")
    assert temp.name.endswith(".part")
    assert temp.read_bytes() == b"%PDF-1.4 payload"
    assert not target.exists()


def test_activate_file_replaces_atomically_and_removes_temp(tmp_path: Path) -> None:
    target = tmp_path / "doc.txt"
    target.write_bytes(b"old")
    temp = _stage_bytes(target, b"new")

    _activate_file(temp, target)

    assert target.read_bytes() == b"new"
    assert not temp.exists()
    assert list(tmp_path.glob("*.part")) == []


def test_discard_file_is_safe_for_none_and_missing(tmp_path: Path) -> None:
    _discard_file(None)
    _discard_file(tmp_path / "missing.part")

    temp = _stage_bytes(tmp_path / "doc.txt", b"payload")
    _discard_file(temp)
    assert not temp.exists()


def test_replace_uses_staged_write_and_compensates_on_failure() -> None:
    source = knowledge_revision_service.__dict__["replace"].__code__
    text = Path(knowledge_revision_service.__file__).read_text(encoding="utf-8")

    assert "_stage_bytes" in text
    assert "_activate_file" in text
    assert "write_bytes" not in text, "replace 不得直接写正式文件"
    assert source.co_names.count("_discard_file") >= 1