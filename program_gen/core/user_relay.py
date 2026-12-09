"""Shared validation for explicit user-relay names; no product-specific aliases."""
import re


def relay_name(value):
    text='' if value is None else str(value).strip()
    if text in ('','/'):return None
    if not re.fullmatch(r'[A-Za-z_]\w*',text):raise ValueError('RELAY.NAME.INVALID: '+text)
    return text


def require_declared_relay(value,facts):
    name=relay_name(value)
    if name is None:return
    declared={p.name.casefold() for p in facts.relay_pins}
    if facts.kp_channel:declared.add('kp')
    if name.casefold() not in declared:raise ValueError('RELAY.UNDECLARED: '+name)
