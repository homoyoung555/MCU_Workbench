"""Auditable, bounded reverse projection of schema-owned fields to workbook cells.

Plans only. Actual writes reuse WorkbookEditor.apply and preserve original OOXML.
No C execution, guessed row offsets, or overwriting the source workbook.
"""
import re
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import calls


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
    if profile.get('scope')!='incremental':raise ValueError('只支持正式增量输入的回写')
    result={'baseSha256':editor.sha256,'changes':[],'consumed':[],'unresolved':[]}
    projections=[]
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
            elif c['kind']=='function' and re.fullmatch(r'.+_(Verify|Trim|Dac_Loop)',c['name']):
                info=editor.by_name['FLOW'];cols={v['label']:i for i,v in enumerate(info['columns'])}
                matched=re.fullmatch(r'(.+)_(Verify|Trim|Dac_Loop)',c['name'])
                item=matched[1];flow_type='verify' if matched[2]=='Verify' else 'trim'
                rows=[i+1 for i,row in enumerate(info['rows'][1:],1)
                      if str(row[cols['CP NO']]['value']).casefold()==profile['target']['cp'].casefold()
                      and str(row[cols['item']]['value']).casefold()==item.casefold()
                      and str(row[cols['type']]['value']).casefold()==flow_type]
                if len(rows)!=1:raise ValueError('该函数不能唯一映射FLOW '+flow_type+' 行')
                row=rows[0];record=info['rows'][row-1]
                def value(label):return record[cols[label]]['value']
                if not c.get('before') or not c.get('after'):raise ValueError('缺少完整前后源码，不能证明字段归属')
                before=c['before'];after=c['after'];edits=[];pending=[]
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
                if flow_type=='trim':
                    companion=item+('_Trim' if matched[2]=='Dac_Loop' else '_Dac_Loop')
                    other=next((v for v in profile['changes'] if v['kind']=='function' and v['name'].casefold()==companion.casefold()),None)
                    if not other or not other.get('before') or not other.get('after'):
                        raise ValueError('Trim与DAC扫描共用母本字段，缺少另一函数相同改动的证据，保留单项差异')
                    for label,new in pending:
                        call='POWER_ON' if label=='Vcc' else 'JUDGE_V_PPMU'
                        index=0 if label=='Vcc' else 1 if label=='low_range(%)' else 2
                        x,y=_arguments(other['before'],call),_arguments(other['after'],call)
                        if len(x)!=1 or len(y)!=1 or len(x[0])<=index or len(y[0])<=index:raise ValueError('共享Trim字段在另一函数中不唯一')
                        if label=='Vcc':same=x[0][index][0]==str(value(label)) and y[0][index][0]==new
                        else:
                            a0,b0=x[0][index][0],y[0][index][0]
                            same=all(re.fullmatch(r'[+-]?[\d.]+V',v) for v in (a0,b0)) and float(a0[:-1])==float(value(label)) and float(b0[:-1])==float(new)
                        if not same:raise ValueError('Trim与DAC扫描对共享字段的改动不一致，保留单项差异')
                expected=before
                for (start,end),new in sorted(edits,reverse=True):expected=expected[:start]+new+expected[end:]
                for label,new in pending:put('FLOW',row,label,new)
                projections.append({'id':c['id'],'kind':'function','name':c['name'],'expected':expected})
                if normalized(flow_owned_body(expected))==normalized(flow_owned_body(after)):result['consumed'].append(c['id'])
            else:continue
        except (ValueError,KeyError,IndexError,TypeError) as error:
            result['unresolved'].append({'item':c['name'],'reason':str(error)})
    projected={p['id'] for p in projections};result['projections']=projections
    # Every remaining operation is visible, including shared helpers/resources.
    known={u['item'] for u in result['unresolved']}
    for c in profile['changes']:
        if c['id'] not in result['consumed'] and c['name'] not in known:
            reason=('已回写可配置字段，未建模操作继续保留为单项差异' if c['id'] in projected else
                    {'function':'复杂逻辑或共享函数，保留独立代码差异','global':'无对应母本字段，保留全局符号差异',
                     'flow-row':'启用/停用或新增调度，保留FLOW条目差异','flow-order':'保留明确的FLOW顺序差异',
                     'resource':'保留独立PAT/DEC资源差异'}[c['kind']])
            result['unresolved'].append({'item':c['name'],'reason':reason})
    result['note']='可配置字段回写母本；其余按单项代码、共享依赖、流程和资源分别保留，不接管完整PLN'
    from gui.roundtrip_waits import extend_waits
    result=extend_waits(editor,profile,result)
    from gui.roundtrip_projection import extend_projection
    result=extend_projection(editor,profile,result)
    from gui.roundtrip_fields import extend_fields
    result=extend_fields(editor,profile,result)
    from gui.roundtrip_pattern_links import extend_pattern_links
    result=extend_pattern_links(editor,profile,result)
    from gui.roundtrip_excel_completion import extend_excel
    result=extend_excel(editor,profile,result)
    from gui.roundtrip_dc_waits import extend_dc_waits
    result=extend_dc_waits(editor,profile,result)
    from gui.roundtrip_partial_sequence import extend_partial_sequences
    result=extend_partial_sequences(editor,profile,result)
    from gui.roundtrip_fixed_map import extend_fixed_maps
    result=extend_fixed_maps(editor,profile,result)
    from gui.roundtrip_current_cases import extend_current_cases
    return extend_current_cases(editor,profile,result)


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
    editor.ensure_source_current()
    if not proposal['changes'] and not proposal.get('patternLinks'):raise ValueError('没有可回写的明确操作')
    from gui.roundtrip_schema import add_columns
    from gui.workbook_editor import WorkbookEditor
    expanded=WorkbookEditor(add_columns(editor.raw,proposal.get('schemaColumns',[])),editor.name) if proposal.get('schemaColumns') else editor
    raw=expanded.apply(expanded.sha256,proposal['changes'],append_rows=proposal.get('appendRows'),pattern_links=proposal.get('patternLinks'))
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
        if projected.get(change['id'],{}).get('currentCases'):
            from program_gen.core.current_case_reverse import decode_current_cases
            wanted=projected[change['id']]['currentCases']
            got=decode_current_cases(projected[change['id']].get('caseOwner',name),text,{a.relative_path:a.content for a in normal.artifacts})
            if json.dumps(got,sort_keys=True)!=json.dumps(wanted,sort_keys=True):raise ValueError('循环独立生成未还原参数/波形/Site分组：'+name)
        elif projected.get(change['id'],{}).get('clockSequence'):
            from program_gen.core.clock_sequence_reverse import model
            wanted=projected[change['id']]['clockSequence']
            got=model(actual,{a.relative_path:a.content for a in normal.artifacts})
            if json.dumps(got,sort_keys=True)!=json.dumps(wanted,sort_keys=True):raise ValueError('时钟step独立生成未还原：'+name)
        elif projected.get(change['id'],{}).get('sequence'):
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
    downloads={'pat/'+p['downloadPattern']+'.pat' for p in projected.values() if p.get('downloadPattern')}
    downloads.update('pat/'+name+'.pat' for p in projected.values() for name in p.get('downloadPatterns',[]))
    mapped_resources={'pat/'+name+'.pat' for p in projected.values() for name in p.get('patternMappings',{}).values()}
    sequence_resources={name for p in projected.values() for name in p.get('sequenceResources',[])}
    new_flows={p['name'] for p in projected.values() if p.get('newFlow')}
    dependent=[]
    for change in residual['changes']:
        name=change['name']
        if change['kind']=='flow-row' and name in new_flows:
            from program_gen.core.debug_incremental import flow_rows
            change['before']=flow_rows(text)[0].get(name)
        elif change['kind']=='function' and change['id'] not in projected and name in parsed and change.get('before'):
            generated=parsed[name].source
            if not _same_source(change['before'],generated) and initialization_only(change['before'],generated):
                from program_gen.core.default_initialization import merge_default_initializations
                change['after']=merge_default_initializations(change['before'],generated,change['after'],default_symbols)
                change['before']=generated;dependent.append(name)
        elif change['kind']=='resource' and change.get('before') is None and name in downloads|mapped_resources:
            # A newly configured download emits a known empty transport stub.
            # Bind the imported vectors against that stub; never rebase real data.
            from program_gen.core.debug_roundtrip import _digest
            current=normal.artifact(name).content
            if b'STUB' not in current and _digest(current)!=change.get('after'):
                if name not in sequence_resources:raise ValueError('新映射资源不是占位且与回导资源不同，须重新审核：'+name)
                # Verify waveform semantics against the exact call endpoints,
                # independently from the source-code projection above.
                from program_gen.core.sequence_reverse import _pattern
                import base64
                original=base64.b64decode(change['resourceBytes']);identity=name[4:-4]
                endpoints=[]
                for p in projected.values():
                    if name not in p.get('sequenceResources',[]):continue
                    endpoints.extend([tuple(v for v,_ in a) for a in _arguments(p['expected'],'JUDGE_PAT') if a and a[0][0].split(':')[0]==identity])
                if not endpoints or any(_pattern(*e,{name:original})!=_pattern(*e,{name:current}) for e in endpoints):raise ValueError('线性Pattern独立波形检查不一致：'+name)
            change['before']=_digest(current)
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
    if any(p.get('currentCases') for p in projected.values()):
        if dependent:raise ValueError('共享默认值与循环主体需分次回写，避免覆盖依赖初始化')
        from gui.roundtrip_current_cases import rebase_current_cases
        residual=rebase_current_cases(profile,normal,list(projected.values()))
    guards.update({(c['sheet'],c['cell']):{'sheet':c['sheet'],'cell':c['cell'],'value':c['value']} for c in proposal['changes']})
    residual['writebackGuards']=list(guards.values())
    if proposal.get('patternLinks'):residual['writebackPatternLinks']=proposal['patternLinks']
    if residual['changes']:
        result=preview_plan(workbook,compilation,profile['targetId'],roundtrip_profile=residual)
        effective=profile_from_json(result.artifact('roundtrip-profile.json').content)
        # Removing a name mapping may make a formerly custom body representable
        # as parameter-only edits. Render the serialized form once with the SAME
        # upper compilation, so the saved output equals a later profile reload.
        result=preview_plan(workbook,compilation,profile['targetId'],roundtrip_profile=effective)
        effective=profile_from_json(result.artifact('roundtrip-profile.json').content)
    else:result=normal;effective=None
    from gui.roundtrip_delivery import verify_preserved_changes,verify_reload
    # Rebased default initializers retain source values, so their complete
    # functions must pass the same preservation check as every other item.
    delivery=verify_preserved_changes(profile,result,set(projected))
    reloaded=preview_plan(workbook,compilation,profile['targetId'],roundtrip_profile=effective) if effective else normal
    delivery.update(verify_reload(result,reloaded))
    if proposal.get('fixedMapUpdates'):
        from gui.roundtrip_fixed_map import verify_fixed_map_equivalence
        delivery.update(verify_fixed_map_equivalence(profile,result,proposal['fixedMapUpdates']))
    return {'deliveryChecks':delivery,'raw':raw,'remainingProfile':effective,'plan':result,'patternLinks':proposal.get('patternLinks',[]),
            'consumedItems':[c['name'] for c in profile['changes'] if c['id'] in consumed],
            'projectedItems':checked,'dependentInitializations':dependent,
            'workbook':workbook,'compilation':compilation}


def validate_writeback_guards(editor,profile):
    from openpyxl.utils.cell import coordinate_to_tuple
    from program_gen.core.pattern_link_names import PatternLinkNameResolver
    resolver=PatternLinkNameResolver(getattr(editor,'pattern_links',()))
    for link in profile.get('writebackPatternLinks',[]):
        if resolver.resolve(link['cp'],link['platform'],link['original'])!=link['pattern']:
            raise ValueError('请载入回写后的母本副本，缺少Pattern映射：'+link['cp']+'/'+link['original'])
    for guard in profile.get('writebackGuards',[]):
        row,col=coordinate_to_tuple(guard['cell'])
        actual=editor.by_name[guard['sheet']]['rows'][row-1][col-1]['value']
        if str(actual if actual is not None else '').strip()!=guard['value'].strip():
            raise ValueError('请先载入回写后的母本副本，或重新审核单元格：'+guard['sheet']+'!'+guard['cell'])
