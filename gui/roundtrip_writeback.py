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


def _vrefbuf_writeback(editor,profile):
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


def _arguments(source, name):
    return [[(source[slice(*span)].strip(),span) for span in spans]
            for call,spans in calls(source) if call==name]


def _same_source(left,right):
    """Treat compiler number formatting (3V / 3.0V) as equal, never strings."""
    from decimal import Decimal
    from program_gen.core.chroma_source import normalized,flow_owned_body
    def tokens(source):
        return tuple(Decimal(t) if re.fullmatch(r'\d+(?:\.\d+)?',t) else t
                     for t in normalized(flow_owned_body(source)))
    return tokens(left)==tokens(right)


def prepare_writeback(editor,profile):
    """Project uniquely owned cells; retain nonrepresentable parts of a function.

    Every projection carries its expected native source. The writer must prove
    that source before rebasing any residual snapshot to the new workbook.
    """
    from program_gen.core.chroma_source import normalized,flow_owned_body
    result=_vrefbuf_writeback(editor,profile)
    projections=[]
    for change in profile['changes']:
        if change['id'] in result['consumed']:
            projections.append({'id':change['id'],'kind':change['kind'],'name':change['name'],'expected':change['after']})
    def put(sheet,row,label,value):
        info=editor.by_name[sheet];col=next(i for i,c in enumerate(info['columns']) if c['label']==label)
        entry={'sheet':sheet,'cell':info['columns'][col].get('letter',get_column_letter(col+1))+str(row),
               'old':info['rows'][row-1][col]['value'],'value':value}
        if any(c['sheet']==sheet and c['cell']==entry['cell'] and c!=entry for c in result['changes']):raise ValueError('回写单元格冲突')
        if entry not in result['changes']:result['changes'].append(entry)
    for c in profile['changes']:
        if c['id'] in result['consumed']:continue
        try:
            if c['kind']=='global' and c['name']=='VCC_MAX':
                label='vcc max'
                info=editor.by_name['VERSION'];cols={v['label']:i for i,v in enumerate(info['columns'])}
                rows=[i+1 for i,row in enumerate(info['rows'][1:],1) if str(row[cols['CP num']]['value']).casefold()==profile['target']['cp'].casefold()]
                if len(rows)!=1:raise ValueError('VERSION目标CP不唯一')
                old=re.fullmatch(r'\s*(?:VOLTAGE|double)\s+'+c['name']+r'\s*=\s*([\d.]+)(V?)\s*;\s*',c['before'] or '')
                new=re.fullmatch(r'\s*(?:VOLTAGE|double)\s+'+c['name']+r'\s*=\s*([\d.]+)(V?)\s*;\s*',c['after'] or '')
                if not old or not new or old[2]!=new[2]:raise ValueError('全局值不是直接数值')
                if float(info['rows'][rows[0]-1][cols[label]]['value'])!=float(old[1]):raise ValueError('VERSION旧值已改变')
                put('VERSION',rows[0],label,new[1])
                result['consumed'].append(c['id']);projections.append({'id':c['id'],'kind':'global','name':c['name'],'expected':c['after']})
            elif c['kind']=='function' and c['name'].endswith('_Verify') and not c['name'].lower().startswith('vrefbuf'):
                info=editor.by_name['FLOW'];cols={v['label']:i for i,v in enumerate(info['columns'])}
                item=c['name'][:-7]
                rows=[i+1 for i,row in enumerate(info['rows'][1:],1)
                      if str(row[cols['CP NO']]['value']).casefold()==profile['target']['cp'].casefold()
                      and str(row[cols['item']]['value']).casefold()==item.casefold()
                      and str(row[cols['type']]['value']).casefold()=='verify']
                if len(rows)!=1:raise ValueError('该函数不能唯一映射普通Verify行')
                row=rows[0];record=info['rows'][row-1]
                def value(label):return record[cols[label]]['value']
                before=c['before'] or '';after=c['after'] or '';edits=[];pending=[]
                a,b=_arguments(before,'JUDGE_V_PPMU'),_arguments(after,'JUDGE_V_PPMU')
                if len(a)==len(b)==1 and len(a[0])==len(b[0]) and a[0][0][0]==b[0][0][0]==str(value('meas pin')) and str(value('UNIT')).upper()=='V':
                    for arg,label in ((1,'low_range(%)'),(2,'high_range(%)')):
                        old,span=a[0][arg];new,_=b[0][arg]
                        if old==new:continue
                        if not all(re.fullmatch(r'[+-]?[\d.]+V',v) for v in (old,new)) or '%' in str(value(label)) or abs(float(value(label))-float(old[:-1]))>1e-9:raise ValueError('限值无法直接回写或母本旧值已变化')
                        edits.append((span,new));pending.append((label,new[:-1]))
                a,b=_arguments(before,'POWER_ON'),_arguments(after,'POWER_ON')
                if len(a)==len(b)==1 and len(a[0])==len(b[0])==1 and a[0][0][0]!=b[0][0][0]:
                    old,span=a[0][0];new,_=b[0][0]
                    if old not in ('VCC_MIN','VCC_TYP','VCC_MAX') or new not in ('VCC_MIN','VCC_TYP','VCC_MAX') or str(value('Vcc'))!=old:raise ValueError('供电配置不能唯一回写')
                    edits.append((span,new));pending.append(('Vcc',new))
                if not edits:raise ValueError('该测试项没有可直接回写的限值或供电修改')
                expected=before
                for (start,end),new in sorted(edits,reverse=True):expected=expected[:start]+new+expected[end:]
                for label,new in pending:put('FLOW',row,label,new)
                projections.append({'id':c['id'],'kind':'function','name':c['name'],'expected':expected})
                if normalized(flow_owned_body(expected))==normalized(flow_owned_body(after)):result['consumed'].append(c['id'])
            elif c['kind']=='global' and c['name']=='VPOSP_TAR':
                raise ValueError('VERSION.vposp同时控制Verify默认限值；仅改声明不能回写此单元格，保留全局差异以免改变Verify')
            else:continue
        except (ValueError,KeyError,IndexError,TypeError) as error:
            result['unresolved'].append({'item':c['name'],'reason':str(error)})
    projected={p['id'] for p in projections};result['projections']=projections
    # Every remaining operation is visible, including shared helpers/resources.
    known={u['item'] for u in result['unresolved']}
    for c in profile['changes']:
        if c['id'] not in result['consumed'] and c['name'] not in known:
            reason=('已回写可配置字段，专用继电器/逻辑继续保留为单项快照' if c['id'] in projected else
                    {'function':'复杂逻辑或共享函数，保留独立代码差异','global':'无对应母本字段，保留全局符号差异',
                     'flow-row':'启用/停用或新增调度，保留FLOW条目差异','flow-order':'保留明确的FLOW顺序差异',
                     'resource':'保留独立PAT/DEC资源差异'}[c['kind']])
            result['unresolved'].append({'item':c['name'],'reason':reason})
    result['note']='可配置字段回写母本；其余按单项代码、共享依赖、流程和资源分别保留，不接管完整PLN'
    from gui.roundtrip_projection import extend_projection
    return extend_projection(editor,profile,result)


