# -*- coding: utf-8 -*-
"""docx → PDF 转换。

优先用本机 Word（COM）导出，这是 DOCX 的权威渲染器，与交付基线文档同源（同一份
docx 用 Word 与用 LibreOffice 渲染，字体、表格线、图题、页眉页脚一致，仅分页可能
相差数页）。没有 Word 时回退 LibreOffice（soffice / soffice.bin）。
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEMP_ROOT = ROOT / "artifacts" / ".plan-export-tmp"
WD_EXPORT_FORMAT_PDF = 17
# Word 自动化一旦被弹窗或实例卡住会无限期挂起，子进程 + 超时是唯一可靠的兜底。
WORD_TIMEOUT_S = float(os.environ.get("PLAN_EXPORT_WORD_TIMEOUT_S") or 240)
WORKER_ENV = "PLAN_EXPORT_WORD_WORKER"
SOFFICE_WORKER_ENV = "PLAN_EXPORT_SOFFICE_WORKER"


class ConvertError(RuntimeError):
    """转换器不可用，或转换/临时目录清理失败。"""


@contextmanager
def controlled_tempdir(prefix, *, defer_cleanup=False):
    """统一使用受控可写根，避免沙箱把系统临时目录解析到仓库根目录。"""
    configured = os.environ.get("PLAN_EXPORT_TEMP_DIR")
    root = Path(configured).expanduser() if configured else DEFAULT_TEMP_ROOT
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=prefix, dir=str(root), ignore_cleanup_errors=True) as scratch:
        primary = None
        try:
            yield scratch
        except BaseException as exc:
            primary = exc
            raise
        finally:
            for attempt in range(8):
                try:
                    shutil.rmtree(scratch)
                    break
                except FileNotFoundError:
                    break
                except OSError as cleanup_error:
                    if attempt == 7:
                        if primary is not None:
                            primary.add_note(f"临时目录清理也失败：{cleanup_error}")
                            break
                        if defer_cleanup:
                            break
                        raise
                    time.sleep(0.1 * (attempt + 1))


def _abs(path):
    absolute = os.path.abspath(str(path))
    return absolute.replace("/", "\\") if os.name == "nt" else absolute


def _writable_dir(path):
    """目录可创建且真正可写（makedirs 成功不代表能落文件）。"""
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".plan-export-probe")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def _prepare_gen_cache():
    """保证 pywin32 有可写的 gen_py 缓存目录。

    pywin32 导入时会往 ``GetTempPath()/gen_py/<major>.<minor>`` 写目录与 ``__init__.py``；
    受限环境（只读 TEMP、服务的系统账户、沙箱令牌）里这一步抛 PermissionError，会把 Word
    路线误判成不可用。策略：
    1. TEMP 可写 —— 什么都不做，交回 pywin32 自己处理（不碰 site-packages）；
    2. TEMP 不可写 —— 把 ``win32api.GetTempPath`` 指向项目内可写缓存，只影响 pywin32。

    不要为了省事改写 ``TEMP`` 环境变量：Word 会拿它放临时文件，指向含非 ASCII 字符的
    项目路径时，Word 自动化可能长时间无响应。
    """
    for base in (os.environ.get("TEMP"), os.environ.get("TMP")):
        if base and _writable_dir(os.path.join(base, "gen_py")):
            return
    try:
        import win32api
    except Exception:
        return
    cache = os.environ.get("PLAN_EXPORT_GEN_CACHE") or str(ROOT / ".cache" / "pywin32")
    if not _writable_dir(os.path.join(cache, "gen_py")):
        return
    try:
        win32api.GetTempPath = lambda *args, **kwargs: cache
    except Exception:
        pass


def _word_available():
    _prepare_gen_cache()
    try:
        import win32com.client  # noqa: F401
    except Exception:
        return False
    import winreg

    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\WINWORD.EXE"),
                      (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\WINWORD.EXE")):
        try:
            with winreg.OpenKey(root, key):
                return True
        except OSError:
            continue
    return False


def _soffice_binary():
    for name in ("soffice", "soffice.exe", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for cand in (r"C:\Program Files\LibreOffice\program\soffice.exe",
                 r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
                 "/Applications/LibreOffice.app/Contents/MacOS/soffice",
                 "/usr/bin/soffice", "/usr/local/bin/soffice"):
        if Path(cand).exists():
            return cand
    if os.name == "nt":
        local = Path.home() / "AppData" / "Local" / "UAV-PlanExport"
        for tool in sorted(local.glob("LibreOffice-*/program/soffice.exe"), reverse=True):
            if tool.is_file():
                return str(tool)
    return None


def _word_executable():
    import winreg
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Winword.exe"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key) as value:
                path = Path(winreg.QueryValue(value, None).strip('"'))
                if path.is_file():
                    return path
        except OSError:
            continue
    raise ConvertError("未找到 Microsoft Word 可执行文件")


def convert_with_word(docx_path, pdf_path):
    """Use a private automation server so its own startup warning cannot block activation."""
    _prepare_gen_cache()
    import threading
    import pythoncom
    import win32com.client
    import win32con
    import win32gui
    import win32process

    source, target = _abs(docx_path), _abs(pdf_path)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    process = subprocess.Popen([str(_word_executable()), "/a", "/Automation", "-Embedding"], startupinfo=startup)
    ready = threading.Event()
    stop = threading.Event()

    def inspect(window, unused):
        if win32process.GetWindowThreadProcessId(window)[1] != process.pid:
            return
        kind = win32gui.GetClassName(window)
        if kind == "OpusApp":
            ready.set()
        if kind != "#32770":
            return
        children = []
        win32gui.EnumChildWindows(window, lambda h, _: children.append((h, win32gui.GetWindowText(h))), None)
        messages = {text for _, text in children}
        work_file = {"Word 无法创建工作文件，请检查临时环境变量。",
                     "Word could not create the work file. Check the temp environment variable."}
        if messages & work_file:
            for handle, text in children:
                if text in ("确定", "OK") and win32gui.GetClassName(handle) == "Button":
                    win32gui.PostMessage(handle, win32con.BM_CLICK, 0, 0)

    def watch_startup():
        while not stop.wait(.15) and process.poll() is None:
            win32gui.EnumWindows(inspect, None)

    threading.Thread(target=watch_startup, daemon=True).start()
    pythoncom.CoInitialize()
    word = doc = None
    try:
        if not ready.wait(12):
            raise ConvertError("独立 Word 实例未完成初始化")
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        word.AutomationSecurity = 3
        doc = word.Documents.OpenNoRepairDialog(source, ConfirmConversions=False, ReadOnly=True,
                                                AddToRecentFiles=False, NoEncodingDialog=True)
        # 第 11 个参数 CreateBookmarks=1：按标题生成 PDF 书签，目录页码核验依赖它。
        doc.ExportAsFixedFormat(target, WD_EXPORT_FORMAT_PDF, False, 0, 0, 0, 0, 0,
                                True, True, 1, True, True, False)
        return int(doc.ComputeStatistics(2))
    finally:
        stop.set()
        try:
            if doc is not None:
                doc.Close(False)
            if word is not None:
                word.Quit()
        finally:
            if process.poll() is None:
                process.terminate()
            pythoncom.CoUninitialize()


def _word_worker_python():
    """Word 转换子进程用的解释器，默认当前解释器，可用环境变量覆盖。"""
    return os.environ.get("PLAN_EXPORT_PYTHON") or sys.executable


def convert_with_word_worker(docx_path, pdf_path, timeout=None):
    """在子进程里做 Word 转换，超时就杀掉，避免整个服务被卡死。"""
    timeout = WORD_TIMEOUT_S if timeout is None else timeout
    python = _word_worker_python()
    argv = [python, "-m", "backend.plan_export.convert", "--word", _abs(docx_path), _abs(pdf_path)]
    env = dict(os.environ)
    env[WORKER_ENV] = "1"
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), env.get("PYTHONPATH"))))
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        completed = subprocess.run(argv, cwd=str(ROOT), env=env, timeout=timeout,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except subprocess.TimeoutExpired:
        raise ConvertError(f"Word 转换超过 {int(timeout)} 秒未完成（Word 实例可能被弹窗或残留进程卡住），请关闭所有 Word 窗口后重试")
    except OSError as exc:
        raise ConvertError(f"无法启动 Word 转换子进程（{python}）：{exc}")
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or b"").decode("utf-8", "replace").strip()
        raise ConvertError("Word 转换失败：" + (detail.splitlines()[-1] if detail else f"退出码 {completed.returncode}"))
    if not Path(pdf_path).exists():
        raise ConvertError("Word 未产出 PDF")
    return None


def convert_with_soffice(docx_path, pdf_path):
    binary = _soffice_binary()
    if not binary:
        raise ConvertError("未找到 LibreOffice（soffice）")
    with controlled_tempdir("plan-export-soffice-", defer_cleanup=os.environ.get(SOFFICE_WORKER_ENV) == "1") as scratch:
        outdir = Path(scratch).resolve()
        profile = (outdir / "profile").as_uri()
        console = Path(binary).with_suffix(".com")
        if os.name == "nt" and console.is_file():
            binary = str(console)
        completed = subprocess.run([binary, f"-env:UserInstallation={profile}", "--headless", "--norestore",
                        "--convert-to", "pdf:writer_pdf_Export", "--outdir", str(outdir),
                        Path(docx_path).name], cwd=Path(docx_path).resolve().parent,
                       env=dict(os.environ, TEMP=str(outdir), TMP=str(outdir), TMPDIR=str(outdir)), timeout=120,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if completed.returncode:
            raise ConvertError("LibreOffice 转换失败："+completed.stderr.decode("utf-8","replace").strip())
        produced = outdir / (Path(docx_path).stem + ".pdf")
        if not produced.is_file():
            raise ConvertError("LibreOffice 未产出 PDF")
        shutil.move(str(produced), str(pdf_path))
    return None


def convert_with_soffice_worker(docx_path, pdf_path, timeout=150):
    """在独立进程中释放 LO profile/锁，避免 Web 服务进程长期持有临时文件。"""
    argv = [_word_worker_python(), "-m", "backend.plan_export.convert", "--soffice",
            _abs(docx_path), _abs(pdf_path)]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, (str(ROOT), os.environ.get("PYTHONPATH")))),
               PYTHONIOENCODING="utf-8", **{SOFFICE_WORKER_ENV: "1"})
    process = subprocess.Popen(argv, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if process.poll() is None:
            process.kill()
        process.wait()
        raise ConvertError(f"LibreOffice 转换超过 {timeout} 秒未完成，已终止转换进程树")
    if process.returncode:
        detail = (stderr or stdout or b"").decode("utf-8", "replace").strip()
        raise ConvertError("LibreOffice 工作进程失败：" + (detail.splitlines()[-1] if detail else f"退出码 {process.returncode}"))
    if not Path(pdf_path).is_file():
        raise ConvertError("LibreOffice 工作进程未产出 PDF")


def convert_docx_to_pdf(docx_path, pdf_path=None, prefer=None, *, word_timeout=None, strict=False):
    """返回 (pdf_path, pages)；pages 在 LibreOffice 路线下为 None（由调用方按需补测）。"""
    docx_path = Path(docx_path)
    if not docx_path.exists():
        raise ConvertError(f"docx 不存在：{docx_path}")
    pdf_path = Path(pdf_path) if pdf_path else docx_path.with_suffix(".pdf")
    if pdf_path.exists():
        pdf_path.unlink()
    order = [prefer] if prefer else []
    if not strict or not prefer:
        order += [m for m in ("word", "soffice") if m not in order]
    errors = []
    for method in order:
        try:
            if method == "word":
                if os.name != "nt" or not _word_available():
                    errors.append("word: 不可用")
                    continue
                if os.environ.get("PLAN_EXPORT_WORD_INPROCESS") == "1" or os.environ.get(WORKER_ENV) == "1":
                    return pdf_path, convert_with_word(docx_path, pdf_path)
                convert_with_word_worker(docx_path, pdf_path, timeout=word_timeout)
                return pdf_path, _pdf_pages(pdf_path)
            if method == "soffice":
                if os.environ.get("PLAN_EXPORT_SOFFICE_INPROCESS") == "1" or os.environ.get(SOFFICE_WORKER_ENV) == "1":
                    return pdf_path, convert_with_soffice(docx_path, pdf_path)
                convert_with_soffice_worker(docx_path, pdf_path)
                return pdf_path, None
        except ConvertError as exc:
            errors.append(f"{method}: {exc}")
        except Exception as exc:  # COM 报错时换下一条路线
            errors.append(f"{method}: {type(exc).__name__}: {exc}")
    raise ConvertError("无法把 docx 转成 PDF（" + "；".join(errors) + "）。"
                       "请安装 Microsoft Word 或 LibreOffice。")


def _pdf_pages(pdf_path):
    """用最轻量的方式数页：优先 pypdf/fitz，缺失时退回正则。"""
    try:
        import fitz

        with fitz.open(str(pdf_path)) as doc:
            return doc.page_count
    except Exception:
        pass
    try:
        data = Path(pdf_path).read_bytes()
        return data.count(b"/Type /Page") - data.count(b"/Type /Pages") or None
    except OSError:
        return None


def main(argv=None):
    """CLI：``python -m backend.plan_export.convert --word|--soffice <docx> <pdf>``。"""
    import argparse

    parser = argparse.ArgumentParser(description="docx → PDF 独立转换工作进程")
    parser.add_argument("--word", action="store_true", help="用本机 Word 转换")
    parser.add_argument("--soffice", action="store_true", help="用 LibreOffice 转换")
    parser.add_argument("docx")
    parser.add_argument("pdf")
    args = parser.parse_args(argv)
    if args.word == args.soffice:
        parser.error("必须且只能选择 --word 或 --soffice")
    pages = convert_with_soffice(args.docx, args.pdf) if args.soffice else convert_with_word(args.docx, args.pdf)
    print(pages if pages is not None else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
