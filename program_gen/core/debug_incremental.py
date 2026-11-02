"""Compile source evidence into local, three-way generator input operations.

No workbook reads or external post-generation script. PLN is never an output
snapshot: functions, declarations, FLOW entries/order and resources have owners.
"""
from dataclasses import asdict, dataclass, replace
import base64
import json
import re

from program_gen.core.chroma_source import functions,normalized,flow_owned_body,restore_test_number,declaration_ranges,outside_functions,structural_mask,parameter_changes
from program_gen.render_plan import ArtifactPlan,RenderPlan,TargetKey

SCHEMA='mcu.debug-incremental/1'


@dataclass(frozen=True)
class InputOperation:
    kind: str
    name: str
    before: str | None
    after: str | None
    mode: str='custom'
    parameters: tuple=()
    resource_bytes: str | None=None


def flow_range(text):
    mask=structural_mask(text);m=re.search(r'\bTEST_PRO\s*\{',mask)
    if not m:raise ValueError('缺少唯一TEST_PRO')
    if len(re.findall(r'\bTEST_PRO\s*\{',mask))!=1:raise ValueError('TEST_PRO不唯一')
    depth=1;i=m.end()
    while depth and i<len(mask):
        depth+=(mask[i]=='{')-(mask[i]=='}');i+=1
    if depth:raise ValueError('TEST_PRO结构不完整')
    return m.start(),i


def flow_rows(text):
    start,end=flow_range(text);rows={};order=[]
    for line in text[start:end].splitlines():
        m=re.match(r'\s*(?://\s*)?([A-Za-z_]\w*)\s+\?',line)
        if m:
            if m[1] in rows:raise ValueError('FLOW测试项重名：'+m[1])
            rows[m[1]]=line;order.append(m[1])
    return rows,order


def outer_signature(text):
    # Only known declarations and individual schedule rows may be consumed.
    for start,end,_ in sorted(declaration_ranges(text).values(),reverse=True):text=text[:start]+text[end:]
    rows,_=flow_rows(text)
    for row in rows.values():text=text.replace(row,'',1)
    return normalized(outside_functions(text))


def operations(base,edited):
    if outer_signature(base.text)!=outer_signature(edited.text):
        raise ValueError('存在未识别的全局结构/流程钩子修改，不能自动回导')
    ops=[];a,b=functions(base.text),functions(edited.text)
    for name in sorted(a.keys()|b.keys()):
        before=a[name].source if name in a else None;after=b[name].source if name in b else None
        if normalized(flow_owned_body(before or ''))==normalized(flow_owned_body(after or '')):continue
        params=parameter_changes(before,after) if before and after else []
        ops.append(InputOperation('function',name,before,after,'parameter' if params else 'item-snapshot',tuple(params)))
    a,b=declaration_ranges(base.text),declaration_ranges(edited.text)
    for name in sorted(a.keys()|b.keys()):
        before=a[name][2] if name in a else None;after=b[name][2] if name in b else None
        if normalized(before or '')!=normalized(after or ''):ops.append(InputOperation('global',name,before,after))
    a,ao=flow_rows(base.text);b,bo=flow_rows(edited.text)
    for name in sorted(a.keys()|b.keys()):
        # Disabled rows are semantically different; normalized() strips comments.
        if (a.get(name) or '').split('// SBin')[0].strip()!=(b.get(name) or '').split('// SBin')[0].strip():
            ops.append(InputOperation('flow-row',name,a.get(name),b.get(name)))
    for order,name in enumerate(bo):
        before=ao[ao.index(name)-1] if name in ao and ao.index(name)>0 else None
        after=bo[order-1] if order else None
        if name not in ao or before!=after:ops.append(InputOperation('flow-order',name,before,after))
    for path in sorted(base.files.keys()|edited.files.keys()):
        if path.endswith(('.json','.txt','.md','.pln')):continue
        before=base.files.get(path);after=edited.files.get(path)
        if before==after:continue
        if not path.lower().endswith(('.pat','.dec')):raise ValueError('未支持的工程资源：'+path)
        from program_gen.core.debug_roundtrip import _digest
        ops.append(InputOperation('resource',path,_digest(before) if before is not None else None,_digest(after) if after is not None else None,resource_bytes=base64.b64encode(after).decode() if after is not None else None))
    return tuple(ops)


def compile_incremental(analysis,name):
    from program_gen.core.debug_project import decode_files
    from program_gen.core.debug_roundtrip import _package,_change
    base=_package(decode_files(analysis['_baseFiles']));edited=_package(decode_files(analysis['_editedFiles']))
    ops=operations(base,edited)
    if not ops:raise ValueError('没有可回导的差异')
    changes=[]
    for op in ops:
        row=_change(op.kind,op.name,op.before,op.after,'modified' if op.before is not None else 'added')
        row.update(mode=op.mode,parameterCandidates=list(op.parameters),canParameter=bool(op.parameters));changes.append(row)
        if op.kind=='resource':row['resourceBytes']=op.resource_bytes
    return {'schema':SCHEMA,'scope':'incremental','name':name,'target':analysis['target'],'targetId':analysis['targetId'],
            'baseFiles':analysis['_baseFiles'],'binding':analysis['_binding'],'changes':changes,
            'omitted':[],'unsupported':[],'resolutions':{},'validation':{'imported':True,'compiled':False,'hardware':False},
            'coverage':{'mode':'逐函数、参数/等待、全局符号、FLOW条目/顺序、PAT/DEC资源差异；不覆盖完整PLN'}}


