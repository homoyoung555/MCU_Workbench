"""Recover a proved linear phase before a remaining debug suffix."""
import base64
import re
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import calls,structural_mask,functions
from program_gen.core.sequence_reverse import _pattern,reverse_firmware_function
from gui.roundtrip_excel_completion import sessions


def prefix(session, files):
    patterns=[]
    for name,spans in calls(session):
        if name!='JUDGE_PAT':continue
        args=[session[slice(*s)].strip() for s in spans]
        if len(args)!=2:raise ValueError('非静态Pattern端点')
        facts=_pattern(*args,files);patterns.append((args,facts))
        if facts[0]!='compare':continue
        end=session.index(';',spans[-1][1])+1
        source='F(){'+session[:end]+'POWER_OFF();}'
        phases=reverse_firmware_function(source,files)
        if len(phases)!=1:raise ValueError('前缀不是唯一线性phase')
        return {'facts':phases[0],'end':end,'patterns':patterns}
    raise ValueError('没有可证明的数字比较终点')


def extend_partial_sequences(editor,profile,result):
    from gui.roundtrip_writeback import _same_source
    from gui.roundtrip_projection import timing_contract_200ns
    from program_gen.core.debug_roundtrip import _package
    from program_gen.core.debug_incremental import replay
    from program_gen.core.run_sequence import parse_run_sequence_step,LevelSequenceAction,SendCodeAction
    from program_gen.platforms.chroma.firmware_test_renderer import action_pattern_span,compare_pattern_span
    from program_gen.core.pattern_link_names import PatternLinkNameResolver
    from program_gen.core.pattern_reverse_links import pattern_users_agree
    if not profile.get('baseFiles'):return result
    base={n:base64.b64decode(v) for n,v in profile['baseFiles'].items()};edited=replay(_package(base),profile['changes'])
    if not timing_contract_200ns(_package(edited).text):return result
    before_sources={n:f.source for n,f in functions(_package(base).text).items()}
    after_sources=dict(before_sources);after_sources.update({c['name']:c.get('after') or '' for c in profile['changes'] if c['kind']=='function'})
    flow=editor.by_name['FLOW'];labels=[c['label'] for c in flow['columns']];cp=profile['target']['cp']
    records=[(rn,dict(zip(labels,[v['value'] for v in r]))) for rn,r in enumerate(flow['rows'][1:],2)]
    for c in profile['changes']:
        if c['kind']!='function' or c['id'] in result['consumed'] or not c.get('before') or not c.get('after'):continue
        rows=[(rn,d) for rn,d in records if str(d.get('CP NO')).casefold()==cp.casefold() and str(d.get('item')).casefold()==c['name'].casefold()]
        if not rows or not all(str(d.get('mode')).lower() in ('keil','hex') for _,d in rows):continue
        prior=next((p for p in result['projections'] if p['id']==c['id']),None)
        before=prior['expected'] if prior else c['before'];a,b=sessions(before),sessions(c['after'])
        if len(a)!=len(rows) or len(b)!=len(rows):continue
        pending=[];edits=[];mapping={};resources=[]
        try:
            for (rn,d),old,new in zip(rows,a,b):
                if str(d.get('mode')).lower()!='keil':continue
                x,y=prefix(old[2],base),prefix(new[2],edited)
                # Native phase owns its completed prefix, not any statements after
                # the compare. Old custom suffixes need another explicit model.
                if not re.fullmatch(r'\s*POWER_OFF\s*\(\s*\)\s*;\s*',structural_mask(old[2][x['end']:])):continue
                if x['facts']==y['facts']:continue
                f=y['facts'];actions=[v for v in parse_run_sequence_step(f['step'],'UNUSED') if isinstance(v,(LevelSequenceAction,SendCodeAction))]
                # Legacy send framing is explicitly preserved; do not rename labels.
                if any(isinstance(v,SendCodeAction) for v in actions):continue
                spans=[action_pattern_span(v) for v in actions]+[compare_pattern_span(f['compare_pins'],tuple(f['compare_levels']))]
                if len(spans)!=len(y['patterns']):continue
                for generated,(actual,_) in zip(spans,y['patterns']):
                    ga,gb=generated;aa,ab=actual
                    gn,_,gl=ga.partition(':');an,_,al=aa.partition(':')
                    if gl!=al or gb.replace(gn,an,1)!=ab:raise ValueError('Pattern标签协议不能映射')
                    if gn!=an:
                        if gn in mapping and mapping[gn]!=an:raise ValueError('同一波形被映射成多个资源')
                        mapping[gn]=an
                    resources.append('pat/'+an+'.pat')
                recipe='RUN_SEQUENCE-JUDGE' if any(str(r.get('mode')).lower()=='hex' for _,r in rows) else 'RUN_SEQUENCE(SESSION=NEW)-JUDGE'
                values={'step':f['step'],'Vcc':f['power_profile'],'meas pin':'+'.join(f['compare_pins']),'target':f['compare_levels'],'UNIT':'/','Recipe':recipe}
                if f['sub']:values['sub']=f['sub']
                for label,value in values.items():
                    col=labels.index(label);v=d.get(label)
                    if str(v if v is not None else '')!=str(value):pending.append({'sheet':'FLOW','cell':get_column_letter(col+1)+str(rn),'old':v,'value':str(value)})
                edits.append((old[0],old[1],new[2][:y['end']]+'\nPOWER_OFF();'))
            if not edits:continue
            available={n[4:-4] for n in edited if n.startswith('pat/') and n.endswith('.pat')}
            # A CP-wide rename must not alter other items. Keep the per-item
            # original name in the residual while still recovering its step.
            incompatible={old:new for old,new in mapping.items() if not pattern_users_agree(before_sources,after_sources,c['name'],{old:new},available)}
            if incompatible:
                for old,new in incompatible.items():
                    edits=[(start,end,re.sub(r'\b(?:__)?'+re.escape(new)+r'\b',lambda m:('__' if m[0].startswith('__') else '')+old,value)) for start,end,value in edits]
                mapping={old:new for old,new in mapping.items() if old not in incompatible}
            links=list(result.get('patternLinks',getattr(editor,'pattern_links',())))
            for old,new in mapping.items():
                resolved=PatternLinkNameResolver(links).resolve(cp,'chroma',old)
                if resolved not in (old,new):raise ValueError('已有波形映射冲突')
                if resolved!=new:links.append({'cp':cp,'item':c['name'],'phase':'reverse','role':'config','platform':'chroma','original':old,'pattern':new})
            for entry in pending:
                previous=next((v for v in result['changes'] if (v['sheet'],v['cell'])==(entry['sheet'],entry['cell'])),None)
                if previous and previous!=entry:raise ValueError('线性前缀回写单元格冲突')
            expected=before
            for start,end,value in sorted(edits,reverse=True):expected=expected[:start]+value+expected[end:]
            for entry in pending:
                if entry not in result['changes']:result['changes'].append(entry)
            if links!=list(getattr(editor,'pattern_links',())):result['patternLinks']=links
            projection=prior or {'id':c['id'],'kind':'function','name':c['name']}
            projection.update(expected=expected,sequenceResources=resources)
            projection.setdefault('patternMappings',{}).update(mapping)
            if not prior:result['projections'].append(projection)
            if _same_source(expected,c['after']):result['consumed'].append(c['id'])
        except ValueError as error:result['unresolved'].append({'item':c['name'],'reason':'线性前缀保留：'+str(error)})
    return result
