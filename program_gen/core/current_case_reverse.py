"""Bounded parser for constant-table current cases; never executes C source."""
import re
from program_gen.core.chroma_source import structural_mask,functions
from program_gen.core.sequence_reverse import _pattern
from program_gen.core.current_cases import amps


def _clean(source):
    s=structural_mask(source,strings=False)
    s=re.sub(r'\bTEST_NUM\s*(?:=\s*\d+|\+\+)\s*;|\bTEST_NO\s*\([^;]*\)\s*;|\bDATALOG_MSG\s*=\s*(?:"[^"\\]*"|[\w\[\]]+)\s*;','',s)
    return re.sub(r'"(?:\\.|[^"\\])*"|\s+',lambda m:m[0] if m[0].startswith('"') else '',s)


def _block(s,start):
    if s[start]!='{':raise ValueError('CASE.REVERSE.BLOCK')
    depth=0
    for i in range(start,len(s)):
        depth+=(s[i]=='{')-(s[i]=='}')
        if depth==0:return s[start+1:i],i+1
    raise ValueError('CASE.REVERSE.UNBALANCED')


def _switch(s):
    if not s.startswith('switch(item){'):raise ValueError('CASE.REVERSE.SWITCH')
    return _block(s,len('switch(item)'))


def _cases(block,operation,n):
    result={};pos=0
    for m in re.finditer(r'((?:case\d+:)+)'+operation+r'break;',block):
        if m.start()!=pos:raise ValueError('CASE.REVERSE.UNKNOWN_SWITCH_ACTION')
        for i in re.findall(r'case(\d+):',m[1]):
            i=int(i)
            if i in result:raise ValueError('CASE.REVERSE.DUPLICATE_CASE')
            result[i]=m.groups()[1:]
        pos=m.end()
    if pos!=len(block) or set(result)!=set(range(n)):raise ValueError('CASE.REVERSE.INCOMPLETE_CASES')
    return result


def _decode_body(s,commands,names,arrays,files,cache):
    def wave(a,b):
        if (a,b) not in cache:cache[a,b]=_pattern(a,b,files)
        return cache[a,b]
    n=len(names);m=re.match(r'POWER_ON\((VCC_MIN|VCC_TYP|VCC_MAX)\);JUDGE_PAT\((\w+),__\2\);',s)
    if not m:raise ValueError('CASE.REVERSE.POWER_TRIGGER')
    power,trigger=m.groups();s=s[m.end():]
    prefix=[];pattern=None;label_prefix=None;send_pin=None;legacy=None
    def byte(a,b):
        nonlocal pattern,label_prefix,send_pin,legacy
        kind,pins,value=wave(a,b)
        if kind not in ('native_step','legacy_step'):raise ValueError('CASE.REVERSE.BYTE_PROTOCOL')
        nm,lab=a.split(':');lp=lab[0]
        current=(nm,lp,pins[0],kind=='legacy_step')
        if pattern is not None and current!=(pattern,label_prefix,send_pin,legacy):raise ValueError('CASE.REVERSE.SEND_PROTOCOL_CONFLICT')
        pattern,label_prefix,send_pin,legacy=current
        return int(value)
    while s.startswith('JUDGE_PAT('):
        m=re.match(r'JUDGE_PAT\((\w+:[sS][0-9A-F]{2}_ST),(\w+:[sS][0-9A-F]{2}_SP)\);',s)
        if not m:break
        prefix.append(byte(*m.groups()));s=s[m.end():]
    m=re.match(r'for\(intindex=0;index<(\d+);index\+\+\)\{',s)
    if not m:raise ValueError('CASE.REVERSE.COMMAND_LOOP')
    if any(len(row)!=int(m[1]) for row in commands):raise ValueError('CASE.REVERSE.COMMAND_COUNT')
    body,end=_block(s,m.end()-1);s=s[end:]
    m=re.fullmatch(r'sprintf\(snd_st,"(\w+):([sS])%02X_ST",send_num\[item\]\[index\]\);sprintf\(snd_sp,"\1:\2%02X_SP",send_num\[item\]\[index\]\);JUDGE_PAT\(SX:snd_st,SX:snd_sp\);',body)
    if not m:raise ValueError('CASE.REVERSE.SPRINTF_CONTRACT')
    nm,lp=m.groups()
    for row in commands:
        for value in row:
            if byte(f'{nm}:{lp}{value:02X}_ST',f'{nm}:{lp}{value:02X}_SP')!=value:raise ValueError('CASE.REVERSE.LABEL_DATA_MISMATCH')
    force_block,end=_switch(s);s=s[end:]
    forces=_cases(force_block,r'FORCE_V_MLDPS\((\w+),(VCC_MIN|VCC_TYP|VCC_MAX),@([\d.]+V),@([\d.]+(?:mA|uA|A)),([\d.]+(?:mA|uA|A)),NORM,ON,2mS\);',n)
    m=re.match(r'WAIT\((\d+mS|case_wait\[item\])\);MEAS_I_MLDPS\((\w+),(\d+[mu]S),(\d+),AVE,(\d+[mu]S)\);SOCKET_INC\(FRZ_OFF\)\{Imeas\[SOCKET\]=RESULT_MLDPS_EX\(SOCKET,\2\);\}',s)
    if not m:raise ValueError('CASE.REVERSE.MEASUREMENT')
    wait,rail,settle,samples,interval=m.groups();s=s[m.end():]
    if s.startswith('switch(item)'):
        block,end=_switch(s);s=s[end:]
        limits=_cases(block,r'JUDGE_VARIABLE_MS\(Imeas,([\d.]+(?:mA|uA|A)),([\d.]+(?:mA|uA|A)),item_name\[item\]\);',n)
    else:
        expected='JUDGE_VARIABLE_MS(Imeas,low_limit[item],high_limit[item],item_name[item]);'
        if not s.startswith(expected):raise ValueError('CASE.REVERSE.JUDGE')
        s=s[len(expected):];limits={i:(arrays['low_limit'][i],arrays['high_limit'][i]) for i in range(n)}
    if s!='POWER_OFF();':raise ValueError('CASE.REVERSE.EXTRA_ACTION: '+s[:80])
    kind,pins,levels=wave(trigger,'__'+trigger)
    if kind!='step':raise ValueError('CASE.REVERSE.TRIGGER_PROTOCOL')
    cases=[]
    for i,name in enumerate(names):
        pin,voltage,vr,ir,cl=forces[i]
        if pin!=rail or voltage!=power:raise ValueError('CASE.REVERSE.FORCE_CONFLICT')
        duration=arrays['case_wait'][i] if wait=='case_wait[item]' else wait
        cases.append({'sub':name,'codes':prefix+commands[i],'low_A':amps(limits[i][0]),'high_A':amps(limits[i][1]),'wait_ms':int(duration[:-2]),'I range':ir,'I clamp':cl,'V range':vr})
    return {'rail':rail,'power':power,'trigger':{'pin':pins[0],'step':levels},'send_pin':send_pin,'legacy':legacy,
            'trigger_pattern':trigger,'send_pattern':pattern,'send_label':label_prefix,'meas settle':settle,'meas count':int(samples),'meas interval':interval,'cases':cases}


