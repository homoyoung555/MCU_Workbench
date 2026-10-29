"""Auditable, bounded reverse projection of Vrefbuf operations to FLOW cells.

Plans only. Actual writes reuse WorkbookEditor.apply and preserve original OOXML.
No C execution, guessed row offsets, or overwriting the source workbook.
"""
import re
from flow_recipe import parse_recipe,default_recipe
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import calls


def _duration(value):
    m=re.fullmatch(r'(\d+)(mS|uS)',value,re.I)
    if not m:raise ValueError('等待不能表示为Recipe时间参数')
    return m[1]+m[2].upper()


def _recipe(text,settings,item,kind,mode):
    calls=parse_recipe(text or default_recipe(item,kind,mode) or '')
    if not calls or any(c.name not in ('ENTER','TRIM','JUDGE','EXPORT') for c in calls):raise ValueError('Recipe结构不能唯一回写')
    for module in settings:
        if sum(c.name==module for c in calls)!=1:raise ValueError('Recipe模块不唯一：'+module)
    result=[]
    for call in calls:
        params={p.name:(p.value.canonical if hasattr(p.value,'canonical') else p.value) for p in call.parameters}
        for key,value in settings.get(call.name,{}).items():
            if key in params and params[key]!=value:raise ValueError('Recipe已有不同参数：'+call.name+'.'+key)
            params[key]=value
        args=([call.argument] if call.argument else [])+[k+'='+v for k,v in params.items()]
        result.append(call.name+('('+','.join(args)+')' if args else ''))
    value='\n'.join(result);parse_recipe(value);return value


def prepare_writeback(editor,profile):
    if profile.get('scope')!='incremental':raise ValueError('只支持正式增量输入的回写')
    info=editor.by_name['FLOW'];columns={c['label']:i for i,c in enumerate(info['columns'])}
    for required in ('CP NO','item','type','Recipe','meas pin','UNIT','low_range(%)','high_range(%)'):
        if required not in columns:raise ValueError('FLOW缺少列：'+required)
    proposals={};consumed=[];unresolved=[];recipe_settings={}
    def cell(row,label):return info['rows'][row-1][columns[label]]['value']
    def put(row,label,value):
        col=columns[label];address=info['columns'][col].get('letter',get_column_letter(col+1))+str(row)
        key=('FLOW',address);entry={'sheet':'FLOW','cell':address,'old':cell(row,label),'value':value}
        if key in proposals and proposals[key]!=entry:raise ValueError('多个测试项回写值不一致：'+address)
        proposals[key]=entry
    for change in profile['changes']:
        name=change['name']
        if change['kind']!='function' or not name.lower().startswith('vrefbuf'):continue
        try:
            if change['mode']!='parameter':raise ValueError('该函数仍需单项代码快照')
            m=re.fullmatch(r'(.+)_(Trim|Dac_Loop|Verify)',name)
            if not m:raise ValueError('测试项名称无法映射')
            item=m[1];kind='verify' if m[2]=='Verify' else 'trim'
            rows=[i+1 for i,row in enumerate(info['rows'][1:],start=1)
                  if str(row[columns['CP NO']]['value']).casefold()==profile['target']['cp'].casefold()
                  and str(row[columns['item']]['value']).casefold()==item.casefold()
                  and str(row[columns['type']]['value']).casefold()==kind]
            if len(rows)!=1:raise ValueError('CP/item/type存在多个或缺少FLOW行')
            row=rows[0];settings={};limits=[];waits=[]
            for p in change['parameterCandidates']:
                if p.get('operation')=='call-after':
                    if p['call']!='RELAY_ON' or p['index']!=0:raise ValueError('预处理位置不明确')
                    call=list(calls(p['after']))
                    if len(call)!=1 or call[0][0]!='FORCE_V_PPMU':raise ValueError('不支持的预处理步骤')
                    args=[p['after'][slice(*span)].strip() for span in call[0][1]]
                    if len(args)!=6 or args[0]!=str(cell(row,'meas pin')) or args[2] or args[4]:raise ValueError('预处理与FLOW管脚不一致')
                    settings.setdefault('ENTER',{}).update(PRE_V=args[1].upper(),PRE_RANGE=args[3].lstrip('@').upper(),PRE_WAIT=_duration(args[5]))
                elif p.get('operation')=='wait-after':
                    if kind=='trim' and p['call'].startswith('set_'+item.lower()+'_trim_data') and p['index'] in (0,1):waits.append((p['index'],_duration(p['after'])))
                    elif kind=='verify' and p['call']=='JUDGE_PAT' and p['index']==1:
                        runs=[s for n,s in calls(change['before']) if n=='JUDGE_PAT']
                        reference=change['before'][slice(*runs[1][0])].strip()
                        if reference!='enter_'+item.lower()+'_verify':raise ValueError('等待没有对应ENTER Pattern')
                        settings.setdefault('ENTER',{})['WAIT']=_duration(p['after'])
                    else:raise ValueError('等待位置无法唯一映射Recipe')
                elif kind=='verify' and p['call']=='JUDGE_V_PPMU' and p['index']==0 and p['argument'] in (1,2):
                    if str(cell(row,'UNIT')).upper()!='V':raise ValueError('非电压单位不能直接回写')
                    if not re.fullmatch(r'[+-]?[\d.]+V',p['after']):raise ValueError('限值单位不明确')
                    label='low_range(%)' if p['argument']==1 else 'high_range(%)'
                    old=cell(row,label)
                    if '%' in str(old):raise ValueError('百分比限值需要单独确认转换')
                    if abs(float(old)-float(p['before'][:-1]))>1e-9:raise ValueError('母本旧限值已变化')
                    limits.append((label,p['after'][:-1]))
                else:raise ValueError('包含不能回写的其他操作')
            if waits:
                if {i for i,_ in waits}!={0,1} or len({v for _,v in waits})!=1:raise ValueError('搜索及最终DAC等待不同，不能合并成TRIM SWAIT')
                settings.setdefault('TRIM',{})['SWAIT']=waits[0][1]
            combined={k:dict(v) for k,v in recipe_settings.get(row,{}).items()}
            for module,params in settings.items():
                for key,value in params.items():
                    if key in combined.get(module,{}) and combined[module][key]!=value:raise ValueError('同一Recipe参数存在不同修改')
                    combined.setdefault(module,{})[key]=value
            recipe_value=_recipe(cell(row,'Recipe'),combined,str(cell(row,'item')),kind,str(cell(row,'mode')) if 'mode' in columns else 'fbist') if combined else None
            for label,value in limits:put(row,label,value)
            if recipe_value is not None:
                recipe_settings[row]=combined
                # Trim and full scan deliberately share the same Recipe cell.
                col=columns['Recipe'];address=info['columns'][col].get('letter',get_column_letter(col+1))+str(row)
                proposals[('FLOW',address)]={'sheet':'FLOW','cell':address,'old':cell(row,'Recipe'),'value':recipe_value}
            consumed.append(change['id'])
        except (ValueError,IndexError,TypeError) as error:unresolved.append({'item':name,'reason':str(error)})
    return {'baseSha256':editor.sha256,'changes':list(proposals.values()),'consumed':consumed,'unresolved':unresolved,
            'note':'仅回写明确的Vrefbuf配置/Recipe；其他增量操作保留为剩余配置'}


