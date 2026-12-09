"""Recover explicit resource renames without rewriting arbitrary C symbols."""
import re
from program_gen.core.chroma_source import calls, structural_mask, normalized, flow_owned_body


def reverse_pattern_names(before, after, available):
    def arguments(text):
        return [[(text[slice(*span)].strip(),span) for span in spans]
                for name,spans in calls(text) if name=='JUDGE_PAT']
    a,b=arguments(before),arguments(after)
    if not a or len(a)!=len(b):return None
    mapping={};edits=[]
    for old,new in zip(a,b):
        if [v for v,_ in old]==[v for v,_ in new]:continue
        if len(old)!=2 or len(new)!=2:return None
        x,y=old[0][0],new[0][0]
        if not all(re.fullmatch(r'[A-Za-z_]\w*',v) for v in (x,y)):return None
        if old[1][0]!='__'+x or new[1][0]!='__'+y or y not in available:return None
        if x in mapping and mapping[x]!=y:return None
        mapping[x]=y
        edits.extend(((old[0][1],y),(old[1][1],'__'+y)))
    if not mapping:return None
    for old,new in zip(a,b):
        if old and old[0][0] in mapping and (not new or new[0][0]!=mapping[old[0][0]]):return None
    mask=structural_mask(before,strings=False)
    for m in re.finditer(r'\bDATALOG_MSG\s*=\s*"([A-Za-z_]\w*)"',mask):
        if m[1] in mapping:edits.append((m.span(1),mapping[m[1]]))
    expected=before
    for (start,end),value in sorted(edits,reverse=True):expected=expected[:start]+value+expected[end:]
    return {'mapping':mapping,'expected':expected,
            'complete':normalized(flow_owned_body(expected))==normalized(flow_owned_body(after))}


def pattern_users_agree(before_sources, after_sources, owner, mapping, available):
    """A workbook link is CP-wide, so every existing user must agree."""
    for name,source in before_sources.items():
        if name==owner:continue
        used={source[slice(*spans[0])].strip() for call,spans in calls(source) if call=='JUDGE_PAT' and spans}
        shared=used & mapping.keys()
        if not shared:continue
        q=reverse_pattern_names(source,after_sources.get(name,source),available)
        if q is None or any(q['mapping'].get(old)!=mapping[old] for old in shared):return False
    return True


def reverse_frequency_pattern_names(before, after, available):
    """Align unique measurement anchors when extra FREQ cases were inserted.

    No frequency is inferred from a pattern name or comment. Changed/duplicate
    judge contracts and conditionally executed blocks remain unresolved.
    """
    block=re.compile(r'\bJUDGE_PAT\s*\(\s*([A-Za-z_]\w*)\s*,\s*(__[A-Za-z_]\w*)\s*\)\s*;\s*(WAIT\s*\(\s*\d+\s*(?:mS|uS)\s*\)\s*;\s*JUDGE_FREQ\s*\([^;{}]*\)\s*;)',re.I)
    def groups(source):
        mask=structural_mask(source,strings=False)
        if re.search(r'\b(?:for|while|if|switch|goto|do)\b',structural_mask(source)):return None
        found=list(block.finditer(mask))
        if len(found)!=sum(name=='JUDGE_PAT' for name,_ in calls(source)):return None
        keys=[normalized(m[3]) for m in found]
        if len(set(keys))!=len(keys) or any(m[2]!='__'+m[1] for m in found):return None
        return found,keys
    a,b=groups(before),groups(after)
    if not a or not b or not a[0] or not set(a[1])<=set(b[1]):return None
    positions=[b[1].index(k) for k in a[1]]
    if positions!=sorted(positions):return None
    mapping={};edits=[]
    for old,i in zip(a[0],positions):
        new=b[0][i]
        if old[1]==new[1]:continue
        if new[1] not in available or old[1] in mapping and mapping[old[1]]!=new[1]:return None
        mapping[old[1]]=new[1];edits.extend(((old.span(1),new[1]),(old.span(2),'__'+new[1])))
    if not mapping:return None
    for old,i in zip(a[0],positions):
        if old[1] in mapping and b[0][i][1]!=mapping[old[1]]:return None
    for m in re.finditer(r'\bDATALOG_MSG\s*=\s*"([A-Za-z_]\w*)"',structural_mask(before,strings=False)):
        if m[1] in mapping:edits.append((m.span(1),mapping[m[1]]))
    expected=before
    for (start,end),value in sorted(edits,reverse=True):expected=expected[:start]+value+expected[end:]
    return {'mapping':mapping,'expected':expected,'complete':normalized(flow_owned_body(expected))==normalized(flow_owned_body(after))}
