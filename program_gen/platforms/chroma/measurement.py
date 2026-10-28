"""Chroma MLDPS mechanics shared by Trim and Verify renderers."""

from program_gen.core.measurement_resource import MeasurementResource


def power_on_name(resource, family, pin):
    if resource == MeasurementResource.MLDPS and family == 'VOLTAGE':
        return f'POWER_ON_MEASURE_{pin.upper()}'
    return 'POWER_ON'


def mldps_force(family,pin,force,*,settings):
    if settings is None:
        raise ValueError('MLDPS.FORCE.PLAN_MISSING')
    if family == 'VOLTAGE':
        # 6 V compliance covers the ordinary reference outputs up to 4.096 V;
        # the 2 V clamp used by the OS test would clip those outputs.
        return f'  FORCE_I_MLDPS({pin}, {force},{settings.current_range},{settings.voltage_range},{settings.voltage_compliance},NORM,ON,2mS);'
    if family == 'CURRENT':
        return f'  FORCE_V_MLDPS({pin}, {force},{settings.voltage_range},{settings.current_range},{settings.current_clamp},NORM,ON,2mS);'
    raise ValueError(f'MLDPS.MEASUREMENT.FAMILY: {family}')


def mldps_measure(family,pin,settle,indent='    '):
    operation = 'V' if family == 'VOLTAGE' else 'I'
    return f'{indent}MEAS_{operation}_MLDPS({pin},2mS,16,AVE,{settle});'


def mldps_judge(family,pin,low,high,unit,settle,*,sample_count=16):
    operation = 'V' if family == 'VOLTAGE' else 'I'
    return f'  JUDGE_{operation}_MLDPS({pin}, {_num(low)}{unit}, {_num(high)}{unit}, 2mS,{sample_count},AVE,{settle},,);'


def _num(value):
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


def mldps_result(pin,site='SOCKET'):
    # Numeric reads are assigned, converted or compared by Trim/EXPORT.
    return f'RESULT_MLDPS({site}, {pin})'


def mldps_release(pin):
    return (f'  FORCE_V_MLDPS({pin},0V,@6V,@500mA,100mA,NORM,OFF,2mS);',)
