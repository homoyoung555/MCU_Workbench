"""Explicit pre-protocol PPMU setup carried by Recipe ENTER plans."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class PpmuPreparation:
    pin: str
    voltage: float
    range_ma: float
    wait: object


def compile_preparation(call,pin):
    if call is None:return None
    voltage=call.named_parameter('PRE_V');current=call.named_parameter('PRE_RANGE');wait=call.time_parameter('PRE_WAIT')
    if voltage is None and current is None and wait is None:return None
    if voltage is None or current is None or wait is None:raise ValueError('ENTER预处理必须同时指定PRE_V/PRE_RANGE/PRE_WAIT')
    if not re.fullmatch(r'[A-Za-z_]\w*',pin):raise ValueError('ENTER预处理管脚无效')
    v=float(voltage[:-1]);a=float(current[:-2])
    if not -6<=v<=6 or a not in (0.002,0.02,0.2,2.0,32.0):raise ValueError('ENTER预处理电压或PPMU量程不支持')
    return PpmuPreparation(pin,v,a,wait)


def duration_text(wait):
    if wait is None:return None
    return str(wait.amount)+('mS' if wait.unit=='MS' else 'uS')


def chroma_preparation(plan):
    if plan is None:return ()
    return (f'  FORCE_V_PPMU({plan.pin}, {plan.voltage}V, ,@{plan.range_ma:g}mA, , {duration_text(plan.wait)});',)