def _table(s):
    arrays={}
    for name in ('send_num','item_name','low_limit','high_limit','case_wait'):
        m=re.search(r'(?:int|char|CURRENT|TIME)'+name+r'(?:\[\d+\])+\s*=\{(.*?)\};',s)
        if not m:continue
        if name=='send_num':arrays[name]=[[int(v) for v in row.split(',')] for row in re.findall(r'\{([\d,]+)\}',m[1])]
        elif name=='item_name':arrays[name]=re.findall(r'"(\w+)"',m[1])
        else:arrays[name]=m[1].split(',')
        s=s[:m.start()]+s[m.end():]
    s=re.sub(r'charsnd_st\[\d+\],snd_sp\[\d+\];|charlog_msg\[\d+\];|CURRENTImeas\[MAX_SITE\];|for\(I=0;I<MAX_SITE;I\+\+\)Imeas\[I\]=0;','',s)
    commands=arrays.get('send_num');names=arrays.get('item_name')
    if not commands or not names or len(commands)!=len(names) or len({len(c) for c in commands})!=1:raise ValueError('CASE.REVERSE.ARRAY_SIZE')
    return s,commands,names,arrays


def decode_current_cases(name, text, files):
    fs=functions(text)
    if name not in fs:raise ValueError('CASE.REVERSE.FUNCTION_MISSING')
    outer=_clean(fs[name].source);outer=outer[outer.index('{')+1:-1]
    groups=[];models=[];cache={}
    if outer.startswith('SOCKET_SET('):
        # Native compact form: each site block calls the same helper.
        helper=None
        while outer:
            m=re.match(r'SOCKET_SET\((S\d+(?:\|S\d+)*),FRZ_OFF\)\{',outer)
            if not m:raise ValueError('CASE.REVERSE.GROUP_ACTION')
            body,end=_block(outer,m.end()-1);outer=outer[end:]
            call=re.fullmatch(r'(\w+)\(\);',body)
            if not call or (helper and helper!=call[1]):raise ValueError('CASE.REVERSE.HELPER')
            helper=call[1];groups.append([int(v) for v in re.findall(r'S(\d+)',m[1])])
        if helper not in fs:raise ValueError('CASE.REVERSE.HELPER_MISSING')
        body=_clean(fs[helper].source);body=body[body.index('{')+1:-1]
        body,commands,names,arrays=_table(body)
        m=re.match(r'for\(intitem=0;item<(\d+);item\+\+\)\{',body)
        if not m or int(m[1])!=len(names):raise ValueError('CASE.REVERSE.CASE_COUNT')
        inner,end=_block(body,m.end()-1)
        if end!=len(body):raise ValueError('CASE.REVERSE.HELPER_TAIL')
        models.append(_decode_body(inner,commands,names,arrays,files,cache))
    else:
        outer,commands,names,arrays=_table(outer)
        while outer:
            m=re.match(r'SOCKET_SET\((S\d+(?:\|S\d+)*),FRZ_OFF\)\{',outer)
            if not m:raise ValueError('CASE.REVERSE.GROUP_OR_CUSTOM_TAIL: '+outer[:80])
            body,end=_block(outer,m.end()-1);outer=outer[end:];groups.append([int(v) for v in re.findall(r'S(\d+)',m[1])])
            m=re.match(r'for\(intitem=0;item<(\d+);item\+\+\)\{',body)
            if not m or int(m[1])!=len(names):raise ValueError('CASE.REVERSE.CASE_COUNT')
            inner,end=_block(body,m.end()-1)
            if end!=len(body):raise ValueError('CASE.REVERSE.GROUP_TAIL')
            models.append(_decode_body(inner,commands,names,arrays,files,cache))
    if not models or any(x!=models[0] for x in models):raise ValueError('CASE.REVERSE.GROUP_CASE_CONFLICT')
    if len(set(s for g in groups for s in g))!=sum(map(len,groups)):raise ValueError('CASE.REVERSE.DUPLICATE_SITE')
    return dict(models[0],site_groups=groups)
