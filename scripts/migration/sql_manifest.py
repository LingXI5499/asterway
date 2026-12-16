"""SQL 迁移台账校验工具：只读计算校验和，不连接数据库、不执行任何 SQL。

用法：
    python scripts/migration/sql_manifest.py verify   # 校验现有 SQL 是否与台账一致（CI 使用）
    python scripts/migration/sql_manifest.py write    # 人工评审后更新台账
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = REPO_ROOT / "backend" / "app" / "src" / "main" / "resources" / "sql"
MANIFEST_PATH = Path(__file__).resolve().parent / "sql-manifest.json"
MANIFEST_VERSION = 2


def collect_sql_files() -> list[Path]:
    if not SQL_DIR.is_dir():
        raise SystemExit(f"SQL 目录不存在：{SQL_DIR}")
    return sorted(path for path in SQL_DIR.glob("*.sql") if path.is_file())


def build_manifest() -> dict:
    files = []
    for path in collect_sql_files():
        content = path.read_bytes().replace(b"\r\n", b"\n")
        files.append(
            {
                "path": path.relative_to(REPO_ROOT).as_posix(),
                "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    return {
        "manifestVersion": MANIFEST_VERSION,
        "algorithm": "sha256",
        "lineEndings": "LF",
        "note": "迁移 SQL 变更必须先评审，再用 write 更新台账；verify 在 CI 中检测漂移。",
        "files": files,
    }


def load_manifest() -> dict:
    if not MANIFEST_PATH.is_file():
        raise SystemExit(f"缺少台账文件：{MANIFEST_PATH}，请先运行 write 并提交")
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def cmd_write() -> int:
    manifest = build_manifest()
    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"已写入 {MANIFEST_PATH}，共 {len(manifest['files'])} 个 SQL 文件")
    return 0


def cmd_verify() -> int:
    manifest = load_manifest()
    if manifest.get("manifestVersion") != MANIFEST_VERSION or manifest.get("lineEndings") != "LF":
        print("迁移 SQL 台账格式不匹配，请在评审后重新生成。")
        return 1
    expected = {item["path"]: item for item in manifest["files"]}
    actual = {item["path"]: item for item in build_manifest()["files"]}

    missing = sorted(set(expected) - set(actual))
    added = sorted(set(actual) - set(expected))
    changed = sorted(
        path
        for path in set(expected) & set(actual)
        if expected[path]["sha256"] != actual[path]["sha256"]
    )

    for path in missing:
        print(f"MISSING  {path}")
    for path in added:
        print(f"UNTRACKED {path}")
    for path in changed:
        print(f"CHANGED  {path}")

    if missing or added or changed:
        print(
            "迁移 SQL 与台账不一致。请评审变更后运行 "
            "`python scripts/migration/sql_manifest.py write` 并提交台账。"
        )
        return 1
    print(f"迁移 SQL 校验通过：{len(actual)} 个文件与台账一致")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="SQL 迁移台账校验（只读）")
    parser.add_argument("command", choices=["verify", "write"])
    args = parser.parse_args(argv)
    return cmd_write() if args.command == "write" else cmd_verify()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))