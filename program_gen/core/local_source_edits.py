"""Conservative token-range three-way edits; no code execution or fuzzy match."""
import re
from difflib import SequenceMatcher
from program_gen.core.chroma_source import structural_mask,normalized,functions

_TOKEN=re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*|\d+(?:\.\d+)?|[^\s]')

def _tokens(source):
    return list(_TOKEN.finditer(structural_mask(source,strings=False)))

def _scopes(tokens):
    stack=[];result=[];start=0
    for i,t in enumerate(tokens):
        result.append(tuple(stack))
        if t=='{':stack.append(tuple(tokens[start:i]));start=i+1
        elif t=='}':
            if stack:stack.pop()
            start=i+1
        elif t==';':start=i+1
    result.append(tuple(stack));return result

def compile_edits(before,after):
    a,b=_tokens(before),_tokens(after);x=[m[0] for m in a];y=[m[0] for m in b]
    if len(functions(before))!=1 or set(functions(before))!=set(functions(after)):return []
    changes=[]
    for tag,i,j,k,l in SequenceMatcher(None,x,y,autojunk=False).get_opcodes():
        if tag=='equal':continue
        if i==0 or j>=len(x):return []
        changes.append({'startToken':i,'endToken':j,'oldTokens':x[i:j],
                        'replacement':after[b[k].start():b[l-1].end()] if k<l else '',
                        'scope':[list(v) for v in _scopes(x)[i]]})
    return changes

def apply_edits(before,after,current):
    if normalized(current)==normalized(after):return current
    changes=compile_edits(before,after)
    if not changes:raise ValueError('无法划定局部代码边界')
    a,c=_tokens(before),_tokens(current);x=[v[0] for v in a];y=[v[0] for v in c]
    # Baseline/current matching is used only to map unchanged tokens. All local
    # edit ranges and their nearest statement anchor must remain unchanged.
    mapping={}
    for block in SequenceMatcher(None,x,y,autojunk=False).get_matching_blocks():
        for n in range(block.size):mapping[block.a+n]=block.b+n
    scopes=_scopes(y);pending=[]
    for edit in changes:
        i,j=edit['startToken'],edit['endToken']
        left=i-1
        # Include the complete preceding statement, not merely a semicolon.
        if i==j and x[left]==';':
            left-=1
            while left>0 and x[left-1] not in (';','{','}'):left-=1
        indices=list(range(left,j+min(2,len(x)-j)))
        if any(n not in mapping for n in indices):raise ValueError('局部改动或相邻操作同时被母本修改')
        positions=[mapping[n] for n in indices]
        if positions!=list(range(positions[0],positions[0]+len(positions))):raise ValueError('局部改动位置新增其他逻辑或出现歧义')
        start=mapping[i] if i in mapping else mapping[i-1]+1
        if scopes[start]!=tuple(tuple(v) for v in edit['scope']):raise ValueError('局部改动所在循环或条件作用域已改变')
        # Reject duplicate evidence, even if SequenceMatcher chose one occurrence.
        needle=x[left:j+min(2,len(x)-j)]
        hits=sum(y[n:n+len(needle)]==needle for n in range(len(y)-len(needle)+1))
        if hits!=1:raise ValueError('局部改动锚点不唯一')
        lo=c[start].start() if i<j else c[mapping[i-1]].end()
        hi=c[mapping[j-1]].end() if i<j else lo
        replacement=edit['replacement']
        if not replacement and lo>0 and hi<len(current) and (current[lo-1].isalnum() or current[lo-1]=='_') and (current[hi].isalnum() or current[hi]=='_'):replacement=' '
        pending.append((lo,hi,replacement))
    for lo,hi,value in sorted(pending,reverse=True):current=current[:lo]+value+current[hi:]
    if set(functions(current))!=set(functions(before)):raise ValueError('局部改动破坏函数结构')
    return current
