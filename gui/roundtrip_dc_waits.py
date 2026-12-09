"""Reverse the settle interval between a DC force and its corresponding judge."""
import re
from flow_recipe import default_recipe,parse_recipe
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import structural_mask,normalized


def measure_waits(source):
    mask=structural_mask(source,strings=False)
    expression=re.compile(r'(FORCE_[VI]_PPMU\s*\([^;]*\)\s*;)(\s*(?:WAIT\s*\(\s*(\d+)\s*(mS|uS)\s*\)\s*;)?\s*)(JUDGE_[VI]_PPMU\s*\([^;]*\)\s*;)',re.I)
    return [(normalized(m[1]+m[5]),m.span(2),(m[3]+m[4].upper()) if m[3] else None) for m in expression.finditer(mask)]


def extend_dc_waits(editor,profile,result):
    from gui.roundtrip_writeback import _same_source
    flow=editor.by_name['FLOW'];labels=[c['label'] for c in flow['columns']]
    records=[(i,dict(zip(labels,[c['value'] for c in r]))) for i,r in enumerate(flow['rows'][1:],2)]
    for c in profile['changes']:
        if c['kind']!='function' or not c.get('before') or not c.get('after') or c['id'] in result['consumed']:continue
        rows=[(rn,d) for rn,d in records if str(d.get('CP NO')).casefold()==profile['target']['cp'].casefold() and str(d.get('item')).casefold()==c['name'].casefold()]
        if len(rows)!=2 or not all(str(d.get('mode')).lower()=='swd' and str(d.get('meas pin'))=='DC' for _,d in rows):continue
        from program_gen.core.dc_parametric import _VARIANTS
        if frozenset(str(d.get('sub')).casefold() for _,d in rows) not in _VARIANTS:continue
        recipes=[parse_recipe(d.get('Recipe') or 'DC_TEST') for _,d in rows]
        if any(len(r)!=1 or r[0].name!='DC_TEST' for r in recipes):continue
        prior=next((p for p in result['projections'] if p['id']==c['id']),None)
        before=prior['expected'] if prior else c['before']
        a,b=measure_waits(before),measure_waits(c['after'])
        if len(a)!=2 or len(b)!=2 or any(x[0]!=y[0] for x,y in zip(a,b)):continue
        pending=[];edits=[]
        for (rn,d),old,new,recipe in zip(rows,a,b,recipes):
            if old[2]==new[2]:continue
            wait=recipe[0].time_parameter('SWAIT');existing=(str(wait.amount)+wait.unit) if wait is not None else None
            if existing!=old[2] or new[2] is None:break
            pending.append({'sheet':'FLOW','cell':get_column_letter(labels.index('Recipe')+1)+str(rn),'old':d.get('Recipe'),'value':'DC_TEST(SWAIT='+new[2]+')'})
            edits.append((old[1],'\n    WAIT('+new[2][:-2]+('mS' if new[2].endswith('MS') else 'uS')+');\n    '))
        else:
            if not pending:continue
            for entry in pending:
                previous=next((v for v in result['changes'] if (v['sheet'],v['cell'])==(entry['sheet'],entry['cell'])),None)
                if previous and previous!=entry:raise ValueError('DC等待回写冲突')
                if not previous:result['changes'].append(entry)
            expected=before
            for (start,end),value in sorted(edits,reverse=True):expected=expected[:start]+value+expected[end:]
            projection=prior or {'id':c['id'],'kind':'function','name':c['name']}
            projection['expected']=expected
            if not prior:result['projections'].append(projection)
            if _same_source(expected,c['after']):result['consumed'].append(c['id'])
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result.get('unresolved',[]) if u['item'] not in done]
    return result
