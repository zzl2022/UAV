"""Loopback-only stdlib JSON service used through the Vite same-origin proxy."""
import argparse
from collections import defaultdict, deque
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import auth, project_chat
from backend.capabilities import CapabilityService
from backend.plan_export.convert import ConvertError, controlled_tempdir
from backend.plan_export.payload import PayloadError, TemplateUnavailableError
from backend.sites import ID, SiteError, SiteService

MAX_LOGIN_FAILURES = 5
LOGIN_WINDOW_SECONDS = 600
# 导出请求体包含完整 task3 report（采样点、覆盖矩阵、威胁帧），远大于普通 JSON 接口。
EXPORT_BODY_LIMIT = 32 * 1024 * 1024
EXPORT_KIND_NAMES = {'full': '修订版', 'brief': '精简版'}
_attempts = defaultdict(deque)
_attempts_lock = threading.Lock()


class _RequestBodyReader:
    """包装上传流，按实际读取量维护尚未消费的请求正文长度。"""
    def __init__(self, handler):
        self.handler = handler

    def read(self, size=-1):
        chunk = self.handler.rfile.read(size)
        remaining = self.handler._request_body_remaining
        if remaining is not None:
            self.handler._request_body_remaining = max(0, remaining - len(chunk))
        return chunk


def _client_ip(handler):
    # Nginx sets X-Real-IP; direct loopback calls fall back to the socket peer.
    return handler.headers.get('X-Real-IP') or handler.client_address[0]


def _login_blocked(ip):
    now = time.time()
    with _attempts_lock:
        bucket = _attempts[ip]
        while bucket and now - bucket[0] > LOGIN_WINDOW_SECONDS:
            bucket.popleft()
        return len(bucket) >= MAX_LOGIN_FAILURES


def _record_login_failure(ip):
    with _attempts_lock:
        _attempts[ip].append(time.time())


def _clear_login_failures(ip):
    with _attempts_lock:
        _attempts.pop(ip, None)


def _export_filename(payload):
    from backend.plan_export.export import _safe

    if payload.get('templateVersion'):
        def part(value, fallback):
            clean = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', '', str(value or ''))
            clean = re.sub(r'[\s\ufeff]+', ' ', clean).strip()[:28].rstrip('. ') or fallback
            if re.match(r'^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])\.', clean, re.I):
                return '_' + clean
            return clean
        if payload['kind'] == 'brief' or payload.get('pdfTitle'):
            title = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', '', str(payload.get('pdfTitle') or ''))
            title = re.sub(r'[\s\ufeff]+', ' ', title).strip().rstrip('. ')
            fallback = ('当前场景区域反无装备优化部署方案（精简版）（当前方案）'
                        if payload['kind'] == 'brief'
                        else '当前场景区域反无装备优化部署方案（详细版）（当前方案）')
            return f"{title or fallback}.pdf"
        scene = part(payload.get('sceneName'), '当前场景')
        plan = part(payload.get('planName'), '当前方案')
        return f'{scene}-{plan}-部署方案-完整版.pdf'
    scene = (payload.get('scene') or {}).get('name') or '部署方案'
    kind = EXPORT_KIND_NAMES.get(payload.get('kind'), '修订版')
    return f'{_safe(scene)}-部署方案-{kind}.pdf'


def plan_export_document(request, *, outdir=None, basename=None, convert=True, workdir=None):
    """把平台请求映射成 payload 并生成文档；返回 PDF 字节等，不依赖 HTTP 对象。

    转换器不可用（Word / LibreOffice 都缺）时不抛异常：``data`` 为 None，
    ``problems`` 里给出中文说明，供端点转成 500 JSON。
    """
    from backend.plan_export.export import export_plan_document
    from backend.plan_export.platform_payload import payload_from_platform

    payload = payload_from_platform(request)
    filename = basename or _export_filename(payload)
    stem = Path(filename).stem
    def produce(target):
        problems = []
        try:
            result = export_plan_document(payload, outdir=target, basename=stem,
                                          convert=convert, workdir=workdir)
        except ConvertError as exc:
            problems.append(f'PDF 转换不可用：{exc}')
            docx_files = sorted(target.glob('*.docx'))
            result = {'kind': payload.get('kind'), 'docx': str(docx_files[0]) if docx_files else None,
                      'pdf': None, 'pages': None, 'problems': [], 'elapsed': None}
        pdf_path = Path(result['pdf']) if result.get('pdf') else None
        data = None
        if pdf_path is not None and pdf_path.exists() and pdf_path.stat().st_size > 0:
            data = pdf_path.read_bytes()
        if data is None:
            problems.extend(result.get('problems') or [])
            if convert and not any('PDF' in str(item) for item in problems):
                problems.append('PDF 转换未返回可读文件（请确认已安装 Microsoft Word 或 LibreOffice）')
        return {
            'payload': payload,
            'filename': filename,
            'data': data,
            'docx': result.get('docx'),
            'pages': result.get('pages'),
            'problems': problems,
            'elapsed': result.get('elapsed'),
        }

    if outdir is not None:
        return produce(Path(outdir))
    with controlled_tempdir('plan-export-api-') as scratch:
        return produce(Path(scratch))


