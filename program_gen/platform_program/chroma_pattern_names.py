"""Project long resource identifiers at the Chroma output boundary."""
from dataclasses import replace
import json
from pathlib import PurePosixPath
import re
from program_gen.render_plan import ArtifactPlan, RenderPlan

MAX_PATTERN_NAME = 32  # Confirmed tester limit; preserve existing names up to this length.


def _readable_alias(name):
    candidate = name
    for old, new in (('_SWD_FREQ_', '_SWD_F_'), ('_MODE', '_M'), ('_DIV', '_D'),
                     ('_SWD_', '_S_'), ('_VERIFY', '_VFY'), ('_DEFAULT', '_DEF'),
                     ('_PROGRAM', '_PGM'), ('_FACTORY', '_FACT'), ('_FREQUENCY', '_FREQ')):
        candidate = re.sub(re.escape(old), new, candidate, flags=re.I)
        if len(candidate) <= MAX_PATTERN_NAME:
            return candidate
    # Keep recognizable start/end tokens, including trailing mode/divider values.
    if len(candidate) > MAX_PATTERN_NAME:
        candidate = candidate[:16].rstrip('_') + '_' + candidate[-15:].lstrip('_')
    return candidate


def shorten_pattern_names(plan):
    if plan.target.platform.casefold() != 'chroma': return plan
    names = {PurePosixPath(a.relative_path).stem for a in plan.artifacts if a.relative_path.endswith('.pat')}
    occupied = {n.casefold() for n in names if len(n) <= MAX_PATTERN_NAME}
    mapping = {}
    for name in sorted(names):
        if len(name) <= MAX_PATTERN_NAME: continue
        candidate = _readable_alias(name)
        number = 2
        while candidate.casefold() in occupied:
            suffix = '_' + str(number)
            candidate = _readable_alias(name)[:MAX_PATTERN_NAME-len(suffix)].rstrip('_') + suffix
            number += 1
        occupied.add(candidate.casefold()); mapping[name] = candidate
    if not mapping: return plan
    def project(data):
        # Latin-1 provides a byte-preserving view, including GBK comments.
        text = data.decode('latin-1')
        for old,new in mapping.items():
            token = re.escape(old)
            text = re.sub(r'(\b(?:SPM_PATTERN|JUDGE_PAT)\s*\(\s*)' + token + r'\b',lambda m:m[1]+new,text)
            text = re.sub(r'\b__' + token + r'\b', '__'+new, text)
            text = re.sub(r'(?<![A-Za-z0-9_])' + token + r'(?=:)', new, text)
            text = re.sub(r'(?<![A-Za-z0-9_])' + token + r'\.pat\b',new+'.pat',text)
        return text.encode('latin-1')
    artifacts=[]
    for artifact in plan.artifacts:
        path=PurePosixPath(artifact.relative_path)
        renamed=path.with_name(mapping[path.stem]+path.suffix).as_posix() if path.suffix=='.pat' and path.stem in mapping else artifact.relative_path
        blockers=list(artifact.release_blockers)
        for old,new in mapping.items(): blockers=[b.replace(old+'.pat',new+'.pat') for b in blockers]
        content=project(artifact.content) if path.suffix in ('.pat','.pln','.dec') else artifact.content
        artifacts.append(replace(artifact,relative_path=renamed,content=content,release_blockers=tuple(blockers)))
    artifacts.append(ArtifactPlan('pattern_name_map.json',json.dumps(mapping,ensure_ascii=True,indent=2),'metadata',('chroma-pattern-names',)))
    return RenderPlan.from_artifacts(plan.target,artifacts)