def build_writeback(editor,profile,proposal,destination):
    """Write a proposed COPY in memory, compile once, prove consumed differences.

    Filesystem persistence remains with the authenticated Workspace service.
    """
    from copy import deepcopy
    import json
    from program_gen.workbook import WorkbookReader
    from program_gen.compiler import ProductCompiler
    from gui.generation import preview_plan
    from program_gen.core.chroma_source import functions,normalized,flow_owned_body
    from program_gen.core.debug_roundtrip import profile_from_json
    if proposal['baseSha256']!=editor.sha256:raise ValueError('回写计划的母本已变化')
    if not proposal['changes'] or not proposal['consumed']:raise ValueError('没有可回写的明确操作')
    raw=editor.apply(editor.sha256,proposal['changes'])
    workbook=WorkbookReader(byte_loader=lambda _:raw).read(destination)
    compilation=ProductCompiler().compile(workbook);compilation.require_success()
    normal=preview_plan(workbook,compilation,profile['targetId'])
    text=next(a.content for a in normal.artifacts if a.relative_path.endswith('.pln')).decode('gb18030').replace('\r','')
    parsed=functions(text);consumed=set(proposal['consumed']);checked=[]
    for change in profile['changes']:
        if change['id'] not in consumed:continue
        name=change['name']
        if name not in parsed or normalized(flow_owned_body(parsed[name].source))!=normalized(flow_owned_body(change['after'])):
            raise ValueError('回写后仅靠母本未能还原该测试项，未保存：'+name)
        checked.append(name)
    residual=deepcopy(profile);residual['changes']=[c for c in residual['changes'] if c['id'] not in consumed]
    residual['writebackGuards']=[{'sheet':c['sheet'],'cell':c['cell'],'value':c['value']} for c in proposal['changes']]
    if residual['changes']:
        result=preview_plan(workbook,compilation,profile['targetId'],roundtrip_profile=residual)
        effective=profile_from_json(result.artifact('roundtrip-profile.json').content)
    else:result=normal;effective=None
    return {'raw':raw,'remainingProfile':effective,'plan':result,'consumedItems':checked,
            'workbook':workbook,'compilation':compilation}


def validate_writeback_guards(editor,profile):
    from openpyxl.utils.cell import coordinate_to_tuple
    for guard in profile.get('writebackGuards',[]):
        row,col=coordinate_to_tuple(guard['cell'])
        actual=editor.by_name[guard['sheet']]['rows'][row-1][col-1]['value']
        if str(actual if actual is not None else '').strip()!=guard['value'].strip():
            raise ValueError('请先载入回写后的母本副本，或重新审核单元格：'+guard['sheet']+'!'+guard['cell'])
