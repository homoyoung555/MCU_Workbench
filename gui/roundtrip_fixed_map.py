"""Reverse explicit fixed register segments, never infer dynamic DAC defaults."""
import base64
import re
import pandas as pd
from openpyxl.utils.cell import get_column_letter
from program_gen.core.addr_map import compile_addr_map_catalog, _segment_specs
from program_gen.core.chroma_source import structural_mask, functions

_INT = r'(?:0[xX][0-9a-fA-F]+|\d+)'
_TERM = re.compile(r'\(\s*(' + _INT + r'|[A-Za-z_]\w*\s*\[\s*SOCKET\s*\])\s*<<\s*(\d+)\s*\)')


def assignments(source, symbol):
    """Only the generator's explicit, non-overlapping shifted-term grammar."""
    masked = structural_mask(source)
    matches = list(re.finditer(r'\b'+re.escape(symbol)+r'\s*\[\s*SOCKET\s*\]\s*=(?!=)([^;]+);', masked))
    result = []
    for m in matches:
        terms = {}; end = m.start(1)
        for t in _TERM.finditer(masked, m.start(1), m.end(1)):
            gap = masked[end:t.start()].strip()
            if gap != ('+' if terms else ''):raise ValueError('寄存器赋值不是明确的移位项求和')
            lsb = int(t[2])
            if lsb in terms:raise ValueError('寄存器位段重复')
            token = re.sub(r'\s+', '', t[1])
            terms[lsb] = (int(token, 16 if token.lower().startswith('0x') else 10) if re.fullmatch(_INT, token) else token, t.span(1))
            end = t.end()
        if not terms or masked[end:m.end(1)].strip():raise ValueError('寄存器赋值包含未知表达式')
        result.append(terms)
    return result


def prove_fixed_map_resources(expected, actual, updates):
    """Permit only approved page words or comment-only capture annotations."""
    from program_gen.core.pattern_reverse import reverse_page_pattern
    from program_gen.core.chroma_source import normalized
    allowed={(u['page'],u['word']):(u['before'],u['after']) for u in updates}
    checked=[]
    for name in sorted(expected.keys()|actual.keys()):
        if not name.endswith(('.pat','.dec')) or expected.get(name)==actual.get(name):continue
        if name not in expected or name not in actual:raise ValueError('资源新增或删除：'+name)
        if not name.endswith('.pat'):raise ValueError('非Pattern资源改变：'+name)
        if normalized(expected[name].decode('gb18030'))==normalized(actual[name].decode('gb18030')):
            checked.append({'name':name,'commentsOnly':True});continue
        words=reverse_page_pattern(expected[name],actual[name])
        if not words or any(allowed.get((w['page'],w['word']))!=(w['before'],w['after']) for w in words):
            raise ValueError('资源变化超出已确认默认字：'+name)
        checked.append({'name':name,'words':words})
    return checked


def verify_fixed_map_equivalence(profile, plan, updates=()):
    """A global default projection must not silently alter unedited consumers."""
    from program_gen.core.debug_incremental import replay
    from program_gen.core.debug_roundtrip import _package
    from gui.roundtrip_writeback import _same_source
    base={n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}
    expected=replay(_package(base),profile['changes'])
    actual={a.relative_path:a.content for a in plan.artifacts}
    left=functions(_package(expected).text);right=functions(_package(actual).text)
    changed=[n for n in left.keys()|right.keys() if n not in left or n not in right or not _same_source(left[n].source,right[n].source)]
    if changed:
        raise ValueError('共享ADDR_MAP回写影响了其他函数，需独立审核，未保存：'+', '.join(sorted(changed)[:12]))
    resources=prove_fixed_map_resources(expected,actual,updates)
    return {'fixedMapFunctionsChecked':len(left),'fixedMapResourceDifferences':resources}


def rewrite_literals(expression, updates):
    # Description may annotate named fields with defaults (FIELD[2:0]=0).
    # Use only their declared width for positioning; preserve the annotation.
    layout = re.sub(r'([A-Za-z_]\w*(?:\[\d+(?::\d+)?\])?)\s*=\s*(?:\d+\x27[hHbBdD][0-9a-fA-F_]+|0[xX][0-9a-fA-F]+|\d+)\s*(?=,|}|$)', r'\1', expression)
    segments = list(reversed(_segment_specs(layout, context='回导固定段')))
    parts = list(re.finditer(r'[^,{}]+', expression))
    if len(parts) != len(segments):raise ValueError('映射表达式无法完整分段')
    edits = []
    for segment, part in zip(segments, parts):
        if segment.lsb not in updates:continue
        width, old, new = updates[segment.lsb]
        if segment.width != width or segment.literal_value != old:
            raise ValueError('description与CP addr map的固定段不一致')
        leading = len(part[0])-len(part[0].lstrip()); trailing = len(part[0].rstrip())
        edits.append((part.start()+leading, part.start()+trailing, f"{width}'h{new:X}"))
    if len(edits) != len(updates):raise ValueError('映射缺少对应固定段')
    for start,end,value in sorted(edits,reverse=True):expression=expression[:start]+value+expression[end:]
    return expression


