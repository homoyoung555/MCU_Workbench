"""Conservative, non-executing source inspection for generated Chroma PLN files.

This is a structural scanner, not a C compiler. Unclassified outer changes stay
visible to the importer instead of being guessed back into workbook cells.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Function:
    name: str
    start: int
    end: int
    source: str


def structural_mask(text, *, strings=True):
    pattern = r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    def mask(match):
        value = match[0]
        if not strings and not value.startswith(('/', '/*')):
            return value
        return ''.join('\n' if c == '\n' else ' ' for c in value)
    return re.sub(pattern, mask, text)


def normalized(text):
    # Preserve quoted contents; only comments/formatting are insignificant.
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*|\d+(?:\.\d+)?|[^\s]',
                        structural_mask(text, strings=False))
    return tuple(tokens)


def functions(text):
    mask = structural_mask(text)
    depth, depths = 0, []
    for char in mask:
        depths.append(depth)
        depth += (char == '{') - (char == '}')
        if depth < 0:
            raise ValueError('PLN 大括号不匹配')
    if depth:
        raise ValueError('PLN 大括号不匹配')
    signature = re.compile(r'^[ \t]*(?:(?:[A-Za-z_]\w*)[ \t*&]+)*?([A-Za-z_]\w*)[ \t]*\([^;{}]*\)[ \t\r\n]*\{', re.M)
    result = {}
    for match in signature.finditer(mask):
        opening = match.end() - 1
        if depths[opening] != 0:
            continue
        closing = opening + 1
        while closing < len(mask) and not (mask[closing] == '}' and depths[closing] == 1):
            closing += 1
        name = match[1]
        if name in result:
            raise ValueError(f'PLN 函数重复，无法唯一回导：{name}')
        result[name] = Function(name, match.start(), closing + 1, text[match.start():closing + 1])
    return result


def outside_functions(text, parsed=None):
    parsed = parsed or functions(text)
    result, position = [], 0
    for function in sorted(parsed.values(), key=lambda f: f.start):
        result.append(text[position:function.start])
        position = function.end
    result.append(text[position:])
    return ''.join(result)


def test_names(text):
    # Include disabled FLOW items: their bodies still belong to FLOW.
    return set(re.findall(r'^\s*(?://\s*)?([A-Za-z_]\w*)\s+\?', text, re.M))


def declarations(text):
    return {name: value[2] for name, value in declaration_ranges(text).items()}


def declaration_ranges(text):
    mask = structural_mask(text)
    depth = 0
    depths = []
    for char in mask:
        depths.append(depth)
        depth += (char == '{') - (char == '}')
    pattern = re.compile(r'^[ \t]*(?:(?:const|static|unsigned|signed)\s+)*(?:int|double|float|char|bool|long|VOLTAGE|CURRENT|TIME)\b[^;{}\n]*;', re.M)
    result = {}
    for match in pattern.finditer(mask):
        if depths[match.start()] != 0:
            continue
        original = text[match.start():match.end()]
        names = re.findall(r'(?:\b(?:int|double|float|char|bool|long|VOLTAGE|CURRENT|TIME)\s+\**|,)\s*([A-Za-z_]\w*)', original.split('=', 1)[0])
        if names:
            result[','.join(names)] = (match.start(), match.end(), original)
    return result


def calls(text):
    """Yield calls plus top-level argument spans, respecting nested expressions."""
    mask = structural_mask(text)
    for match in re.finditer(r'\b([A-Za-z_]\w*)\s*\(', mask):
        opening = mask.index('(', match.start())
        depth, bracket, start, spans = 1, 0, opening + 1, []
        for index in range(opening + 1, len(mask)):
            char = mask[index]
            if char == '(':
                depth += 1
            elif char == ')':
                depth -= 1
                if depth == 0:
                    spans.append((start, index))
                    yield match[1], spans
                    break
            elif char == '[':
                bracket += 1
            elif char == ']':
                bracket -= 1
            elif char == ',' and depth == 1 and bracket == 0:
                spans.append((start, index))
                start = index + 1


PARAMETER_ARGUMENTS = {
    'WAIT': {0},
    'JUDGE_V_PPMU': {1, 2, 3, 4, 6}, 'JUDGE_I_PPMU': {1, 2, 3, 4, 6},
    'JUDGE_V_MLDPS': {1, 2, 3, 4, 6}, 'JUDGE_I_MLDPS': {1, 2, 3, 4, 6},
    'MEAS_V_PPMU': {1, 2, 4}, 'MEAS_I_PPMU': {1, 2, 4},
    'MEAS_V_MLDPS': {1, 2, 4}, 'MEAS_I_MLDPS': {1, 2, 4},
    'FORCE_I_PPMU': {1, 2, 4, 5, 6}, 'FORCE_V_PPMU': {1, 3, 5},
    'FORCE_I_MLDPS': {1, 2, 3, 4, 7}, 'FORCE_V_MLDPS': {1, 2, 3, 4, 7},
}
_LITERAL = re.compile(r'@?[+-]?(?:0[xX][0-9a-fA-F]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:V|mV|uV|A|mA|uA|nA|pA|S|mS|uS|nS)?\Z')


def parameter_changes(before, after):
    """Extract numeric edits and unambiguous WAIT additions after existing calls."""
    left, right = list(calls(before)), list(calls(after))
    if len(right) > len(left):
        cursor, counts, previous, inserts, removals = 0, {}, None, [], []
        mask = structural_mask(after)
        for name, spans in right:
            if cursor < len(left) and name == left[cursor][0]:
                previous = (name, counts.get(name, 0), spans[-1][1] + 1)
                counts[name] = counts.get(name, 0) + 1
                cursor += 1
                continue
            if name not in ('WAIT','FORCE_V_PPMU') or previous is None:
                return []
            args=[after[slice(*span)].strip() for span in spans]
            if name=='WAIT' and (len(args)!=1 or not _LITERAL.fullmatch(args[0])):return []
            if name=='FORCE_V_PPMU' and (len(args)!=6 or not re.fullmatch(r'[A-Za-z_]\w*',args[0]) or any(v and not _LITERAL.fullmatch(v) for v in args[1:])):return []
            value = args[0] if name=='WAIT' else name+'('+','.join(args)+');'
            start = mask.rfind(name, 0, spans[0][0])
            end = spans[-1][1] + 1
            while end < len(mask) and mask[end].isspace():
                end += 1
            if mask[end:end+1] != ';' or normalized(after[previous[2]:start]) != (';',):
                return []
            inserts.append({'call': previous[0], 'index': previous[1], 'argument': None,
                            'before': '', 'after': value, 'operation': 'wait-after' if name=='WAIT' else 'call-after'})
            removals.append((start, end + 1))
        if cursor != len(left):
            return []
        stripped = after
        for start, end in reversed(removals):
            stripped = stripped[:start] + stripped[end:]
        numeric = parameter_changes(before, stripped)
        if not numeric and normalized(before) != normalized(stripped):
            return []
        return numeric + inserts
    left, right = list(calls(before)), list(calls(after))
    if len(left) != len(right):
        return []
    result, replacements = [], []
    counts = {}
    for (name, spans), (other_name, other_spans) in zip(left, right):
        index = counts.get(name, 0)
        counts[name] = index + 1
        if name != other_name or len(spans) != len(other_spans):
            return []
        for argument, ((start, end), (other_start, other_end)) in enumerate(zip(spans, other_spans)):
            old, new = before[start:end].strip(), after[other_start:other_end].strip()
            if normalized(old) == normalized(new):
                continue
            if argument not in PARAMETER_ARGUMENTS.get(name, ()) or not _LITERAL.fullmatch(old) or not _LITERAL.fullmatch(new):
                return []
            result.append({'call': name, 'index': index, 'argument': argument, 'before': old, 'after': new})
            replacements.append((start, end, after[other_start:other_end]))
    restored = before
    for start, end, value in reversed(replacements):
        restored = restored[:start] + value + restored[end:]
    return result if normalized(restored) == normalized(after) else []


def flow_owned_body(text):
    """Top-level initial TEST_NUM comes from current FLOW, never the saved body."""
    match = re.search(r'\{\s*TEST_NUM\s*=\s*([^;]*);', structural_mask(text))
    if match:
        return text[:match.start(1)] + '0' + text[match.end(1):]
    return text


def restore_test_number(custom, current):
    match = re.search(r'\{\s*TEST_NUM\s*=\s*(\d+)\s*;', structural_mask(current))
    if match:
        original = re.search(r'\{\s*TEST_NUM\s*=\s*([^;]*);', structural_mask(custom))
        if original:
            return custom[:original.start(1)] + match[1] + custom[original.end(1):]
        opening = structural_mask(custom).find('{')
        return custom[:opening + 1] + '\n  TEST_NUM=' + match[1] + ';' + custom[opening + 1:]
    return custom
