"""CP-independent projections of uniquely owned scalar fields and clocked steps."""
import re
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import calls, normalized, flow_owned_body

def arguments(source, name):
    return [[(source[slice(*span)].strip(),span) for span in spans] for call,spans in calls(source) if call==name]

def extend_fields(editor,profile,result):
    info=editor.by_name['FLOW'];labels=[c['label'] for c in info['columns']]
    records=[(rn,dict(zip(labels,[v['value'] for v in row]))) for rn,row in enumerate(info['rows'][1:],2)]
    def put(row,label,value,pending):
        col=labels.index(label);old=info['rows'][row-1][col]['value']
        if str(old)==str(value):return
        pending.append({'sheet':'FLOW','cell':info['columns'][col].get('letter',get_column_letter(col+1))+str(row),'old':old,'value':value})
    for c in profile['changes']:
        if c['kind']!='function' or c['id'] in result['consumed'] or not c.get('before') or not c.get('after'):continue
        rows=[(rn,d) for rn,d in records if str(d.get('CP NO')).casefold()==profile['target']['cp'].casefold() and str(d.get('item')).casefold()==c['name'].casefold()]
        if not rows:continue
        before,after=c['before'],c['after'];pending=[];expected=before;edits=[]
        # A HEX row owns one download identity, even when debug adds a prelude.
        if len(rows)==1 and str(rows[0][1].get('mode')).lower()=='hex':
            rn,d=rows[0];old=str(d.get('step'));pattern=arguments(after,'JUDGE_PAT')
            if not pattern:continue
            a=pattern[-1]
            if len(a)!=2 or not re.fullmatch(r'[A-Za-z_]\w*',a[0][0]) or a[1][0]!='__'+a[0][0]:continue
            original=arguments(before,'JUDGE_PAT')
            if len(original)!=1 or original[0][0][0]!=old or original[0][1][0]!='__'+old:continue
            put(rn,'step',a[0][0],pending)
            for (_,span),(new,_) in reversed(list(zip(original[0],a))):
                expected=expected[:span[0]]+new+expected[span[1]:]
        elif len(rows)==2 and all(str(d.get('mode')).lower()=='swd' and str(d.get('meas pin'))=='DC' for _,d in rows):
            call='JUDGE_V_PPMU' if all(d.get('UNIT')=='V' for _,d in rows) else 'JUDGE_I_PPMU'
            a,b=arguments(before,call),arguments(after,call)
            if len(a)!=2 or len(b)!=2:continue
            valid=True
            for ((rn,d),old,new) in zip(rows,a,b):
                unit=str(d.get('UNIT'));valid &= len(old)==len(new)==4 and old[0][0]==new[0][0]=='MT_GROUP_PINS' and old[3][0]==new[3][0]
                if not valid:break
                for k,label in ((1,'low_range(%)'),(2,'high_range(%)')):
                    x=re.fullmatch(r'([+-]?[\d.]+)'+re.escape(unit),old[k][0]);y=re.fullmatch(r'([+-]?[\d.]+)'+re.escape(unit),new[k][0])
                    try:valid &= bool(x and y) and float(d[label])==float(x[1])
                    except (ValueError,TypeError):valid=False
                    if not valid:break
                    put(rn,label,y[1],pending);edits.append((old[k][1],new[k][0]))
            if not valid:continue
            for (start,end),value in sorted(edits,reverse=True):expected=expected[:start]+value+expected[end:]
        elif len(rows)==1 and str(rows[0][1].get('mode')).lower()=='keil' and 'FRUN_CLK(' in after and profile.get('baseFiles'):
            import base64
            from program_gen.core.debug_incremental import replay
            from program_gen.core.debug_roundtrip import _package
            from program_gen.core.clock_sequence_reverse import model
            rn,d=rows[0]
            try:
                files=replay(_package({n:base64.b64decode(b) for n,b in profile['baseFiles'].items()}),profile['changes'])
                facts=model(after,files)
                if facts['levels']!=str(d.get('target')) or facts['power']!=d.get('Vcc'):continue
            except ValueError:continue
            put(rn,'step',facts['step'],pending);put(rn,'meas pin','+'.join(facts['pins']),pending)
            if not pending:continue
            result['changes'].extend(pending)
            result['projections'].append({'id':c['id'],'kind':'function','name':c['name'],'clockSequence':facts,'expected':after})
            result['consumed'].append(c['id']);continue
        else:continue
        if not pending:continue
        for change in pending:
            previous=next((v for v in result['changes'] if (v['sheet'],v['cell'])==(change['sheet'],change['cell'])),None)
            if previous and previous!=change:raise ValueError('回写字段冲突：'+change['cell'])
            if not previous:result['changes'].append(change)
        projection={'id':c['id'],'kind':'function','name':c['name'],'expected':expected}
        if len(rows)==1 and str(rows[0][1].get('mode')).lower()=='hex':projection['downloadPattern']=a[0][0]
        result['projections'].append(projection)
        if normalized(flow_owned_body(expected))==normalized(flow_owned_body(after)):result['consumed'].append(c['id'])
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result.get('unresolved',[]) if u['item'] not in done]
    return result
