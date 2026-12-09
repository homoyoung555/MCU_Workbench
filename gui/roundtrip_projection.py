"""Project bounded source semantics to existing workbook rows, no compilation."""
import base64,re
from decimal import Decimal, InvalidOperation
from openpyxl.utils.cell import get_column_letter
from program_gen.core.sequence_reverse import reverse_firmware_function
from program_gen.core.pattern_reverse import reverse_page_pattern, _parse
from program_gen.core.addr_map import _parse_verilog_int
from program_gen.core.chroma_source import structural_mask


def timing_contract_200ns(text):
    text=structural_mask(text,strings=False)
    return bool(re.search(r"\bTIME\s+FSCLK_TYP\s*=\s*200(?:\.0+)?nS\s*;",text,re.I)) and re.findall(r"\bRATEN\s*\(\s*TS1\s*,\s*([^,)]+)\s*\)",text)==['FSCLK_TYP'] and len(re.findall(r"\bFSCLK_TYP\s*=(?!=)",text))==1



def _page_words(editor,cp):
    info=editor.by_name['VERSION'];labels=[c['label'] for c in info['columns']]
    sizes=[row[labels.index('page word')]['value'] for row in info['rows'][1:]
           if str(row[labels.index('CP num')]['value']).casefold()==cp.casefold()]
    if len(sizes)!=1:raise ValueError('VERSION目标CP不唯一')
    try:value=Decimal(str(sizes[0]))
    except InvalidOperation:raise ValueError('VERSION.page word必须是正整数')
    if not value.is_finite() or value<=0 or value!=value.to_integral_value():
        raise ValueError('VERSION.page word必须是正整数')
    return int(value)


def extend_projection(editor,profile,result):
    if not profile.get('baseFiles'):return result
    from program_gen.core.debug_incremental import replay
    from program_gen.core.debug_roundtrip import _package
    base={n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}
    edited=replay(_package(base),profile['changes'])
    def changes_for(sheet,row,values):
        info=editor.by_name[sheet];cols={c['label']:i for i,c in enumerate(info['columns'])};out=[]
        for label,value in values.items():
            col=cols[label];old=info['rows'][row-1][col]['value']
            if str(old if old is not None else '')==str(value):continue
            out.append({'sheet':sheet,'cell':info['columns'][col].get('letter',get_column_letter(col+1))+str(row),'old':old,'value':str(value)})
        return out
    def merge(rows):
        for row in rows:
            old=next((c for c in result['changes'] if (c['sheet'],c['cell'])==(row['sheet'],row['cell'])),None)
            if old and old!=row:raise ValueError('回写冲突：'+row['cell'])
            if not old:result['changes'].append(row)
    flow=editor.by_name['FLOW'];labels=[c['label'] for c in flow['columns']]
    for c in profile['changes']:
        if c['kind']!='function' or c['id'] in result['consumed']:continue
        rows=[]
        for rn,row in enumerate(flow['rows'][1:],2):
            d=dict(zip(labels,[v['value'] for v in row]))
            if str(d.get('CP NO')).casefold()==profile['target']['cp'].casefold() and str(d.get('item')).casefold()==c['name'].casefold():rows.append((rn,d))
        if not rows or any(str(d.get('mode')).lower() not in ('hex','keil') for _,d in rows):continue
        try:
            if not timing_contract_200ns(_package(edited).text):raise ValueError('TS1=200ns时序契约无法确认，保留代码快照')
            phases=reverse_firmware_function(c['after'] or '',edited)
            if len(phases)>len(rows):raise ValueError('目标阶段数超过源行，需显式增加FLOW行后重试')
            pending=[]
            for (rn,d),phase in zip(rows,phases):
                recipe='RUN_SEQUENCE(SESSION=NEW'+(',SEND=LEGACY_LAST_BIT' if phase.get('send_frame')=='LEGACY_LAST_BIT' else '')+')-JUDGE'
                pending+=changes_for('FLOW',rn,{'sub':phase['sub'],'mode':'keil','Recipe':recipe,'step':phase['step'],'Vcc':phase['power_profile'],'meas pin':'+'.join(phase['compare_pins']),'target':phase['compare_levels'],'UNIT':'/'})
            for rn,d in rows[len(phases):]:pending+=changes_for('FLOW',rn,{label:'' for label in labels})
            merge(pending);result['consumed'].append(c['id'])
            result['projections'].append({'id':c['id'],'kind':'function','name':c['name'],'expected':c['after'],'sequence':phases})
        except ValueError as error:result['unresolved'].append({'item':c['name'],'reason':str(error)})
    resources=[c for c in profile['changes'] if c['kind']=='resource' and re.fullmatch(r'pat/fbist_page_(prog|read)_([A-Za-z_]\w*)\.pat',c['name']) and c.get('before') and c.get('after')]
    decoded={};errors={}
    for c in resources:
        try:decoded[c['name']]=reverse_page_pattern(base[c['name']],edited[c['name']])
        except ValueError as error:errors[c['name']]=str(error)
    if resources and 'ADDR_MAP' in editor.by_name:
        info=editor.by_name['ADDR_MAP'];cols=[c['label'] for c in info['columns']]
        for c in resources:
            path=c['name'];counterpart=path.replace('_prog_','_read_') if '_prog_' in path else path.replace('_read_','_prog_')
            try:
                evidence=decoded.get(path,decoded.get(counterpart))
                if not evidence:raise ValueError(errors.get(path,'缺少可核对的读写数据'))
                other,_=_parse(edited[counterpart]);own,_=_parse(edited[path]);pending=[]
                file_page=re.fullmatch(r'pat/fbist_page_(?:prog|read)_([A-Za-z_]\w*)\.pat',path)[1]
                for word in evidence:
                    if word['page']!=file_page:raise ValueError('Pattern文件与ADDR_MAP页标识不一致')
                    key=(word['page'],word['word'])
                    if own[key]['value']!=word['after'] or other[key]['value']!=word['after']:raise ValueError('写入与读回比较值不一致')
                    rows=[(rn,dict(zip(cols,[v['value'] for v in row]))) for rn,row in enumerate(info['rows'][1:],2) if str(row[cols.index('Word No.')]['value']).casefold()==word['page'].casefold()]
                    if len(rows)!=_page_words(editor,profile['target']['cp']):
                        raise ValueError('ADDR_MAP页面行数与目标VERSION.page word不一致')
                    rn,d=rows[word['word']];old=_parse_verilog_int(d["CP Data[31:0]"],context="回写旧值")
                    if old!=word['before']:raise ValueError('ADDR_MAP旧默认值已变化')
                    value=f"{word['after']:08X}"
                    pending+=changes_for('ADDR_MAP',rn,{'CP Data[31:0]':"32'h"+value[:4]+'_'+value[4:]})
                    if str(d['data type']).casefold()=='reserved':pending+=changes_for('ADDR_MAP',rn,{'data type':'fixed'})
                merge(pending)
                if path not in errors:result['consumed'].append(c['id'])
                else:result['unresolved'].append({'item':path,'reason':'字数据已回写，但数据之外另有向量修改，继续保留差异：'+errors[path]})
                result['projections'].append({'id':c['id'],'kind':'resource','name':path,'words':evidence,'expected':base64.b64encode(edited[path]).decode(),'partial':path in errors})
            except (ValueError,KeyError,IndexError) as error:result['unresolved'].append({'item':path,'reason':str(error)})
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result['unresolved'] if u['item'] not in done]
    return result
