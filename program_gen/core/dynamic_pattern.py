"""Bounded label-domain checks for Chroma's S/SX string-label calls.

Expand only for static inspection, never change emitted test code or execute it.
Unrecognized expressions remain unresolved in the ordinary dependency checker.
"""
import re
from pathlib import PurePosixPath
from program_gen.core.chroma_source import functions,structural_mask


def expand_for_validation(source,files):
    from program_gen.core.debug_roundtrip import _text
    validation=source;checks=[]
    for name,f in functions(source).items():
        if not re.search(r'JUDGE_PAT\(SX?:',f.source):continue
        body=f.source;arrays={};formats={}
        for m in re.finditer(r'\bint\s+(\w+)(?:\[[^]]*\])+\s*=\s*(\{[^;]*\})\s*;',structural_mask(body)):
            if not re.fullmatch(r'[\s{},0-9a-fA-FxX+-]+',m[2]):continue
            values={int(v,0) if v.lower().startswith('0x') else int(v) for v in re.findall(r'0[xX][0-9a-fA-F]+|[+-]?\d+',m[2])}
            if values and all(0<=v<=255 for v in values):arrays[m[1]]=values
        writes=re.sub(r'\bint\s+\w+(?:\[[^]]*\])+\s*=\s*\{[^;]*\}\s*;','',structural_mask(body))
        for m in re.finditer(r'sprintf\(\s*(\w+)\s*,\s*"(\w+):([sS])%02X_(ST|SP)"\s*,\s*(\w+)(?:\[[^]]+\])+\s*\)',body):
            if m[5] not in arrays:continue
            # Writes to the command table make a literal domain unprovable.
            if re.search(r'\b'+re.escape(m[5])+r'\s*\[[^;]+?\]\s*(?:[+*/%-]?=|\+\+|--)',writes):continue
            formats.setdefault(m[1],set()).update((m[2],f'{m[3]}{v:02X}_{m[4]}') for v in arrays[m[5]])
        string_arrays={}
        for m in re.finditer(r'\b(?:const\s+)?char\s+(?:\*\s*)?(\w+)\s*(?:\[[^]]*\])+\s*=\s*\{([^;{}]*)\}\s*;',body):
            strings=re.findall(r'"([A-Za-z0-9_]+)"',m[2])
            if not strings or re.sub(r'"[A-Za-z0-9_]+"|[\s,]','',m[2]):continue
            rest=body[:m.start()]+body[m.end():]
            if re.search(r'\b'+re.escape(m[1])+r'\s*\[[^;]+?\]\s*(?:[+*/%-]?=|\+\+|--)',structural_mask(rest)):continue
            string_arrays[m[1]]=strings
        for m in re.finditer(r'sprintf\(\s*(\w+)\s*,\s*"([A-Za-z0-9_]*)%s([A-Za-z0-9_]*)"\s*,\s*(\w+)\[[^]]+\]\s*\)',body):
            if m[4] not in string_arrays:continue
            formats.setdefault(m[1],set()).update((m[2]+v+m[3],None) for v in string_arrays[m[4]])
        def expand(m):
            if m[1] not in formats or m[2] not in formats:return m[0]
            refs=formats[m[1]]|formats[m[2]]
            for pat,label in refs:
                if label is None and pat.startswith('__'):pat=pat[2:]
                path=next((p for p in files if p.endswith('.pat') and PurePosixPath(p).stem==pat),None)
                if path is None or (label is not None and not re.search(r'^\s*'+re.escape(label)+r'\s*:',structural_mask(_text(files[path]),strings=False),re.M)):
                    raise ValueError('动态Pattern标签不存在：'+name+'/'+pat+':'+str(label))
            checks.append({'item':name,'startVariable':m[1],'endVariable':m[2],'labels':sorted(p+(':'+l if l else '') for p,l in refs)})
            return '\n'.join('JUDGE_PAT('+p+':'+l+','+p+':'+l+');' if l else 'JUDGE_PAT('+p.removeprefix('__')+',__'+p.removeprefix('__')+');' for p,l in sorted(refs))
        checked=re.sub(r'JUDGE_PAT\(SX?:(\w+),SX?:(\w+)\)\s*;',expand,body)
        validation=validation.replace(body,checked,1)
    return validation,checks
