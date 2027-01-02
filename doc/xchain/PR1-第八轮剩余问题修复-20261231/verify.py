"""Offline. Check the recorded outcomes, including the gaps. No network, daemon or wallet."""
from hashlib import sha256
from pathlib import Path
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
E = HERE/'evidence'
C = E/'core'


def check(value, reason):
    if not value:
        raise SystemExit('校验失败 ' + str(reason))


def lines(file):
    return [json.loads(row) for row in file.read_text().splitlines()]


def verify_files():
    manifest = HERE/'SHA256SUMS'
    seen = set()
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ', 1)
        p = ROOT/name
        check(p.resolve() == p and ROOT in p.parents and p not in seen and p.is_file(), name)
        check(sha256(p.read_bytes()).hexdigest() == digest, name)
        seen.add(p)
    check({p for p in HERE.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
          == {p for p in seen if HERE in p.parents} | {manifest}, '报告文件清单')
    for doc in HERE.rglob('*.md'):
        for target in re.findall(r'\]\(([^)#]+)', doc.read_text()):
            if '://' not in target:
                check((doc.parent/target).is_file(), (doc.name, target))
    return len(seen)


def verify_runs():
    report=json.loads((C/'summary.json').read_text())
    check(len(report['历史校验'])==7 and all(v['result']=='passed'
          for v in report['历史校验'].values()), '分版校验')
    app=report['同事原命令']
    check(app['immutable']['result']=='passed' and app['immutable']['files']==16,'原包')
    for n in range(1,10):
        item=app['app'+str(n)]
        check(item['result']==('known-difference' if n in (1,7,9) else 'passed'), n)
    tests=report['现行测试']
    check(tests['self']['controls']['detected']==['failed','missing','failed'], '反例')
    for group, length in [('node',21),('original',23),('start',1),('seller',1),('core',1),
                          ('probe',1),('load',1),('pool6',1),('route',1),('spill',1)]:
        check(len(tests[group])==length and all(row['result']=='passed'
              for row in tests[group].values()), group)
    for group in ('single','joint','manual'):
        item=tests[group][group]
        check(item['result']=='failed' and item['cause'].startswith('low disk'), '必须保留未运行项')
    for name in ('core','route','spill','probe','pool6','load','longpoll','fees-0','fees-1','joint_peer'):
        group = 'original' if name=='longpoll' else 'node' if name in ('fees-0','fees-1','joint_peer') else name
        check(tests[group][name]['stdout']==sha256((C/(name+'.jsonl')).read_bytes()).hexdigest(), name)
    for name,size in [('route',241649216),('spill',507463116),('pool6',241649216)]:
        rows=lines(C/(name+'.jsonl'))
        cases={row['case']:row for row in rows}
        check(cases['pool']['submissions']==1, name)
        raw=[row for row in rows if row['case'] in ('proposal','submit','readback')]
        check(len(raw)==4 and all(row['size']==size for row in raw)
              and len({row['sha256'] for row in raw})==1,name)
        check({row['node'] for row in raw if row['case']=='readback'}=={'A','B'},name)
        if name!='pool6':
            check(cases['index']['sameIds'] and cases['index']['merkle'] and
                  cases['shutdown']['stopped'] and not cases['peer']['submittedToB'],name)
    checks=lines(C/'core.jsonl')
    events={v['event']['stage']:v for v in checks if 'event' in v}
    check(len(events)==8 and all(v['submitted'] <= 1 and v['reconnected'] and not v['sensitive']
          for v in events.values()) and all(events[k]['submitted']==0
          for k in ('template','proposal','post_proposal_gate')), '断开与重复提交')
    check(checks[-1]['fastSample'] and not checks[-1]['fullSize'] and checks[-1]['historicalWarning'],
          '小样本范围')
    check(all(v['allowed'] and v['available']>=v['extra']+20*2**30
              for v in json.loads((C/'storage.json').read_text())), '容量预检')
    check(len(lines(E/'seller'/'seller.jsonl'))>0 and 'Ran 22 tests' in (E/'start'/'start.err').read_text(),
          '卖家与启动')
    steps=lines(E/'wall'/'wall.jsonl')
    check(all(v['status']==0 for v in steps) and len({v['test'] for v in steps})==len(steps),
          '浏览器分批结果')
    check({v+'-'+net+'-'+case for v in ('m2','m4') for net in ('fast','field') for case in ('launch','r7')}
          <= {v['test'] for v in steps}, '两个钱包')
    return len(steps)


if __name__=='__main__':
    print('已核对文件', verify_files(), '份，浏览器步骤',verify_runs(),'项。三组大块缺测，三项原命令有差异。私链未验收，禁止合并。')