def extend_fixed_maps(editor, profile, result):
    from gui.roundtrip_writeback import _same_source
    if 'ADDR_MAP' not in editor.by_name or not profile.get('baseFiles'):return result
    info=editor.by_name['ADDR_MAP']; labels=[c['label'] for c in info['columns']]
    rows=[[c['value'] for c in row] for row in info['rows'][1:]]
    catalog=compile_addr_map_catalog(pd.DataFrame(rows,columns=labels))
    sources={}; full_sources=[]
    for name,encoded in profile['baseFiles'].items():
        if name.lower().endswith('.pln'):
            source=base64.b64decode(encoded).decode('gb18030');full_sources.append(source)
            sources.update({n:f.source for n,f in functions(source).items()})
    edited=dict(sources)
    edited.update({c['name']:c.get('after') or '' for c in profile['changes'] if c['kind']=='function'})
    cp=profile['target']['cp']
    for reg in catalog.registers:
        if not reg.applies_to(cp):continue
        symbol='REG_'+reg.register.upper(); segments={s.lsb:s for s in reg.segments}
        candidates=[]; updates={}; owners=set()
        # Skip registers absent from changed functions without parsing irrelevant code.
        changes=[c for c in profile['changes'] if c['kind']=='function' and c.get('before') and c.get('after') and symbol in c['before'] and c['id'] not in result['consumed']]
        if not changes:continue
        try:
            if sum(len(assignments(s,symbol)) for s in full_sources)!=sum(len(assignments(s,symbol)) for s in sources.values()):
                raise ValueError('寄存器存在未归属函数的赋值')
            for c in changes:
                if c['name'] not in sources or not _same_source(c['before'],sources[c['name']]):raise ValueError('函数基线证据不一致')
                old=assignments(c['before'],symbol); new=assignments(c['after'],symbol)
                if old==new:continue
                if len(old)!=1 or len(new)!=1:raise ValueError('寄存器初始化不唯一')
                a,b=old[0],new[0]
                if a.keys()!=b.keys() or a.keys()!=segments.keys():raise ValueError('位段位置或表达式结构改变')
                edits=[]
                for lsb,(value,span) in a.items():
                    next_value=b[lsb][0]
                    if value==next_value:continue
                    s=segments[lsb]
                    if s.literal_value is None or type(value) is not int or type(next_value) is not int:
                        raise ValueError('动态字段变化不能回写为固定默认值')
                    if value!=s.literal_value or not 0<=next_value<(1<<s.width):raise ValueError('固定段旧值或位宽不符')
                    u=(s.width,value,next_value)
                    if lsb in updates and updates[lsb]!=u:raise ValueError('共享固定段修改冲突')
                    updates[lsb]=u;edits.append((span,str(next_value)))
                if edits:
                    expected=c['before']
                    for (start,end),value in sorted(edits,reverse=True):expected=expected[:start]+value+expected[end:]
                    candidates.append((c,expected));owners.add(c['name'])
            if not updates:continue
            # Every observed source consumer must agree; never turn a local edit
            # into a global default merely because one function was changed.
            users=[]
            for name,source in edited.items():
                if symbol not in source:continue
                for values in assignments(source,symbol):
                    users.append(name)
                    if any(lsb not in values or values[lsb][0]!=u[2] for lsb,u in updates.items()):
                        raise ValueError('共享寄存器使用处未同步：'+name)
            if reg.storage_word(reg.default_real_value)!=reg.default_storage_word:raise ValueError('原默认字与反码不一致')
            value=reg.default_real_value
            for lsb,(width,old,new) in updates.items():
                mask=((1<<width)-1)<<lsb
                if (value&mask)>>lsb!=old:raise ValueError('原默认字与固定段不一致')
                value=(value&~mask)|(new<<lsb)
            rn=reg.row_index+2; record=dict(zip(labels,rows[reg.row_index]))
            word=f'{reg.storage_word(value):08X}'
            changed={'CP Data[31:0]':"32'h"+word[:4]+'_'+word[4:], 'CP addr map':rewrite_literals(str(record['CP addr map']),updates)}
            if record.get('description'):changed['description']=rewrite_literals(str(record['description']),updates)
            pending=[]
            for label,v in changed.items():
                cell=get_column_letter(labels.index(label)+1)+str(rn)
                entry={'sheet':'ADDR_MAP','cell':cell,'old':record[label],'value':v}
                previous=next((e for e in result['changes'] if e['sheet']=='ADDR_MAP' and e['cell']==cell),None)
                if previous and previous!=entry:raise ValueError('ADDR_MAP回写冲突：'+cell)
                if not previous:pending.append(entry)
            if any(any(p['id']==c['id'] for p in result['projections']) for c,_ in candidates):
                raise ValueError('同一函数已有其他投影，需要先应用后重新回导')
            result['changes'].extend(pending)
            for c,expected in candidates:
                result['projections'].append({'id':c['id'],'kind':'function','name':c['name'],'expected':expected,'fixedRegister':reg.register})
                if _same_source(expected,c['after']):result['consumed'].append(c['id'])
            result.setdefault('fixedMapUpdates',[]).append({'register':reg.register,'row':rn,'page':reg.page,'word':reg.page_row_index,'cps':sorted(reg.cp_tokens),'users':sorted(set(users)),'before':reg.default_storage_word,'after':reg.storage_word(value),'segments':[{'lsb':k,'width':v[0],'before':v[1],'after':v[2]} for k,v in sorted(updates.items())]})
        except (ValueError,KeyError,TypeError) as error:
            result['unresolved'].append({'item':reg.register,'reason':str(error)})
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result['unresolved'] if u['item'] not in done]
    return result
