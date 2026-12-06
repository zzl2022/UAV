"""后端完整套件的进程内导出临时目录防残留检查。

沙箱可能在命令结束后生成重命名副本，调用方仍须在外部用 Glob 复核。
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMP_ROOT = ROOT / "artifacts" / ".plan-export-tmp"


def _plan_export_entries():
    return {path.name for path in TEMP_ROOT.glob("plan-export-*")}


@pytest.fixture(scope="session", autouse=True)
def no_new_plan_export_tempdirs():
    before = _plan_export_entries()
    yield
    after = _plan_export_entries()
    added = sorted(after - before)
    removed = sorted(before - after)
    assert after == before, (
        f"完整后端套件改变了受控导出临时目录集合；新增={added}，移除={removed}。"
        "不得用测试内原路径已删除替代文件系统级检查。"
    )
