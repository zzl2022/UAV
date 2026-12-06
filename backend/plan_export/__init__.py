"""部署方案 PDF 导出：按《无锡市市民中心仿真部署方案》精简版 / 修订版两套基准排版生成 Word 并转 PDF。

排版规范来源（逐项对齐，不得改动）：
  artifacts/wuxi-plan/交付文件/两页版-构建/build_2p.py        → 精简版（两页正文 + 附件清单）
  artifacts/wuxi-plan/交付文件/两页版-构建/build_report_v2.py → 修订版（多页长文档）

公开入口：
  from backend.plan_export import export_plan_document
  export_plan_document(payload) -> {"docx": ..., "pdf": ..., "pages": ...}
"""
from .payload import PayloadError, normalize_payload

__all__ = ["PayloadError", "normalize_payload", "export_plan_document"]


def export_plan_document(payload, **kwargs):
    """延迟导入，避免仅需校验 payload 时加载 docx / Word 依赖。"""
    from .export import export_plan_document as run

    return run(payload, **kwargs)
