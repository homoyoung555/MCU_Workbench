"""Project bounded constant-table current loops to FLOW, with independent proof."""
import base64
import re
from copy import deepcopy
from openpyxl.utils.cell import get_column_letter
from program_gen.core.current_cases import CASE_COLUMNS,compile_case_settings
from program_gen.core.current_case_reverse import decode_current_cases


def extend_current_cases(editor,profile,result):
    from program_gen.core.debug_roundtrip import _package
    from program_gen.core.debug_incremental import replay
    from gui.roundtrip_projection import timing_contract_200ns
    if not profile.get('baseFiles'):return result
    files=replay(_package({n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}),profile['changes'])
    source=_package(files).text
    if not timing_contract_200ns(source):return result
    flow=editor.by_name['FLOW'];labels=[c['label'] for c in flow['columns']]
    records=[(i,dict(zip(labels,[v['value'] for v in row]))) for i,row in enumerate(flow['rows'][1:],2)]
    for change in profile['changes']:
        if change['kind']!='function' or change['id'] in result['consumed'] or 'send_num[' not in (change.get('after') or ''):continue
        owner=change['name']
        if owner.endswith('_Cases'):
            from program_gen.core.chroma_source import functions
            candidate=owner[:-6];sources=functions(source)
            if candidate in sources and re.search(r'\b'+re.escape(owner)+r'\s*\(\s*\)',sources[candidate].source):owner=candidate
        rows=[(i,r) for i,r in records if str(r.get('CP NO')).casefold()==profile['target']['cp'].casefold() and str(r.get('item')).casefold()==owner.casefold()]
        if not rows or not all(str(r.get('mode')).lower() in ('hex','keil') for _,r in rows):continue
        try:
            model=decode_current_cases(owner,source,files)
            if any(p['id']==change['id'] for p in result['projections']):raise ValueError('同一测试项已有其他回写，请分次审核')
            # Do not guess which bin or power metadata to retain.
            if any(len({str(r.get(k)) for _,r in rows})!=1 for k in ('Hbin','Sbin')):raise ValueError('多行bin配置冲突')
            trial=deepcopy(result)
            columns=list(labels)
            for entry in trial.get('schemaColumns',[]):
                if entry['sheet']=='FLOW' and entry['label'] not in columns:columns.append(entry['label'])
            for label in CASE_COLUMNS:
                if label not in columns:
                    trial.setdefault('schemaColumns',[]).append({'sheet':'FLOW','label':label});columns.append(label)
            def put(row,label,value,old=None):
                cell=get_column_letter(columns.index(label)+1)+str(row)
                if any(c['sheet']=='FLOW' and c['cell']==cell for c in trial['changes']):raise ValueError('循环回写与其他单元格修改冲突')
                trial['changes'].append({'sheet':'FLOW','cell':cell,'old':old,'value':str(value)})
            # Keep existing row coordinates stable for every other item/guard.
            # The incremental FLOW order retains the original execution position.
            for rn,row in rows:
                for label,old in row.items():
                    if old is not None:
                        if not flow['rows'][rn-1][labels.index(label)]['editable']:raise ValueError('原FLOW行包含只读单元格')
                        put(rn,label,'',old)
            for case in model['cases']:
                trial.setdefault('appendRows',[]).append({'sheet':'FLOW','sourceRow':flow['appendableRows'][0],'copy':False})
                rn=flow['maxRow']+sum(v['sheet']=='FLOW' for v in trial['appendRows'])
                recipe='RUN_SEQUENCE(SESSION=NEW,CASES=LOOP'+(',SEND=LEGACY_LAST_BIT' if model['legacy'] else '')+')-JUDGE'
                values={'CP NO':profile['target']['cp'],'item':rows[0][1]['item'],'sub':case['sub'],'type':'verify','mode':'keil',
                        'Recipe':recipe,'Vcc':model['power'],'FV/FI':model['power'],'meas pin':model['rail'],'UNIT':'uA',
                        'low_range(%)':format(case['low_A']*1e6,'.12g'),'high_range(%)':format(case['high_A']*1e6,'.12g'),
                        'target':format(case['high_A']*1e6,'.12g'),'Hbin':rows[0][1]['Hbin'],'Sbin':rows[0][1]['Sbin'],
                        'step':model['trigger']['pin']+':'+model['trigger']['step']+'-'+model['send_pin']+':'+ '-'.join(map(str,case['codes']))+'-F-W'+str(case['wait_ms']),
                        'trigger PAT':model['trigger_pattern'],'send PAT':model['send_pattern'],'send label':model['send_label']}
                values.update({k:case[k] for k in ('I range','I clamp','V range')})
                values.update({k:model[k] for k in ('meas count','meas interval','meas settle')})
                for label,value in values.items():put(rn,label,value)
                settings=compile_case_settings(values,low=float(values['low_range(%)']),high=float(values['high_range(%)']),unit='uA')
                for warning in settings.warnings:trial.setdefault('warnings',[]).append({'item':change['name'],'sub':case['sub'],'message':warning})
            trial['projections'].append({'id':change['id'],'kind':'function','name':change['name'],'caseOwner':owner,'expected':change['after'],'currentCases':model})
            trial['consumed'].append(change['id'])
            trial['unresolved']=[u for u in trial['unresolved'] if u['item']!=change['name']]
            result=trial
        except (ValueError,KeyError,IndexError) as error:
            result['unresolved'].append({'item':change['name'],'reason':'循环保留：'+str(error)})
    return result


