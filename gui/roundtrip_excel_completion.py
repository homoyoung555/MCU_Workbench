"""Bounded native Excel projections, based on code structure rather than product names."""
import base64
import re
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import structural_mask, calls
from gui.roundtrip_fields import arguments


def sessions(source):
    """Non-nested top-level power sessions with original source offsets."""
    mask=structural_mask(source,strings=False)
    if re.search(r'\b(?:for|while|if|switch|goto|do)\b',mask):return []
    starts=list(re.finditer(r'\bPOWER_ON\s*\([^;]*\)\s*;',mask))
    stops=list(re.finditer(r'\bPOWER_OFF\s*\(\s*\)\s*;',mask))
    if len(starts)!=len(stops):return []
    if any(a.end()>b.start() or i+1<len(starts) and b.end()>starts[i+1].start() for i,(a,b) in enumerate(zip(starts,stops))):return []
    return [(a.start(),b.end(),source[a.start():b.end()]) for a,b in zip(starts,stops)]


def download_session(source):
    text=structural_mask(source,strings=False)
    text=re.sub(r'\bTEST_NUM\s*\+\+\s*;|\bTEST_NO\s*\(\s*TEST_NUM\s*\)\s*;|\bDATALOG_MSG\s*=\s*"[^"\\]*"\s*;','',text)
    m=re.fullmatch(r'\s*POWER_ON\(\s*(VCC_MIN|VCC_TYP|VCC_MAX)\s*\)\s*;\s*JUDGE_PAT\(\s*([A-Za-z_]\w*)\s*,\s*__\2\s*\)\s*;\s*POWER_OFF\(\s*\)\s*;\s*',text)
    return {'power':m[1],'pattern':m[2]} if m else None


def vih_cases(source):
    """Select cases only when the complete SWD VIH/VIL grammar is proved."""
    text=structural_mask(source,strings=False)
    text=re.sub(r'\bTEST_NUM\s*(?:=\s*\d+|\+\+)\s*;|\bTEST_NO\s*\(\s*TEST_NUM\s*\)\s*;|\bDATALOG_MSG\s*=\s*"[^"\\]*"\s*;','',text)
    text=re.sub(r'\s+','',text)
    begin=re.match(r'(?:void)?[A-Za-z_]\w*\(\)\{POWER_ON\((VCC_MIN|VCC_TYP|VCC_MAX)\);JUDGE_PAT\(([A-Za-z_]\w*),__\2\);',text)
    if not begin:return None
    end='PIN_MODE(VILVIH_ODD,NRZ,EDGE,ENABLE,IO_NRZ,OFF);PIN_MODE(VILVIH_EVEN,NRZ,EDGE,ENABLE,IO_NRZ,OFF);POWER_OFF();}'
    if not text.endswith(end):return None
    body=text[begin.end():-len(end)];cases=[];patterns=[begin[2]]
    block=re.compile(r'PIN_MODE\(VILVIH_ODD,(F[01]),EDGE,MASK,IO_ON,OFF\);PIN_MODE\(VILVIH_EVEN,(F[01]),EDGE,MASK,IO_ON,OFF\);JUDGE_PAT\(([A-Za-z_]\w*),__\3\);')
    while body:
        m=block.match(body)
        if not m:return None
        case=''.join('H' if x=='F1' else 'L' for x in (m[1],m[2]))
        if case in cases:return None
        cases.append(case);patterns.append(m[3]);body=body[m.end():]
    return {'cases':cases,'patterns':patterns,'power':begin[1]} if cases else None


