"""复核最新单方案精简版与日常排班报告，统一采用固定模板标准。"""
import json
from pathlib import Path
from check_brief_standard import check

ROOT=Path(__file__).resolve().parents[1]
LATEST=ROOT/'artifacts/task3/brief-latest'
DAILY=ROOT/'artifacts/task3/brief-latest-daily'
EXPECTATION=ROOT/'artifacts/task3/brief-latest-daily.expected.json'

def pdf_files(directory):
    files=sorted(directory.iterdir())
    assert files and all(path.is_file() and path.suffix=='.pdf' for path in files)
    return files

def check_pdf(path, visual_root, daily=False, expectation=None):
    directory=DAILY if daily else LATEST
    request=Path(str(directory)+'-requests')/(path.name+'.json')
    if not request.exists():
        raise RuntimeError('缺少本次真实请求，请重新运行 task3-brief-latest-browser.js')
    return dict(check(request,path,render_dir=visual_root/path.stem),daily=daily)

def main():
    controls=pdf_files(LATEST)
    assert len(controls)==2
    expectation=json.loads(EXPECTATION.read_text(encoding='utf-8'))
    daily_files=pdf_files(DAILY)
    assert [path.name for path in daily_files]==[expectation['filename']]
    results=[check_pdf(path,ROOT/'artifacts/task3/brief-visual') for path in controls]
    results.append(check_pdf(daily_files[0],ROOT/'artifacts/task3/brief-visual-daily',True,expectation))
    print(json.dumps(results,ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