def replay(base,changes):
    """Reconstruct evidence only, for validating serialized input operations."""
    from program_gen.core.debug_roundtrip import _digest
    files=dict(base.files);text=base.text
    for c in changes:
        kind,name=c['kind'],c['name'];after=c['after'] or ''
        if kind=='function':
            f=functions(text).get(name)
            text=text[:f.start]+after+text[f.end:] if f else after+'\n'+text
        elif kind=='global':
            d=declaration_ranges(text).get(name)
            text=text[:d[0]]+after+text[d[1]:] if d else after+'\n'+text
        elif kind=='flow-row':text=set_row(text,name,c['after'])
        elif kind=='flow-order':text=move_row(text,name,c['after'])
        elif kind=='resource':
            if c['after'] is None:files.pop(name,None)
            else:
                raw=base64.b64decode(c['resourceBytes'],validate=True)
                if _digest(raw)!=after:raise ValueError('资源字节与指纹不一致')
                files[name]=raw
        else:raise ValueError('未知增量输入类型')
    files[base.program_path]=text.encode('gbk');return files


def set_row(text,name,row):
    rows,_=flow_rows(text)
    if name in rows:
        start,end=flow_range(text)
        return text[:start]+text[start:end].replace(rows[name],row or '',1)+text[end:]
    if row is None:return text
    start,end=flow_range(text)
    return text[:end-1]+'\n'+row+'\n'+text[end-1:]


def move_row(text,name,anchor):
    rows,_=flow_rows(text)
    if name not in rows:raise ValueError('排序项缺少FLOW声明：'+name)
    start,end=flow_range(text);prefix,suffix=text[:start],text[end:];text=text[start:end]
    row=rows[name];text=text.replace(row,'',1)
    if anchor is not None:
        if anchor not in rows:raise ValueError('排序锚点不存在：'+anchor)
        pos=text.index(rows[anchor])+len(rows[anchor])
    else:
        start,_=flow_range(text);pos=text.index('{',start)+1
    return prefix+text[:pos]+'\n'+row+text[pos:]+suffix


def from_data(data):
    from program_gen.core.debug_roundtrip import _package,_binding
    from program_gen.core.debug_project import decode_files
    if data.get('scope')!='incremental' or not isinstance(data.get('name'),str) or not 0<len(data['name'].strip())<=120:
        raise ValueError('增量输入名称或范围无效')
    target=TargetKey(**data['target']);base=_package(decode_files(data['baseFiles']))
    if target.platform!='chroma' or base.program_path!=target.program_name+'.pln':raise ValueError('增量目标不匹配')
    if _binding(base)!=data['binding']:raise ValueError('增量基线指纹不匹配')
    # Recompute all operations; unknown or forged parameter maps cannot run.
    edited=_package(replay(base,data['changes']))
    rebuilt=compile_incremental({'target':asdict(target),'targetId':target.identity,'_binding':_binding(base),'_baseFiles':data['baseFiles'],
                                  '_editedFiles':{n:base64.b64encode(v).decode() for n,v in edited.files.items()}},data['name'])
    expected=[{k:c.get(k) for k in ('kind','name','before','after','mode','parameterCandidates','resourceBytes')} for c in rebuilt['changes']]
    actual=[{k:c.get(k) for k in ('kind','name','before','after','mode','parameterCandidates','resourceBytes')} for c in data['changes']]
    if expected!=actual:raise ValueError('增量操作与基线不一致')
    guards=data.get('writebackGuards',[])
    if not isinstance(guards,list) or len(guards)>1000 or any(not isinstance(g,dict) or set(g)!= {'sheet','cell','value'} or g['sheet'] not in ('FLOW','VERSION','ADDR_MAP') or not re.fullmatch(r'[A-Z]+[1-9]\d*',str(g['cell'])) or not isinstance(g['value'],str) for g in guards):raise ValueError('回写副本约束无效')
    if guards:rebuilt['writebackGuards']=guards
    return rebuilt


