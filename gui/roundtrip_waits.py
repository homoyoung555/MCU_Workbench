"""Project waits owned by existing Recipe operations, independent of item names."""
import re
from openpyxl.utils.cell import get_column_letter
from flow_recipe import parse_recipe,default_recipe
from program_gen.core.chroma_source import calls,structural_mask,normalized,flow_owned_body
from program_gen.core.recipe_trim import recipe_pattern_name
from program_gen.core.pattern_link_names import PatternLinkNameResolver


def _waits(source,call,args):
    mask=structural_mask(source,strings=False);result=[]
    for name,spans in calls(source):
        if name!=call or [source[slice(*s)].strip() for s in spans]!=args:continue
        end=spans[-1][1]+1
        tail=re.match(r'\s*;',mask[end:])
        if not tail:raise ValueError('调用结束位置不明确')
        start=end+tail.end()
        wait=re.match(r'\s*WAIT\s*\(\s*(\d+)\s*(mS|uS)\s*\)\s*;',mask[start:],re.I)
        result.append((start,start+wait.end() if wait else start,(wait[1]+wait[2].upper()) if wait else None))
    if len(result)>1:raise ValueError('等待所属操作不唯一')
    return result[0] if result else None


def _facts(before,after,anchors):
    settings={};edits=[]
    for module,key,call,args in anchors:
        a,b=_waits(before,call,args),_waits(after,call,args)
        if a is None and b is None:continue
        if a is None or b is None:raise ValueError('等待所属操作发生变化')
        if a[2]==b[2]:continue
        # Deletion is not treated as a zero wait: defaults can reintroduce it.
        if b[2] is None:raise ValueError('删除等待需要明确默认时间语义')
        settings[(module,key)]=(a[2],b[2]);edits.append((a[0],a[1],after[b[0]:b[1]]))
    expected=before
    for start,end,text in sorted(edits,reverse=True):expected=expected[:start]+text+expected[end:]
    return settings,expected


def _recipe(operations,settings):
    output=[]
    for op in operations:
        params={p.name:(p.value.canonical if hasattr(p.value,'canonical') else p.value) for p in op.parameters}
        for (module,key),(old,new) in settings.items():
            if module!=op.name:continue
            if key in params and params[key]!=old:raise ValueError('Recipe旧等待与原程序不一致')
            params[key]=new
        args=([op.argument] if op.argument else [])+[k+'='+str(v) for k,v in params.items()]
        output.append(op.name+('('+','.join(args)+')' if args else ''))
    text='-'.join(output);parse_recipe(text);return text


def extend_waits(editor,profile,result):
    info=editor.by_name['FLOW'];labels=[c['label'] for c in info['columns']]
    resolver=PatternLinkNameResolver(getattr(editor,'pattern_links',()))
    changes={c['name'].casefold():c for c in profile['changes'] if c['kind']=='function'}
    for rn,row in enumerate(info['rows'][1:],2):
        d=dict(zip(labels,[v['value'] for v in row]));kind=str(d.get('type')).lower()
        if str(d.get('CP NO')).casefold()!=profile['target']['cp'].casefold() or kind not in ('trim','verify') or str(d.get('mode')).lower()!='fbist':continue
        item=str(d.get('item'));names=[item+'_Verify'] if kind=='verify' else [item+'_Trim',item+'_Dac_Loop']
        selected=[changes.get(n.casefold()) for n in names]
        if any(c is None or not c.get('before') or not c.get('after') for c in selected):continue
        if sum(str(r[labels.index('CP NO')]['value']).casefold()==str(d['CP NO']).casefold() and str(r[labels.index('item')]['value']).casefold()==item.casefold() and str(r[labels.index('type')]['value']).lower()==kind for r in info['rows'][1:])!=1:continue
        try:
            ops=parse_recipe(d.get('Recipe') or default_recipe(item,kind,'fbist') or ('ENTER-JUDGE' if kind=='verify' else ''))
            if not ops or any(o.assignments or o.sram_capture for o in ops):continue
            modules=[o.name for o in ops]
            if any(modules.count(n)>1 for n in ('ENTER','TRIM','JUDGE','DAC_ADJ')):continue
            anchors=[]
            if 'ENTER' in modules:
                enter=next(o for o in ops if o.name=='ENTER')
                role=enter.named_parameter('ROLE')
                pattern=enter.named_parameter('PATTERN') or recipe_pattern_name(item,('trim mode' if kind=='trim' else 'verify mode') if not role else str(role).lower()+' mode')
                pattern=resolver.resolve(profile['target']['cp'],'chroma',pattern)
                anchors.append(('ENTER','WAIT','JUDGE_PAT',[pattern,'__'+pattern]))
            if kind=='trim' and 'TRIM' in modules and 'JUDGE' in modules and 'DAC_ADJ' not in modules:
                trim=next(o for o in ops if o.name=='TRIM')
                pattern=trim.named_parameter('PATTERN') or recipe_pattern_name(item,'trim dac')
                if not pattern.endswith('_dac'):continue
                helper=pattern[:-3]+'trim_data'
                from program_gen.core.logical_item import logical_dac_final_symbol
                anchors.extend([('TRIM','SWAIT',helper,['trimDac']),('JUDGE','SWAIT',helper,[logical_dac_final_symbol(item)])])
            facts=[]
            for c in selected:
                prior=next((p for p in result['projections'] if p['id']==c['id']),None)
                settings,expected=_facts(prior['expected'] if prior else c['before'],c['after'],anchors)
                facts.append((c,prior,settings,expected))
            settings=facts[0][2]
            if not settings:continue
            if any(f[2]!=settings for f in facts):raise ValueError('Trim与扫描共享Recipe等待改动不一致')
            value=_recipe(ops,settings);col=labels.index('Recipe');cell=info['columns'][col].get('letter',get_column_letter(col+1))+str(rn)
            entry={'sheet':'FLOW','cell':cell,'old':d.get('Recipe'),'value':value}
            existing=next((v for v in result['changes'] if v['sheet']=='FLOW' and v['cell']==cell),None)
            if existing and existing!=entry:raise ValueError('Recipe回写冲突')
            if not existing:result['changes'].append(entry)
            for c,prior,_,expected in facts:
                projection=prior or {'id':c['id'],'kind':'function','name':c['name']}
                projection['expected']=expected
                if prior is None:result['projections'].append(projection)
                if normalized(flow_owned_body(expected))==normalized(flow_owned_body(c['after'])) and c['id'] not in result['consumed']:result['consumed'].append(c['id'])
        except (ValueError,KeyError,IndexError,TypeError) as error:
            result['unresolved'].append({'item':item,'reason':'等待未回写：'+str(error)})
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result['unresolved'] if u['item'] not in done]
    return result
