"""Explicit relay-definition projection from a reviewed DEC; never infer missing actions."""
import re
from openpyxl.utils.cell import get_column_letter
from program_gen.core.chroma_source import structural_mask
from program_gen.core.user_relay import relay_name


def relay_channels(source,name,site_count):
    name=relay_name(name)
    if name is None or type(site_count) is not int or site_count<1:raise ValueError('继电器名称或Site数无效')
    rows=re.findall(r'\b'+re.escape(name)+r'\s*=\s*([\d\s:]+)\s*=\s*=\s*UR\s*;',structural_mask(source))
    if len(rows)!=1:raise ValueError('DEC继电器定义不唯一或类型不是UR：'+name)
    channels=tuple(v.strip() for v in rows[0].split(':'))
    if len(channels)!=site_count or any(not v.isdigit() for v in channels):raise ValueError('DEC继电器通道与Site数量不符')
    return channels


def plan_relay_pin_rows(editor,cp,name,source,site_count):
    channels=relay_channels(source,name,site_count)
    info=editor.by_name['PIN DEC'];labels=[c['label'] for c in info['columns']]
    records=[dict(zip(labels,[c['value'] for c in row])) for row in info['rows'][1:]]
    existing=[r for r in records if str(r.get('CP NO')).casefold()==cp.casefold() and str(r.get('E/C(Pad Name)')).casefold()==name.casefold()]
    if existing:
        actual={int(r['Site']):str(r['Trace']).strip() for r in existing}
        if len(existing)!=site_count or actual!={i:v for i,v in enumerate(channels,1)} or any(r.get('X [um]') is not None or r.get('Y [um]') is not None for r in existing):raise ValueError('PIN DEC现有继电器与回导定义冲突')
        return {'appendRows':[],'changes':[]}
    templates=info.get('resourceRows',[])
    if not templates:raise ValueError('PIN DEC不支持追加行')
    pad=max((int(r['Pad No.:']) for r in records if str(r.get('CP NO')).casefold()==cp.casefold() and str(r.get('Pad No.:')).isdigit()),default=0)+1
    changes=[]
    for site,channel in enumerate(channels,1):
        rn=info['maxRow']+site
        for label,value in {'CP NO':cp,'Pad No.:':str(pad),'Trace':channel,'E/C(Pad Name)':name,'Site':str(site)}.items():
            changes.append({'sheet':'PIN DEC','cell':get_column_letter(labels.index(label)+1)+str(rn),'old':None,'value':value})
    return {'appendRows':[{'sheet':'PIN DEC','sourceRow':templates[0],'copy':False} for _ in channels],'changes':changes}
