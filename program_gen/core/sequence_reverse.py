"""Strict, pure reverse decoder for linear Chroma firmware sessions.

Only digital level, validated byte framing, WAIT and digital compare patterns
are representable. Unknown pattern programs are rejected, never treated as an
implicit download. TS1 is the Chroma firmware renderer contract (200 ns).
"""
from __future__ import annotations
import re


class SequenceReverseError(ValueError):
    """Source cannot be represented without losing executable behavior."""


def _clean(text):
    # Keep string literals intact while removing comments.
    return re.sub(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\r\n]*',
                  lambda m: m[0] if m[0].startswith('"') else '', text, flags=re.S)


def _pattern(start, end, files):
    name, _, label = start.partition(':')
    matches = []
    for path, data in files.items():
        if path.lower().endswith('.pat'):
            try:
                decoded = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                decoded = data.decode('gb18030')
            text = _clean(decoded)
            if re.search(r'\bSPM_PATTERN\s*\(\s*' + re.escape(name) + r'\s*\)', text):
                matches.append(text)
    if len(matches) != 1:
        raise SequenceReverseError(f'pattern {name}: expected one PAT definition, found {len(matches)}')
    text = matches[0]
    header = re.search(r'\bHEADER\s+([\w,\s]+);', text)
    if not header:
        raise SequenceReverseError(f'pattern {name}: missing HEADER')
    pins = tuple(x.strip() for x in header[1].split(','))
    body = text[text.index('{') + 1:text.rindex('}')]
    if label:
        end_name, sep, end_label = end.partition(':')
        if not sep or end_name != name:
            raise SequenceReverseError('pattern endpoints must use the same resource')
        a = re.search(r'(?m)^\s*' + re.escape(label) + r'\s*:', body)
        b = re.search(r'(?m)^\s*' + re.escape(end_label) + r'\s*:', body)
        if not a or not b or b.start() <= a.end():
            raise SequenceReverseError('missing or reversed pattern labels')
        body = body[a.end():b.start()]
    elif end != '__' + name:
        raise SequenceReverseError('unsupported whole-pattern endpoint')
    vector = re.compile(r'\*([X01HL]+)\*\s*(TS1|STOP|RPT\s+\d+)?\s*;')
    rows = []
    cursor = 0
    for m in vector.finditer(body):
        if body[cursor:m.start()].strip():
            raise SequenceReverseError(f'pattern {name}: unsupported PAT instruction')
        if len(m[1]) != len(pins):
            raise SequenceReverseError('PAT vector/header width mismatch')
        rows.append((m[1], m[2] or ''))
        cursor = m.end()
    if body[cursor:].strip() or not rows:
        raise SequenceReverseError(f'pattern {name}: unsupported PAT instructions or empty range')
    active = [(v, op) for v, op in rows if set(v) != {'X'}]
    if not active:
        raise SequenceReverseError('empty active pattern')
    if all(set(v) <= {'H', 'L', 'X'} for v, _ in active):
        values = {v for v, _ in active}
        if len(values) != 1 or 'X' in next(iter(values)):
            raise SequenceReverseError('compare range requires one complete stable expectation')
        return 'compare', pins, next(iter(values))
    if len(pins) != 1 or any(v not in ('0', '1') for v, _ in active):
        raise SequenceReverseError('unsupported driven pattern')
    bits = ''.join(v for v, _ in active)
    reps = [int(op.split()[1]) if op.startswith('RPT ') else 1 for _, op in active]
    # Both legacy byte framing (last data bit extended) and native renderer framing.
    legacy = len(active) == 12 and reps == [632, 422, 422, 422] + [422]*7 + [502]
    native = len(active) == 13 and reps == [632, 422, 422, 422] + [422]*8 + [502] and bits[-1] == '0'
    if (legacy or native) and bits[:4] == '1010':
        return ('legacy_step' if legacy else 'native_step'), pins, str(int(bits[4:12], 2))
    if len(set(reps)) != 1:
        raise SequenceReverseError(f'pattern {name}: multiple level changes with unequal/unsupported durations {reps}')
    ns = reps[0] * 200
    return 'step', pins, ''.join('H' if b == '1' else 'L' for b in bits) + f'-{ns}ns'


def reverse_firmware_function(source: str, files: dict[str, bytes]) -> tuple[dict, ...]:
    """Return FLOW-ready phase facts or raise SequenceReverseError.

    Keys: mode, power_profile, sub, step, compare_pins, compare_levels,
    Recipe. Explicit pin scopes and decimal byte values retain the native
    RUN_SEQUENCE parser syntax. No file writes or source-name heuristics.
    """
    text = _clean(source).strip()
    wrapper = re.fullmatch(r'(?:void\s+)?[A-Za-z_]\w*\s*\(\s*\)\s*\{(.*)\}', text, re.S)
    if not wrapper:
        raise SequenceReverseError('expected exactly one complete firmware function')
    body = wrapper[1]
    if re.search(r'\b(?:for|while|do|if|else|switch|goto|DEBUG_BREAK)\b', body):
        raise SequenceReverseError('loops, branches and DEBUG_BREAK are not linear firmware sequences')
    phases, phase, tokens, message = [], None, [], ''
    for statement in body.split(';'):
        s = statement.strip()
        if not s:
            continue
        if re.fullmatch(r'TEST_NUM\s*(?:=\s*\d+|\+\+)', s) or re.fullmatch(r'TEST_NO\s*\(\s*TEST_NUM\s*\)', s):
            continue
        m = re.fullmatch(r'DATALOG_MSG\s*=\s*"([^"\\]*)"', s)
        if m:
            message = m[1]
            continue
        m = re.fullmatch(r'POWER_ON\s*\(\s*(\w+)\s*\)', s)
        if m:
            if phase is not None:
                raise SequenceReverseError('nested POWER_ON')
            phase = dict(mode='keil', power_profile=m[1], sub='', step='', compare_pins=(), compare_levels='', Recipe='RUN_SEQUENCE-JUDGE')
            tokens = []
            continue
        if re.fullmatch(r'POWER_OFF\s*\(\s*\)', s):
            if phase is None or not phase['compare_levels']:
                raise SequenceReverseError('POWER_OFF without a completed compare phase')
            phase['step'] = '-'.join(tokens)
            phases.append(phase)
            phase = None
            continue
        if phase is None:
            raise SequenceReverseError(f'operation outside power session: {s}')
        if phase['compare_levels']:
            raise SequenceReverseError('operations after terminal compare are unsupported')
        m = re.fullmatch(r'WAIT\s*\(\s*([1-9]\d*)mS\s*\)', s)
        if m:
            tokens.append('W' + m[1])
            continue
        m = re.fullmatch(r'JUDGE_PAT\s*\(\s*([\w:]+)\s*,\s*([\w:]+)\s*\)', s)
        if m:
            kind, pins, value = _pattern(m[1], m[2], files)
            if kind == 'compare':
                phase.update(sub=message, compare_pins=pins, compare_levels=value, target=','.join(pins) + ':' + value)
            else:
                if kind in ('legacy_step','native_step'):
                    frame='LEGACY_LAST_BIT' if kind=='legacy_step' else 'ZERO_TAIL'
                    if phase.get('send_frame',frame)!=frame:raise SequenceReverseError('mixed send framing')
                    phase['send_frame']=frame
                tokens.append(pins[0] + ':' + value)
            continue
        raise SequenceReverseError(f'unsupported linear statement: {s}')
    if phase is not None or not phases:
        raise SequenceReverseError('missing POWER_OFF or no representable phases')
    return tuple(phases)
