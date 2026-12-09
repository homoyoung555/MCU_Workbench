"""Bounded clocked firmware sessions; reject unrepresented executable statements."""
import re
from program_gen.core.chroma_source import calls
from program_gen.core.sequence_reverse import _clean,_pattern

def model(source,files):
    text=_clean(source).strip();m=re.fullmatch(r'(?:void\s+)?\w+\s*\(\s*\)\s*\{(.*)\}',text,re.S)
    if not m or re.search(r'\b(for|while|if|switch|goto|DEBUG_BREAK)\b',m[1]):raise ValueError('非线性时钟测试项')
    allowed={'POWER_ON','POWER_OFF','PIN_MODE','FRUN_CLK','FRUN_CLK_MODE','JUDGE_PAT','WAIT','TEST_NO'}
    for statement in m[1].split(';'):
        s=statement.strip()
        if not s:continue
        if re.fullmatch(r'TEST_NUM\s*(?:=\s*\d+|\+\+)',s) or re.fullmatch(r'DATALOG_MSG\s*=\s*"[^"\\]*"',s):continue
        if not re.fullmatch(r'(?:'+'|'.join(allowed)+r')\([^;{}]*\)',s):raise ValueError('未表示的时钟语句')
    clocks={};periods={};modes={};events=[];tokens=[];compare=None;started=False;power=None;off=False;forced=False
    def time(v):
        match=re.fullmatch(r'(\d+(?:\.\d+)?)(nS|uS|mS)',v)
        if not match:raise ValueError('未知时钟时间')
        return round(float(match[1])*{'nS':1,'uS':1000,'mS':1000000}[match[2]],4)
    for call,spans in calls(m[1]):
        a=[m[1][slice(*s)].strip() for s in spans]
        if call=='TEST_NO':continue
        if call=='POWER_ON':
            if power is not None or len(a)!=1:raise ValueError('多个时钟电源阶段')
            power=a[0];started=True;events.append(('ON',power))
        elif call=='POWER_OFF':
            if not compare or clocks or off:raise ValueError('时钟未停止或比较未完成')
            off=True;events.append(('OFF',))
        elif not started or off:raise ValueError('阶段外语句')
        elif call=='PIN_MODE':
            if tokens or a[1:]!=['FCLK','EDGE','MASK','IO_ON','OFF']:raise ValueError('不支持的时钟模式或位置')
            modes[a[0]]=a[1:]
        elif call=='FRUN_CLK':
            if tokens or len(a)!=4 or a[0] not in modes:raise ValueError('时钟参数位置不明确')
            periods[a[0]]=tuple(time(v) for v in a[1:])
        elif call=='FRUN_CLK_MODE':
            if len(a)!=4 or a[1:3]!=['1','0']:raise ValueError('不支持时钟开关')
            if a[3]=='ON':
                if tokens or a[0] not in periods:raise ValueError('时钟启动过晚')
                clocks[a[0]]=periods[a[0]];forced=True
            elif a[3]=='OFF' and compare and a[0] in clocks:clocks.pop(a[0])
            else:raise ValueError('时钟停止位置无法表达')
        elif call=='JUDGE_PAT':
            if compare or len(a)!=2:raise ValueError('比较后还有PAT')
            kind,pins,value=_pattern(a[0],a[1],files)
            events.append(('PAT',kind,pins,value,sorted(clocks.items())))
            if kind=='compare':compare=(pins,value)
            elif len(pins)==1 and kind in ('step','native_step'):tokens.append(pins[0]+':'+value)
            else:raise ValueError('时钟步骤不能表达发送帧')
        elif call=='WAIT':
            if compare or len(a)!=1 or not re.fullmatch(r'[1-9]\d*mS',a[0]):raise ValueError('等待不能表达')
            tokens.append('W'+a[0][:-2]);events.append(('WAIT',time(a[0])))
    if not off or not forced or not compare:raise ValueError('不是完整的时钟测试项')
    return {'step':'F-'+'-'.join(tokens),'pins':list(compare[0]),'levels':compare[1],'power':power,'events':events}