def build_writeback(editor,profile,proposal,destination):
    """Write a proposed COPY in memory, compile once, prove consumed differences.

    Filesystem persistence remains with the authenticated Workspace service.
    """
    from copy import deepcopy
    import json
    from program_gen.workbook import WorkbookReader
    from program_gen.compiler import ProductCompiler
    from gui.generation import preview_plan
    from program_gen.core.chroma_source import functions,normalized,flow_owned_body,declaration_ranges
    from program_gen.core.debug_roundtrip import profile_from_json
    if proposal['baseSha256']!=editor.sha256:raise ValueError('回写计划的母本已变化')
    if not proposal['changes']:raise ValueError('没有可回写的明确操作')
    raw=editor.apply(editor.sha256,proposal['changes'])
    workbook=WorkbookReader(byte_loader=lambda _:raw).read(destination)
    compilation=ProductCompiler().compile(workbook);compilation.require_success()
    normal=preview_plan(workbook,compilation,profile['targetId'])
    text=next(a.content for a in normal.artifacts if a.relative_path.endswith('.pln')).decode('gb18030').replace('\r','')
    parsed=functions(text);consumed=set(proposal['consumed']);checked=[]
    projected={p['id']:p for p in proposal.get('projections',[])}
    globals_=declaration_ranges(text)
    for change in profile['changes']:
        if change['id'] not in consumed and change['id'] not in projected:continue
        name=change['name'];expected=projected.get(change['id'],{}).get('expected',change['after'])
        if change['kind']=='resource':
            import base64
            from program_gen.core.pattern_reverse import reverse_page_pattern
            original=base64.b64decode(profile['baseFiles'][name]);current=normal.artifact(name).content
            actual_words=reverse_page_pattern(original,current)
            keys=lambda words:{(w['page'],w['word'],w['before'],w['after']) for w in words}
            if keys(actual_words)!=keys(projected[change['id']]['words']):raise ValueError('ADDR_MAP独立生成未还原数据：'+name)
            checked.append(name);continue
        actual=parsed[name].source if change['kind']=='function' and name in parsed else globals_.get(name,(0,0,''))[2]
        if projected.get(change['id'],{}).get('sequence'):
            from program_gen.core.sequence_reverse import reverse_firmware_function
            expected_phases=projected[change['id']]['sequence']
            actual_phases=reverse_firmware_function(actual,{a.relative_path:a.content for a in normal.artifacts})
            if json.dumps(actual_phases,sort_keys=True)!=json.dumps(expected_phases,sort_keys=True):raise ValueError('step独立生成未还原序列：'+name)
        elif not _same_source(actual,expected):
            raise ValueError('回写后仅靠母本未能还原该测试项，未保存：'+name)
        checked.append(name)
    # ADDR_MAP defaults may feed existing runtime initialization. Rebase only
    # assignments owned by the changed registers/fields, never arbitrary bodies.
    from program_gen.core.logical_item import logical_dac_final_symbol
    from program_gen.core.chroma_source import structural_mask
    from openpyxl.utils.cell import coordinate_to_tuple
    changed_rows={coordinate_to_tuple(c['cell'])[0] for c in proposal['changes'] if c['sheet']=='ADDR_MAP'}
    default_symbols=set()
    for reg in compilation.plan.catalogs.addr_map.registers:
        if reg.row_index+2 in changed_rows:
            default_symbols.add('REG_'+reg.register.upper())
            default_symbols.update(logical_dac_final_symbol(f.name) for f in reg.fields)
    def initialization_only(old,new):
        if not default_symbols:return False
        pattern=r'\b('+'|'.join(re.escape(n) for n in sorted(default_symbols))+r')\s*(\[SOCKET\])?\s*=(?!=)[^;]+;'
        canon=lambda value:normalized(re.sub(pattern,lambda m:m[1]+(m[2] or '')+'=DEFAULT;',structural_mask(value,strings=False)))
        return canon(old)==canon(new)
    residual=deepcopy(profile);residual['changes']=[c for c in residual['changes'] if c['id'] not in consumed]
    dependent=[]
    for change in residual['changes']:
        name=change['name']
        if change['kind']=='function' and change['id'] not in projected and name in parsed and change.get('before'):
            generated=parsed[name].source
            if not _same_source(change['before'],generated) and initialization_only(change['before'],generated):
                from program_gen.core.default_initialization import merge_default_initializations
                change['after']=merge_default_initializations(change['before'],generated,change['after'],default_symbols)
                change['before']=generated;dependent.append(name)
        elif change['kind']=='resource' and change['id'] not in projected and name not in {a.relative_path for a in normal.artifacts}:
            # Newly native sequences no longer request old transport resources;
            # keep their explicitly imported bytes for remaining custom items.
            change['before']=None

    for change in residual['changes']:
        if change['id'] in projected:
            if change['kind']=='resource':
                from program_gen.core.debug_roundtrip import _digest
                change['before']=_digest(normal.artifact(change['name']).content)
            else:change['before']=parsed[change['name']].source
    guards={(g['sheet'],g['cell']):g for g in profile.get('writebackGuards',[])}
    guards.update({(c['sheet'],c['cell']):{'sheet':c['sheet'],'cell':c['cell'],'value':c['value']} for c in proposal['changes']})
    residual['writebackGuards']=list(guards.values())
    if residual['changes']:
        result=preview_plan(workbook,compilation,profile['targetId'],roundtrip_profile=residual)
        effective=profile_from_json(result.artifact('roundtrip-profile.json').content)
    else:result=normal;effective=None
    return {'raw':raw,'remainingProfile':effective,'plan':result,
            'consumedItems':[c['name'] for c in profile['changes'] if c['id'] in consumed],
            'projectedItems':checked,'dependentInitializations':dependent,
            'workbook':workbook,'compilation':compilation}


def validate_writeback_guards(editor,profile):
    from openpyxl.utils.cell import coordinate_to_tuple
    for guard in profile.get('writebackGuards',[]):
        row,col=coordinate_to_tuple(guard['cell'])
        actual=editor.by_name[guard['sheet']]['rows'][row-1][col-1]['value']
        if str(actual if actual is not None else '').strip()!=guard['value'].strip():
            raise ValueError('请先载入回写后的母本副本，或重新审核单元格：'+guard['sheet']+'!'+guard['cell'])
