"""Conservative three-way merge of proven default initializer assignments."""
from decimal import Decimal
import re
from program_gen.core.chroma_source import structural_mask

_NUMBER = r"(?:0[xX][0-9a-fA-F]+(?:[uUlL]*)|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:[uUlLfF]*))"
_TOKEN = re.compile(_NUMBER + r"|[A-Za-z_]\w*|<<|>>|&&|\|\||==|!=|<=|>=|[^\s]")
_NUM = re.compile(_NUMBER + r"\Z")


def _value(token):
    if token.lower().startswith('0x'):
        return Decimal(int(re.sub(r'[uUlL]+$', '', token), 16))
    return Decimal(re.sub(r'[uUlLfF]+$', '', token))


def _assignments(source, symbols):
    masked = structural_mask(source, strings=True)
    result = {}
    for symbol in symbols:
        pattern = re.compile(r'\b' + re.escape(symbol) + r'\s*(\[\s*SOCKET\s*\])?\s*=(?!=)([^;]*);')
        matches = list(pattern.finditer(masked))
        if len(matches) > 1:
            raise ValueError(f'ambiguous initializer occurrence: {symbol}')
        if not matches:
            continue
        match = matches[0]
        result[symbol] = (bool(match[1]), tuple(_TOKEN.finditer(masked, match.start(2), match.end(2))))
    return result


def merge_default_initializations(before: str, generated: str, custom: str, allowed_symbols: set[str], *, propagate_symbols=frozenset()) -> str:
    """Preserve imported runtime values unless propagation is explicitly selected.

    The caller must prove that before/generated differ only in allowed default
    assignments. This function additionally proves each RHS token graph and
    assignment occurrence agrees across all three inputs. Shift counts cannot
    change. Conflicting edits to a generated-changed literal raise ValueError.
    """
    if not allowed_symbols:
        return custom
    if not set(propagate_symbols)<=allowed_symbols:raise ValueError('propagation symbol is outside proven scope')
    old, new, edited = (_assignments(s, allowed_symbols) for s in (before, generated, custom))
    if old.keys() != new.keys() or old.keys() != edited.keys():
        raise ValueError('initializer assignment occurrence mismatch')
    replacements = []
    for symbol in old:
        triples = (old[symbol], new[symbol], edited[symbol])
        if len({x[0] for x in triples}) != 1:
            raise ValueError(f'initializer index graph changed: {symbol}')
        token_lists = tuple(x[1] for x in triples)
        if len({len(x) for x in token_lists}) != 1:
            raise ValueError(f'initializer expression shape changed: {symbol}')
        shift_counts = set()
        for pos, token in enumerate(token_lists[0]):
            if token[0] not in ('<<', '>>'):
                continue
            following = pos + 1
            if following < len(token_lists[0]):
                if token_lists[0][following][0] != '(':
                    shift_counts.add(following)
                else:
                    depth = 0
                    for k in range(following, len(token_lists[0])):
                        current = token_lists[0][k][0]
                        depth += (current == '(') - (current == ')')
                        shift_counts.add(k)
                        if not depth:
                            break
        for index, tokens in enumerate(zip(*token_lists)):
            values = tuple(t[0] for t in tokens)
            numeric = tuple(bool(_NUM.fullmatch(v)) for v in values)
            if not all(numeric):
                if any(numeric) or len(set(values)) != 1:
                    raise ValueError(f'initializer identifier/operator graph changed: {symbol}')
                continue
            a, b, c = map(_value, values)
            if index in shift_counts and not a == b == c:
                raise ValueError(f'initializer shift count changed: {symbol}')
            if a == b:
                continue
            if c == b:
                continue
            if c != a:
                raise ValueError(f'conflicting default literal: {symbol}')
            if symbol in propagate_symbols:
                replacements.append((tokens[2].start(), tokens[2].end(), values[1]))
    for start, end, value in sorted(replacements, reverse=True):
        custom = custom[:start] + value + custom[end:]
    return custom
