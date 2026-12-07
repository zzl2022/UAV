"""复核真实下载的1/2/3方案精简版：独立封面与固定字号的自然分页规范。"""
import json
from pathlib import Path
from check_brief_standard import check

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/task3/brief-modular'

def main():
    manifest=json.loads((OUT/'expected.json').read_text(encoding='utf-8'))
    assert [case['count'] for case in manifest['cases']]==[1,2,3]
    results=[]
    for case in manifest['cases']:
        path=OUT/case['path']
        assert path.name==case['filename']==case['title']+'.pdf'
        assert [item.name for item in path.parent.iterdir()]==[path.name]
        result=check(OUT/case['requestPath'],path,render_dir=OUT/'rendered-standard'/str(case['count']))
        assert result['plans']==case['count']
        results.append(result)
    print(json.dumps({'ok':True,'scene':manifest['scene'],'results':results},ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
