"""Persist proved CP-specific Pattern mappings in the workbook's existing catalog."""
import base64,re
from program_gen.core.pattern_reverse_links import reverse_pattern_names,reverse_frequency_pattern_names,pattern_users_agree
from program_gen.core.pattern_link_names import PatternLinkNameResolver


def extend_pattern_links(editor,profile,result):
    if not profile.get('baseFiles'):return result
    from program_gen.core.debug_incremental import replay
    from program_gen.core.debug_roundtrip import _package
    base={n:base64.b64decode(v) for n,v in profile['baseFiles'].items()}
    edited=replay(_package(base),profile['changes'])
    from program_gen.core.chroma_source import functions
    package=_package(base)
    before_sources={n:f.source for n,f in functions(package.text).items()}
    after_sources=dict(before_sources)
    after_sources.update({c['name']:c.get('after') or '' for c in profile['changes'] if c['kind']=='function'})
    # A destination is evidence only when its actual PAT declares the same identity.
    available=set()
    for name,content in edited.items():
        if name.startswith('pat/') and name.endswith('.pat'):
            identity=name[4:-4]
            if re.search(rb'\bSPM_PATTERN\s*\(\s*'+re.escape(identity.encode())+rb'\s*\)',content):available.add(identity)
    info=editor.by_name['FLOW'];labels=[c['label'] for c in info['columns']]
    records=[dict(zip(labels,[v['value'] for v in row])) for row in info['rows'][1:]]
    cp=profile['target']['cp'];links=list(getattr(editor,'pattern_links',()))
    for c in profile['changes']:
        if c['kind']!='function' or c['id'] in result['consumed'] or not c.get('before') or not c.get('after'):continue
        # Only actual FLOW owners, never guessed shared helper names.
        owners=[r for r in records if str(r.get('CP NO')).casefold()==cp.casefold() and str(r.get('item')).casefold()==c['name'].casefold()]
        if not owners:continue
        previous=next((p for p in result['projections'] if p['id']==c['id']),None)
        q=reverse_pattern_names(previous['expected'] if previous else c['before'],c['after'],available)
        if q is None and len(owners)==1 and str(owners[0].get('FV/FI')).upper()=='FREQ':
            q=reverse_frequency_pattern_names(previous['expected'] if previous else c['before'],c['after'],available)
        if q is None:continue
        if not pattern_users_agree(before_sources,after_sources,c['name'],q['mapping'],available):
            result['unresolved'].append({'item':c['name'],'reason':'Pattern被其他测试项共用且改名不一致，保留单项差异'})
            continue
        pending=list(links)
        for old,new in q['mapping'].items():
            existing=PatternLinkNameResolver(pending).resolve(cp,'chroma',old)
            if existing not in (old,new):raise ValueError('回导Pattern映射与母本冲突：'+cp+'/'+old)
            if existing==new:continue
            pending.append({'cp':cp,'item':str(owners[0]['item']),'phase':'reverse','role':'config','platform':'chroma','original':old,'pattern':new})
        PatternLinkNameResolver(pending)
        links=pending
        projection=previous or {'id':c['id'],'kind':'function','name':c['name']}
        projection.update(expected=q['expected'],patternMappings=q['mapping'])
        if previous is None:result['projections'].append(projection)
        if q['complete']:result['consumed'].append(c['id'])
    if links!=list(getattr(editor,'pattern_links',())):result['patternLinks']=links
    done={c['name'] for c in profile['changes'] if c['id'] in result['consumed']}
    result['unresolved']=[u for u in result['unresolved'] if u['item'] not in done]
    return result
