"""Render fixed write-region data using existing S100 GB/Pattern APIs."""
import re
from dataclasses import replace
from program_gen.render_plan import RenderPlan

def apply_getkey(plan,fields,pattern,ranges,*,pin,enter,apply_trim,erase):
    if plan.target.platform!='s100':raise ValueError('Getkey bridge requires S100')
    if not fields or not re.fullmatch(r'[A-Za-z_]\w*',pin):raise ValueError('Invalid Getkey fields/pin')
    lines=['@@MACRO GETKEY_INITIALIZE()','\tCALL_MACRO POWER_ON(_C_VCC_MAX);']
    for name,value,width in fields:
        if width!=32 or not 0<=value<=0xFFFFFFFF or name not in ranges:raise ValueError('Unbound Getkey field '+name)
        start,end=ranges[name]
        lines.extend((f'\tCALL_MACRO write_pat_temp_fixed(0x{value:08X});',f'\tLOGIC_WRITE_PATTERN_MEMORY({pattern}:{start},{pattern}:{end},{pin},GB1,BIT_COUNT=32,SERIAL,MSB_LSB);'))
    for p in (enter,apply_trim,erase,pattern):lines.append(f'\tRUN_PATTERN({p}:START,{p}:END,1,TS_5MHZ);')
    lines.extend(('\tCALL_MACRO POWER_OFF();','@@END_MACRO',''))
    macro='\r\n'.join(lines)+'\r\n';artifacts=[];changed=False
    for a in plan.artifacts:
        if a.relative_path.endswith('.prg'):
            text=a.content.decode('gb18030');match=re.search(r'@@PLAN\s+Download_Code\b[\s\S]*?@@END_PLAN',text,re.I)
            if not match or 'GETKEY_INITIALIZE' in text:raise ValueError('Download_Code scope is missing or ambiguous')
            body=match[0];body,count=re.subn(r'(CALL_MACRO\s+POWER_ON\()',r'CALL_MACRO GETKEY_INITIALIZE();\r\n\t\1',body,count=1)
            if count!=1:raise ValueError('Download plan has no power boundary')
            text=text[:match.start()]+body+text[match.end():]
            position=text.index('@@PLAN ');text=text[:position]+macro+text[position:]
            a=replace(a,content=text.encode('gb18030'),owners=a.owners+('s100:getkey-bridge/1',));changed=True
        elif a.relative_path.endswith('.prj'):
            text=a.content.decode('gb18030')
            for name in (pattern,erase):
                if not re.search(r'\b'+re.escape(name)+r'\.sd\b',text):
                    text,count=re.subn(r'(\bPATTERN_NAME\s*=\s*)',lambda m:m[1]+name+'.sd,\r\n                    ',text,count=1)
                    if count!=1:raise ValueError('S100 project pattern table missing')
            a=replace(a,content=text.encode('gb18030'),owners=a.owners+('s100:getkey-bridge/1',))
        artifacts.append(a)
    if not changed:raise ValueError('S100 program missing')
    return RenderPlan.from_artifacts(plan.target,artifacts)
