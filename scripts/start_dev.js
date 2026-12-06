// Use the project's Python environment rather than an unrelated python on PATH.
import {existsSync} from 'node:fs';
import {spawn, spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../',import.meta.url));
const python=fileURLToPath(new URL(process.platform==='win32'
  ? '../.venv/Scripts/python.exe' : '../.venv/bin/python',import.meta.url));

if(!existsSync(python)){
  console.error('[启动错误] 缺少项目 Python 虚拟环境。Windows 请先运行启动平台.bat；macOS/Linux 请按 README 安装 .venv 和 requirements-integration.txt。');
  process.exit(1);
}
const probe=spawnSync(python,['-c','import sys; raise SystemExit(sys.version_info < (3, 12))'],{cwd:root,encoding:'utf8'});
if(probe.error||probe.status!==0){
  console.error('[启动错误] .venv 的 Python 不可用或低于 3.12。请用已安装的 Python 3.12+ 执行 python -m venv --upgrade .venv，或按 README 重新创建虚拟环境。');
  console.error(probe.error?.message||probe.stderr.trim());
  process.exit(1);
}

const child=spawn(python,['-u','scripts/start_integrated.py',...process.argv.slice(2)],{
  cwd:root,stdio:'inherit',env:{...process.env,PYTHONIOENCODING:'utf-8'},
});
// Windows sends terminal Ctrl+C to both processes. Let Python clean up its API
// and Vite children before this wrapper exits; Unix also supports direct signals.
process.on('SIGINT',()=>{if(process.platform!=='win32')child.kill('SIGINT');});
process.on('SIGTERM',()=>child.kill('SIGTERM'));
child.on('error',error=>{console.error(`[启动错误] ${error.message}`);process.exitCode=1;});
child.on('exit',(code,signal)=>{process.exitCode=code??(signal==='SIGINT'?0:1);});