def apply_incremental(plan,profile):
    from program_gen.core.debug_roundtrip import _package,_conflict,RoundtripConflict,_parameters,_check_dependencies,_text,_binding,_digest
    from program_gen.core.debug_project import decode_files
    base=_package(decode_files(profile['baseFiles']));files={a.relative_path:a.content for a in plan.artifacts};current=_package(files)
    conflicts=[]
    if asdict(plan.target)!=profile['target']:raise RoundtripConflict([_conflict('target','增量目标','目标变化须重新回导','','','',resolvable=False)])
    signature=profile['binding'].get('@configuration')
    if signature and signature!=_binding(current).get('@configuration'):
        raise RoundtripConflict([_conflict('hardware','硬件布局','通信引脚/Site/存储布局改变，须重新审核','','','',resolvable=False)])
    text=current.text
    # Allocate new FLOW-owned numbers without changing existing item numbering.
    used=[int(v) for v in re.findall(r'\bTEST_NUM\s*=\s*(\d+)',structural_mask(text))]
    number=10000
    for c in profile['changes']:
        kind,name,before,after=(c[k] for k in ('kind','name','before','after'))
        if kind=='function':f=functions(text).get(name);generated=f.source if f else None
        elif kind=='global':d=declaration_ranges(text).get(name);generated=d[2] if d else None
        elif kind=='resource':generated=_digest(files[name]) if name in files else None
        elif kind=='flow-row':generated=flow_rows(text)[0].get(name)
        else:continue
        canon=lambda s:((s or '').strip() if kind=='flow-row' else normalized(flow_owned_body(s or '')) if kind=='function' else normalized(s or ''))
        result=after
        if c['mode']=='parameter':result=_parameters(c,generated or '',profile,conflicts)
        elif canon(generated)!=canon(before) and canon(generated)!=canon(after):
            conflicts.append(_conflict(c['id'],name,'同一输入被母本和调试版本同时修改',before,after,generated,resolvable=False));continue
        if kind=='function':
            if generated:result=restore_test_number(result or '',generated)
            elif result:
                while any(abs(number-v)<1000 for v in used):number+=1000
                result=re.sub(r'(\bTEST_NUM\s*=\s*)\d+',lambda m:m[1]+str(number),result,count=1);used.append(number)
            f=functions(text).get(name);text=text[:f.start]+(result or '')+text[f.end:] if f else (result or '')+'\n'+text
        elif kind=='global':
            d=declaration_ranges(text).get(name);text=text[:d[0]]+(result or '')+text[d[1]:] if d else (result or '')+'\n'+text
        elif kind=='resource':
            if result is None:files.pop(name,None)
            else:files[name]=base64.b64decode(c['resourceBytes'],validate=True)
        elif kind=='flow-row':text=set_row(text,name,result)
    original_rows,original_order=flow_rows(current.text)
    for c in profile['changes']:
        if c['kind']!='flow-order':continue
        name=c['name'];old=c['before'];new=c['after']
        if name in original_order:
            # Ignore unrelated newly inserted items when checking predecessor.
            base_order=flow_rows(base.text)[1];filtered=[n for n in original_order if n in base_order]
            predecessor=filtered[filtered.index(name)-1] if filtered.index(name)>0 else None
            if predecessor!=old:
                conflicts.append(_conflict(c['id'],name,'同一测试项的顺序也被母本修改',old,new,predecessor,resolvable=False));continue
        text=move_row(text,name,new)
    if conflicts:raise RoundtripConflict(conflicts)
    from program_gen.core.dynamic_pattern import expand_for_validation
    validation,dynamic=expand_for_validation(text,files)
    deps=dict(profile,changes=[dict(c,kind='helper' if c['kind']=='function' else c['kind']) for c in profile['changes']])
    _check_dependencies(validation,files,deps,conflicts)
    if not set(flow_rows(text)[0])<=set(functions(text)):raise ValueError('FLOW存在缺失测试主体')
    if conflicts:raise RoundtripConflict(conflicts)
    files[current.program_path]=text.encode('gbk')
    # Rebase provenance to this generation so a second debug cycle retains all edits.
    effective=compile_incremental({'target':asdict(plan.target),'targetId':plan.target.identity,'_binding':_binding(current),
        '_baseFiles':{n:base64.b64encode(v).decode() for n,v in current.files.items()},
        '_editedFiles':{n:base64.b64encode(v).decode() for n,v in files.items()}},profile['name'])
    if profile.get('writebackGuards'):effective['writebackGuards']=profile['writebackGuards']
    for name,data in [('roundtrip-profile.json',effective),('roundtrip-applied.json',{'schema':SCHEMA,'scope':'incremental','changes':profile['changes'],'dynamicChecks':dynamic,'validation':{'compiled':False,'hardware':False}})]:
        files[name]=json.dumps(data,ensure_ascii=False,indent=2).encode()
    artifacts=[]
    for a in plan.artifacts:
        if a.relative_path not in files:continue
        artifacts.append(replace(a,content=files.pop(a.relative_path),release_blockers=a.release_blockers+('ROUNDTRIP:UNVERIFIED',)))
    artifacts.extend(ArtifactPlan(n,v,'RESOURCE',('incremental',)) for n,v in files.items())
    return RenderPlan.from_artifacts(plan.target,tuple(artifacts))