def rebase_current_cases(profile,normal,projections):
    """Replace only independently proved cases; retain all other imported edits.

    This builds an incremental generator input, never delivers a hand-merged PLN.
    All output still runs through the regular renderer and guarded replay.
    """
    from dataclasses import asdict
    from program_gen.core.debug_roundtrip import _package,_binding
    from program_gen.core.debug_incremental import replay,compile_incremental
    from program_gen.core.chroma_source import functions
    native={a.relative_path:a.content for a in normal.artifacts};base=_package(native)
    desired=replay(_package({n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}),profile['changes'])
    old=_package(desired);text=old.text;nf=functions(base.text);of=functions(text);edits=[];helpers=[]
    for p in projections:
        if not p.get('currentCases'):continue
        name=p.get('caseOwner',p['name']);edits.append((of[name].start,of[name].end,nf[name].source))
        helper=name+'_Cases'
        if helper in of:
            if p['name']!=helper:raise ValueError('循环辅助函数与已有函数重名：'+helper)
            edits.append((of[helper].start,of[helper].end,nf[helper].source))
        else:helpers.append(nf[helper].source)
    for start,end,value in sorted(edits,reverse=True):text=text[:start]+value+text[end:]
    # Put helper definitions immediately before their first consumer, not in a
    # platform section header or after TEST_PRO.
    if helpers:
        pos=min(functions(text)[p.get('caseOwner',p['name'])].start for p in projections if p.get('currentCases'))
        text=text[:pos]+'\n\n'.join(helpers)+'\n\n'+text[pos:]
    # Appended Excel rows reorder declarations, but symbol/value pairs must
    # remain identical. Use the native order only after proving that identity.
    from program_gen.core.chroma_source import normalized
    for section in ('HW_BIN_DEF','SW_BIN_DEF'):
        pattern=r'\b'+section+r'\s*\{[^{}]*\}'
        a=re.search(pattern,base.text);b=re.search(pattern,text)
        if not a or not b:raise ValueError('循环回写缺少bin声明')
        statements=lambda s:sorted(normalized(v) for v in s[s.index('{')+1:-1].split(';') if normalized(v))
        if statements(a[0])!=statements(b[0]):raise ValueError('循环回写不能改变bin声明')
        text=text[:b.start()]+a[0]+text[b.end():]
    pln=next(n for n in desired if n.endswith('.pln'));desired[pln]=text.encode('gb18030')
    return compile_incremental({'target':asdict(normal.target),'targetId':normal.target.identity,'_binding':_binding(base),
        '_baseFiles':{n:base64.b64encode(v).decode() for n,v in base.files.items()},
        '_editedFiles':{n:base64.b64encode(v).decode() for n,v in _package(desired).files.items()}},'Excel循环回写后剩余增量')