def plan_export_health():
    """探测 docx / PDF 导出能力，供前端按钮启用状态使用。"""
    from backend.plan_export import convert

    converters = []
    try:
        if os.name == 'nt' and convert._word_available():
            converters.append('word')
    except Exception:  # 探测失败只说明该转换器不可用
        logging.exception('探测 Word 转换器失败')
    try:
        if convert._soffice_binary():
            converters.append('soffice')
    except Exception:
        logging.exception('探测 LibreOffice 转换器失败')
    return {'ok': True, 'docx': True, 'converters': converters,
            'templateVersions': {'full': 'integrated-v3.0', 'brief': 'brief-v2.0'},
            'time': int(time.time() * 1000)}


def make_handler(service, sites=None):
    class Handler(BaseHTTPRequestHandler):
        def handle_one_request(self):
            self._request_body_remaining = None
            super().handle_one_request()

        def _remaining_request_body(self):
            if self._request_body_remaining is None:
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                except (TypeError, ValueError):
                    length = 0
                self._request_body_remaining = max(0, length)
            return self._request_body_remaining

        def _prepare_response(self):
            if self._remaining_request_body():
                # 不能在客户端可能仍未发完正文时直接关 socket；先完整写出响应，再由
                # _drain_request_body 消费正文或等待对端按 Connection: close 关闭。
                self.close_connection = True
                self.send_header('Connection', 'close')

        def _drain_request_body(self):
            while self._remaining_request_body():
                chunk = self.rfile.read(min(self._request_body_remaining, 1024 * 1024))
                if not chunk:
                    self._request_body_remaining = 0
                    break
                self._request_body_remaining -= len(chunk)

        def reply(self, status, data, headers=None):
            body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self._prepare_response()
            self.end_headers()
            self.wfile.write(body)
            self._drain_request_body()

        def send_bytes(self, status, body, content_type, filename=None, template_version=None):
            """直接返回二进制（PDF），不走 JSON 序列化。"""
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            if template_version:
                self.send_header('X-Plan-Template', template_version)
            if filename:
                fallback = re.sub(r'[^\x20-\x7e]', '_', filename).replace('"', "'")
                self.send_header('Content-Disposition',
                                 f"attachment; filename=\"{fallback}\"; "
                                 f"filename*=UTF-8''{quote(filename, safe='')}")
            self._prepare_response()
            self.end_headers()
            self.wfile.write(body)
            self._drain_request_body()

        def read_json(self, limit=256000):
            length = int(self.headers.get('Content-Length', '0'))
            self._request_body_remaining = max(0, length)
            if not 0 < length <= limit:
                raise ValueError(f'请求大小需在1至{limit}字节之间')
            if self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
                raise ValueError('需要 application/json')
            def reject(value):
                raise ValueError('不接受 NaN 或 Infinity')
            body = self.rfile.read(length)
            self._request_body_remaining = max(0, length - len(body))
            return json.loads(body, parse_constant=reject)

        def plan_export(self):
            """POST /api/export/plan：平台 report → 修订版/精简版 PDF（大 body，二进制响应）。"""
            if not self.require_auth():
                return
            try:
                request = self.read_json(EXPORT_BODY_LIMIT)
            except (ValueError, TypeError) as exc:
                self.reply(400, {'error': str(exc)})
                return
            if not isinstance(request, dict):
                self.reply(400, {'error': '请求体必须是 JSON 对象'})
                return
            try:
                outcome = plan_export_document(request)
            except PayloadError as exc:
                logging.warning('导出方案文档请求无效：%s', exc)
                self.reply(422, {'error': f'导出请求无效：{exc}'})
                return
            except TemplateUnavailableError as exc:
                self.reply(503, {'error': str(exc)})
                return
            except ConvertError as exc:
                logging.exception('导出方案文档：PDF 转换失败')
                self.reply(500, {'error': f'PDF 转换失败：{exc}'})
                return
            except Exception as exc:  # 打印可诊断 traceback 后返回中文错误
                logging.exception('导出方案文档失败')
                self.reply(500, {'error': f'导出方案文档失败：{type(exc).__name__}: {exc}'})
                return
            if not outcome.get('data'):
                detail = '；'.join(str(item) for item in outcome.get('problems') or []) or '未知原因'
                self.reply(500, {'error': f'未能生成 PDF：{detail}'})
                return
            self.send_bytes(200, outcome['data'], 'application/pdf', outcome['filename'],
                            outcome['payload'].get('templateVersion'))

        def authenticated(self):
            return auth.authenticated(self.headers.get('Cookie'))

        def require_auth(self):
            if self.authenticated():
                return True
            self.reply(401, {'error': '未登录或登录已过期'})
            return False

        def custom_sites(self, method, path):
            if not sites or not (path == '/api/sites' or path.startswith(('/api/sites/', '/data/custom-sites/'))):
                return False
            if not self.require_auth():
                return True
            try:
                if method == 'GET' and path.startswith('/data/custom-sites/'):
                    parts = path.split('/')
                    if len(parts) != 5:
                        raise SiteError('自定义模型文件不存在', 404)
                    asset = sites.asset(parts[3], parts[4])
                    try:
                        source = asset.open('rb')
                    except FileNotFoundError as exc:
                        raise SiteError('自定义模型文件不存在', 404) from exc
                    with source:
                        self.send_response(200)
                        self.send_header('Content-Type', 'image/jpeg' if asset.suffix == '.jpg'
                                         else 'application/json; charset=utf-8')
                        self.send_header('Content-Length', str(os.fstat(source.fileno()).st_size))
                        self.send_header('Cache-Control', 'no-cache')
                        self.end_headers()
                        shutil.copyfileobj(source, self.wfile, length=1024 * 1024)
                elif method == 'GET' and path == '/api/sites':
                    self.reply(200, {'sites': sites.list_sites()})
                elif method == 'POST' and path == '/api/sites/uploads':
                    self.reply(201, sites.create())
                elif method == 'DELETE' and path.startswith('/api/sites/') and path.count('/') == 3:
                    self.reply(200, sites.delete(path.rsplit('/', 1)[-1]))
                elif method == 'PATCH' and path.endswith('/core') and path.count('/') == 4:
                    data = self.read_json()
                    if not isinstance(data, dict):
                        raise SiteError('请提供核心建筑名称和建筑编号')
                    self.reply(200, sites.update_core(path.split('/')[3], data.get('name'), data.get('buildingIds')))
                else:
                    parts = path.split('/', 5)
                    if len(parts) < 5 or not ID.fullmatch(parts[4]):
                        raise SiteError('自定义模型接口或会话不存在', 404)
                    resource, uid = parts[3:5]
                    if method == 'PUT' and resource == 'uploads' and len(parts) == 6:
                        self.connection.settimeout(60)
                        self._remaining_request_body()
                        stream = _RequestBodyReader(self)
                        self.reply(201, sites.put_file(uid, parts[5], self.headers.get('Content-Length'), stream,
                                                       self.headers.get('Content-Range')))
                    elif method == 'POST' and resource == 'uploads' and parts[5:] == ['build']:
                        data = self.read_json()
                        if not isinstance(data, dict):
                            raise SiteError('需要包含模型名称的请求')
                        self.reply(202, sites.start(uid, data.get('name')))
                    elif method == 'DELETE' and resource == 'uploads' and len(parts) == 5:
                        self.reply(200, sites.cancel(uid))
                    elif method == 'GET' and resource == 'builds' and len(parts) == 5:
                        self.reply(200, sites.state(uid))
                    else:
                        raise SiteError('自定义模型接口不存在', 404)
            except SiteError as exc:
                self.reply(exc.status, {'error': str(exc)})
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            except TimeoutError:
                self.reply(408, {'error': '上传等待超时，请重新选择文件并生成'})
            except ValueError:
                self.reply(400, {'error': '模型请求内容无效，请检查后重试'})
            except OSError:
                logging.exception('自定义模型存储错误')
                self.reply(500, {'error': '模型存储暂时不可用，请稍后重试'})
            return True

        def project_chat(self):
            key = project_chat.api_key()
            if not key:
                self.reply(503, {'error': project_chat.UNCONFIGURED})
                return
            try:
                payload = project_chat.upstream_payload(self.read_json())
            except (ValueError, TypeError) as exc:
                self.reply(400, {'error': str(exc)})
                return

            with closing(project_chat.answer(key, payload)) as events:
                try:
                    first = next(events)
                except project_chat.ChatError as exc:
                    self.reply(exc.status, {'error': str(exc)})
                    return

                def emit(event):
                    line = json.dumps(event, ensure_ascii=False) + '\n'
                    self.wfile.write(line.encode('utf-8'))
                    self.wfile.flush()

                self.close_connection = True
                try:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Accel-Buffering', 'no')
                    self.end_headers()
                    emit(first)
                    try:
                        for event in events:
                            emit(event)
                    except project_chat.ChatError as exc:
                        emit({'error': str(exc)})
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return

        def do_GET(self):
            path = urlsplit(self.path).path
            if self.custom_sites('GET', path):
                return
            if path == '/api/auth/check':
                if self.authenticated():
                    self.reply(200, {'ok': True})
                else:
                    self.reply(401, {'ok': False})
                return
            if path == '/api/auth/me':
                if self.authenticated():
                    self.reply(200, {'ok': True, 'user': auth._config()[0]})
                else:
                    self.reply(401, {'ok': False})
                return
            if path == '/api/project-chat':
                if self.require_auth():
                    available = bool(project_chat.api_key())
                    self.reply(200, {'available': True} if available else
                               {'available': False, 'error': project_chat.UNCONFIGURED})
                return
            if path == '/api/export/plan/health':
                self.reply(200, plan_export_health())
                return
            if path.startswith('/api/capabilities/'):
                if not self.require_auth():
                    return
                if path == '/api/capabilities/health':
                    self.reply(200, {'ok': True})
                elif path == '/api/capabilities/catalog':
                    try:
                        self.reply(200, service.catalog())
                    except (ValueError, OSError) as exc:
                        self.reply(400, {'error': str(exc)})
                else:
                    self.reply(404, {'error': '接口不存在'})
                return
            self.reply(404, {'error': '接口不存在'})

        def do_POST(self):
            path = urlsplit(self.path).path
            if self.custom_sites('POST', path):
                return
            if path == '/api/auth/login':
                if not auth.enabled():
                    self.reply(503, {'error': '网站登录尚未配置'})
                    return
                ip = _client_ip(self)
                if _login_blocked(ip):
                    self.reply(429, {'error': '尝试次数过多，请稍后再试'})
                    return
                try:
                    request = self.read_json()
                    username = request.get('username')
                    password = request.get('password')
                    if not isinstance(username, str) or not isinstance(password, str):
                        raise ValueError('请输入用户名和密码')
                except (ValueError, TypeError, KeyError) as exc:
                    self.reply(400, {'error': str(exc)})
                    return
                if not auth.check_credentials(username, password):
                    _record_login_failure(ip)
                    self.reply(401, {'error': '用户名或密码错误'})
                    return
                _clear_login_failures(ip)
                self.reply(200, {'ok': True}, {'Set-Cookie': auth.login_cookie()})
                return
            if path == '/api/auth/logout':
                self.reply(200, {'ok': True}, {'Set-Cookie': auth.logout_cookie()})
                return
            if path == '/api/project-chat':
                if self.require_auth():
                    self.project_chat()
                return
            if path == '/api/export/plan':
                self.plan_export()
                return
            if path == '/api/capabilities/evaluate':
                if not self.require_auth():
                    return
                try:
                    request = self.read_json()
                    self.reply(200, service.evaluate(request))
                except (ValueError, TypeError, KeyError, OSError, OverflowError) as exc:
                    self.reply(400, {'error': str(exc)})
                return
            self.reply(404, {'error': '接口不存在'})

        def do_PUT(self):
            if not self.custom_sites('PUT', urlsplit(self.path).path):
                self.reply(404, {'error': '接口不存在'})

        def do_DELETE(self):
            if not self.custom_sites('DELETE', urlsplit(self.path).path):
                self.reply(404, {'error': '接口不存在'})

        def do_PATCH(self):
            if not self.custom_sites('PATCH', urlsplit(self.path).path):
                self.reply(404, {'error': '接口不存在'})

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    try:
        service = CapabilityService()
    except FileNotFoundError:
        parser.exit(1, '请先执行 python scripts/prepare_data.py 生成 public/data/city.json\n')
    sites = SiteService()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(service, sites))
    print(f'光电／声学 Python 服务：http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        sites.close()


if __name__ == '__main__':
    main()
