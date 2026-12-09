"""Strict vector-format bridge; no register/protocol or timing guesses."""
from dataclasses import dataclass
import re

@dataclass(frozen=True)
class Vector:
    bits:str
    repeat:int=1
    timing:str=''
    stop:bool=False

def parse_chroma(text):
    from program_gen.core.chroma_source import structural_mask
    text=structural_mask(text,strings=False)
    header=re.search(r'\bHEADER\s+([\w,\s]+);\s*SPM_PATTERN\(\w+\)\s*\{',text)
    if not header:raise ValueError('Invalid Chroma HEADER/body')
    pins=tuple(p.strip() for p in header[1].split(','));body=text[header.end():]
    if not re.fullmatch(r'[\s\S]*\}\s*',body):raise ValueError('Missing closing pattern brace')
    body=body[:body.rfind('}')];vectors=[];labels={};cursor=0
    token=re.compile(r'(?:(?P<label>[A-Za-z_]\w*)\s*:\s*)?\*(?P<bits>[01HLXKZ]+)\*\s*(?P<op>TS\d+|RPT\s+\d+|STOP)?\s*;')
    for m in token.finditer(body):
        if body[cursor:m.start()].strip():raise ValueError('Unsupported PAT syntax: '+body[cursor:m.start()].strip()[:100])
        if vectors and vectors[-1].stop:raise ValueError('Instructions after STOP')
        bits,op=m['bits'],m['op'] or ''
        if len(bits)!=len(pins):raise ValueError('Vector/header width mismatch')
        if m['label']:
            if m['label'] in labels:raise ValueError('Duplicate PAT label')
            labels[m['label']]=len(vectors)
        repeat=int(op.split()[1]) if op.startswith('RPT ') else 1
        if repeat<1:raise ValueError('Invalid repeat')
        vectors.append(Vector(bits,repeat,op if op.startswith('TS') else '',op=='STOP'));cursor=m.end()
    if body[cursor:].strip() or not vectors or not vectors[-1].stop:raise ValueError('Incomplete PAT')
    return pins,tuple(vectors),labels

def convert(text,*,write_regions=None,timing_map=None):
    pins,vectors,labels=parse_chroma(text);write_regions=write_regions or {}
    start={};end={};ranges={}
    for name,width in write_regions.items():
        if name not in labels:raise ValueError('Missing field label '+name)
        i=labels[name];j=i+width-1
        if i==0 or j>=len(vectors)-1 or any(v.repeat!=1 or v.timing or v.stop or 'K' in v.bits for v in vectors[i:j+1]):raise ValueError('Field is not a plain contiguous vector range '+name)
        stem='FIELD_'+name;start[i]=stem+'_st';end[j]=stem+'_sp';ranges[name]=(stem+'_st',stem+'_sp')
    inverse={i:name for name,i in labels.items()};out=['HEAD[PIN_NAME]:',','.join(pins)+';','END_HEAD;','@@PATTERN_DEFINE'];capture=0;cycles=0
    timings={'TS1':'G1_1','TS2':'G1_2','TS5':'G1_4','TS6':'G1_5'}
    if timing_map:timings.update(timing_map)
    for i,v in enumerate(vectors):
        label='START' if i==0 else 'END' if v.stop else start.get(i) or end.get(i) or inverse.get(i,'')
        if label in ('START','END') and i not in (0,len(vectors)-1):raise ValueError('Reserved SD label in middle of PAT')
        if v.timing and v.timing not in timings:raise ValueError('Timing has no confirmed S100 mapping: '+v.timing)
        iscap='K' in v.bits
        if iscap and v.bits.count('K')!=1:raise ValueError('Multiple capture channels per cycle not supported')
        bits=v.bits.replace('K','L');remaining=v.repeat;first=True
        while remaining:
            n=1 if iscap else min(remaining,65535)
            suffix=('TIMING_SET '+timings[v.timing]+';' if v.timing and first else '')+('PTN_TRIG;' if iscap else '')+('RPT '+str(n)+';' if n>1 else '')
            prefix=(label+':') if first and label else '      '
            out.append(prefix+bits+';'+suffix);remaining-=n;first=False
        capture+=v.repeat if iscap else 0;cycles+=v.repeat
    out.append('@@END_PATTERN_DEFINE')
    return '\n'.join(out)+'\n',{'pins':pins,'vectorRows':len(vectors),'cycles':cycles,'captureBits':capture,'writeRanges':ranges,'timingMap':{v.timing:timings[v.timing] for v in vectors if v.timing}}