def extend_excel(editor,profile,result):
    from flow_recipe import default_recipe
    from gui.roundtrip_writeback import _same_source
    from gui.roundtrip_schema import add_columns
    from gui.workbook_editor import WorkbookEditor
    from program_gen.core.debug_incremental import replay
    from program_gen.core.debug_roundtrip import _package
    from program_gen.core.pattern_link_names import PatternLinkNameResolver
    from program_gen.core.pattern_reverse_links import pattern_users_agree
    from program_gen.core.chroma_source import functions
    if not profile.get('baseFiles'):return result
    base={n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}
    files=replay(_package(base),profile['changes'])
    available={n[4:-4] for n,b in files.items() if n.startswith('pat/') and n.endswith('.pat') and re.search(rb'\bSPM_PATTERN\s*\(\s*'+re.escape(n[4:-4].encode())+rb'\s*\)',b)}
    cp=profile['target']['cp'];flow=editor.by_name['FLOW'];labels=[c['label'] for c in flow['columns']]
    records=[(i,dict(zip(labels,[c['value'] for c in r]))) for i,r in enumerate(flow['rows'][1:],2)]
    before_sources={n:f.source for n,f in functions(_package(base).text).items()}
    after_sources=dict(before_sources);after_sources.update({c['name']:c.get('after') or '' for c in profile['changes'] if c['kind']=='function'})
    def put(rn,label,value):
        col=labels.index(label);old=flow['rows'][rn-1][col]['value'] if rn<=flow['maxRow'] else None
        if str(old if old is not None else '')==str(value):return
        entry={'sheet':'FLOW','cell':get_column_letter(col+1)+str(rn),'old':old,'value':str(value)}
        previous=next((v for v in result['changes'] if (v['sheet'],v['cell'])==('FLOW',entry['cell'])),None)
        if previous and previous!=entry:raise ValueError('Excel回写冲突：'+entry['cell'])
        if not previous:result['changes'].append(entry)
    for c in profile['changes']:
        if c['kind']!='function' or c['id'] in result['consumed'] or not c.get('after'):continue
        rows=[(rn,d) for rn,d in records if str(d.get('CP NO')).casefold()==cp.casefold() and str(d.get('item')).casefold()==c['name'].casefold()]
        prior=next((p for p in result['projections'] if p['id']==c['id']),None)
        before=prior['expected'] if prior else c.get('before')
        recipe=(rows[0][1].get('Recipe') or default_recipe(str(rows[0][1].get('item')),str(rows[0][1].get('type')),str(rows[0][1].get('mode')))) if rows else ''
        if len(rows)==1 and str(recipe).strip()=='VIH_VIL_TEST' and str(rows[0][1].get('mode')).lower()=='swd' and before:
            old,new=vih_cases(before),vih_cases(c['after'])
            if not old or not new or old['power']!=new['power'] or not set(new['cases'])<=set(old['cases']):continue
            mapping={old['patterns'][0]:new['patterns'][0]}
            mapping.update({old['patterns'][old['cases'].index(case)+1]:pat for case,pat in zip(new['cases'],new['patterns'][1:])})
            mapping={a:b for a,b in mapping.items() if a!=b}
            if not set(mapping.values())<=available or not pattern_users_agree(before_sources,after_sources,c['name'],mapping,available):continue
            if 'cases' not in labels:
                columns=[{'sheet':'FLOW','label':'cases'}];editor=WorkbookEditor(add_columns(editor.raw,columns),editor.name)
                result.setdefault('schemaColumns',[]).extend(columns);flow=editor.by_name['FLOW'];labels=[v['label'] for v in flow['columns']]
            put(rows[0][0],'cases',','.join(new['cases']))
            links=list(result.get('patternLinks',getattr(editor,'pattern_links',())))
            for a,b in mapping.items():
                existing=PatternLinkNameResolver(links).resolve(cp,'chroma',a)
                if existing not in (a,b):raise ValueError('Pattern映射冲突：'+a)
                if existing!=b:links.append({'cp':cp,'item':c['name'],'phase':'reverse','role':'config','platform':'chroma','original':a,'pattern':b})
            if links!=list(getattr(editor,'pattern_links',())):result['patternLinks']=links
            projection=prior or {'id':c['id'],'kind':'function','name':c['name']}
            projection.update(expected=c['after'],patternMappings=mapping)
            if not prior:result['projections'].append(projection)
            result['consumed'].append(c['id']);continue
        # Each independent power session has a corresponding FLOW phase. Extra
        # statements stay in the residual; they are never executed by the importer.
        if before and rows and any(str(d.get('mode')).lower()=='hex' for _,d in rows):
            a,b=sessions(before),sessions(c['after'])
            if len(a)!=len(rows) or len(b)!=len(rows):continue
            edits=[];downloads=[]
            for (rn,d),x,y in zip(rows,a,b):
                if str(d.get('mode')).lower()!='hex':continue
                old,new=download_session(x[2]),download_session(y[2])
                if not old or not new or old['pattern']!=str(d.get('step')) or old['power']!=d.get('Vcc') or new['pattern'] not in available:continue
                if old==new:continue
                put(rn,'step',new['pattern']);put(rn,'Vcc',new['power']);edits.append((x[0],x[1],y[2]));downloads.append(new['pattern'])
            if edits:
                expected=before
                for start,end,text in sorted(edits,reverse=True):expected=expected[:start]+text+expected[end:]
                projection=prior or {'id':c['id'],'kind':'function','name':c['name']}
                projection.update(expected=expected,downloadPatterns=downloads)
                if not prior:result['projections'].append(projection)
                if _same_source(expected,c['after']):result['consumed'].append(c['id'])
        # An entirely new pure download item has no analogue to match by name.
        # Require its exact FLOW bin symbols to resolve to existing declarations.
        if not rows and not c.get('before'):
            parts=sessions(c['after']);fact=download_session(parts[0][2]) if len(parts)==1 else None
            if not fact or fact['pattern'] not in available:continue
            outer=c['after'][:parts[0][0]]+c['after'][parts[0][1]:]
            outer=structural_mask(outer,strings=False)
            outer=re.sub(r'\bTEST_NUM\s*=\s*\d+\s*;|\bTEST_NO\s*\(\s*TEST_NUM\s*\)\s*;|\bDATALOG_MSG\s*=\s*"[^"\\]*"\s*;','',outer)
            if not re.fullmatch(r'\s*(?:void\s+)?'+re.escape(c['name'])+r'\s*\(\s*\)\s*\{\s*\}\s*',outer):continue
            rowop=next((v for v in profile['changes'] if v['kind']=='flow-row' and v['name']==c['name'] and v.get('after')),None)
            if not rowop:continue
            bins=re.fullmatch(r'\s*'+re.escape(c['name'])+r'\s*\?\s*:\s*#C\(\s*(\w+)\s*,\s*(\w+)\s*\);\s*(?://[^\r\n]*)?',rowop['after'])
            if not bins:continue
            text=structural_mask(_package(files).text,strings=False);values=[]
            for symbol in bins.groups():
                matches=re.findall(r'\b'+re.escape(symbol)+r'\s*=!\s*(\d+)\s*;',text)
                if len(matches)!=1:break
                values.append(matches[0])
            if len(values)!=2 or not flow.get('appendableRows'):continue
            result.setdefault('appendRows',[]).append({'sheet':'FLOW','sourceRow':flow['appendableRows'][0],'copy':False})
            rn=flow['maxRow']+sum(v['sheet']=='FLOW' for v in result['appendRows'])
            for label,value in {'CP NO':cp,'item':c['name'],'sub':'down load code','type':'verify','mode':'hex','step':fact['pattern'],'Hbin':values[0],'Sbin':values[1],'Vcc':fact['power']}.items():put(rn,label,value)
            result['projections'].append({'id':c['id'],'kind':'function','name':c['name'],'expected':c['after'],'downloadPattern':fact['pattern'],'newFlow':True})
            result['consumed'].append(c['id'])
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result.get('unresolved',[]) if u['item'] not in done]
    return result
