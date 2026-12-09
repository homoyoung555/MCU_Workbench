"""Render compact, typed current cases with trace-derived KP groups."""
import re
from program_gen.core.firmware_render import FirmwareBodyRender
from program_gen.core.run_sequence import SendCodeAction


def render_current_cases(loop, name, facts):
    from program_gen.platforms.chroma.firmware_test_renderer import generate_level_sequence_resource,generate_send_code_resource,_Renderer
    from program_gen.core.trigger_pattern import trigger_pattern_name
    bindings={p.name:p for p in facts.pins}
    for pin in (loop.rail,loop.trigger.pin,loop.send_pin):
        if pin not in bindings:raise ValueError('FW.CASE.PIN_UNDECLARED: '+pin)
    if bindings[loop.rail].kind!='pwr':raise ValueError('FW.CASE.RESOURCE: current measurement requires MLDPS')
    groups=getattr(facts,'kp_site_groups',())
    if facts.kp_channel and not groups:raise ValueError('FW.CASE.KP_GROUP_MISSING: PIN DEC must identify F0/F1')
    groups=groups or (('ALL',tuple(range(facts.site_count))),)
    if sorted(s for _,sites in groups for s in sites)!=list(range(facts.site_count)):raise ValueError('FW.CASE.SITE_GROUP_COVERAGE')
    send_action=SendCodeAction(loop.send_pin,0,True,loop.legacy_tail)
    trigger=loop.trigger_name or trigger_pattern_name(loop.trigger)
    send=loop.send_name or trigger_pattern_name(send_action)
    resources=[]
    for resource,newname,is_send in [(generate_level_sequence_resource(loop.trigger),trigger,False),(generate_send_code_resource(send_action),send,True)]:
        # Generated templates only; explicit resource identity is carried by the typed plan.
        oldname=re.search(rb'SPM_PATTERN\((\w+)\)',resource.content)[1].decode()
        content=resource.content.replace(('SPM_PATTERN('+oldname+')').encode(),('SPM_PATTERN('+newname+')').encode())
        if is_send and loop.label_prefix!='S':content=re.sub(rb'(?m)^S([0-9A-F]{2}_(?:ST|SP):)',lambda m:loop.label_prefix.encode()+m[1],content)
        resources.append(_Renderer._generated(newname,loop.send_pin if is_send else loop.trigger.pin,content,'send-code' if is_send else 'level-sequence'))
    cases=loop.cases;n=len(cases);width=len(cases[0].codes);helper=name+'_Cases'
    groups_by_force={}
    for i,c in enumerate(cases):groups_by_force.setdefault((c.settings.current_range,c.settings.current_clamp,c.settings.voltage_range),[]).append(i)
    fmt=lambda v:format(v,'.12g')
    lines=[f'{helper}()', '{',f'  char snd_st[{max(32,len(send)+9)}],snd_sp[{max(32,len(send)+9)}];',
           f'  int send_num[{n}][{width}]={{'+','.join('{'+','.join(map(str,c.codes))+'}' for c in cases)+'};',
           f'  char item_name[{n}][{max(32,max(len(c.sub) for c in cases)+1)}]={{'+','.join('"'+c.sub+'"' for c in cases)+'};',
           f'  CURRENT low_limit[{n}]={{'+','.join(fmt(c.low)+c.unit for c in cases)+'};',
           f'  CURRENT high_limit[{n}]={{'+','.join(fmt(c.high)+c.unit for c in cases)+'};',
           f'  TIME case_wait[{n}]={{'+','.join(str(c.wait_ms)+'mS' for c in cases)+'};',
           '  CURRENT Imeas[MAX_SITE];', '  for(I=0;I<MAX_SITE;I++) Imeas[I]=0;']
    for c in cases:
        lines.append(f'  // RANGE {c.sub}: {c.settings.current_range}, clamp {c.settings.current_clamp} ({c.settings.range_source})')
        lines.extend('  // WARNING '+c.sub+': '+warning for warning in c.settings.warnings)
    lines += [f'  for(int item=0;item<{n};item++)','  {',f'    POWER_ON({loop.power_profile});',
              f'    TEST_NUM++; TEST_NO(TEST_NUM); DATALOG_MSG="{trigger}";',f'    JUDGE_PAT({trigger},__{trigger});',
              f'    for(int index=0;index<{width};index++)','    {',
              f'      sprintf(snd_st,"{send}:{loop.label_prefix}%02X_ST",send_num[item][index]);',
              f'      sprintf(snd_sp,"{send}:{loop.label_prefix}%02X_SP",send_num[item][index]);',
              '      TEST_NUM++; TEST_NO(TEST_NUM); DATALOG_MSG=snd_st;', '      JUDGE_PAT(SX:snd_st,SX:snd_sp);','    }',
              '    switch(item)','    {']
    for (ir,cl,vr),indices in groups_by_force.items():
        lines += ['      '+' '.join(f'case {i}:' for i in indices),f'        FORCE_V_MLDPS({loop.rail},{loop.power_profile},@{vr},@{ir},{cl},NORM,ON,2mS);','        break;']
    settings=cases[0].settings
    lines += ['    }','    WAIT(case_wait[item]);',f'    MEAS_I_MLDPS({loop.rail},{settings.settle},{settings.samples},AVE,{settings.interval});',
              '    SOCKET_INC(FRZ_OFF)','    {',f'      Imeas[SOCKET]=RESULT_MLDPS_EX(SOCKET,{loop.rail});','    }',
              '    JUDGE_VARIABLE_MS(Imeas,low_limit[item],high_limit[item],item_name[item]);','    POWER_OFF();','  }','}',
              '']
    helper_source='\n'.join(lines)+'\n'
    lines=[f'{name}()','{']
    for side,sites in groups:
        site_text='|\n    '.join('|'.join('S'+str(s) for s in sites[i:i+16]) for i in range(0,len(sites),16))
        lines += [f'  // PIN DEC {side}: complete all cases within this group.',f'  SOCKET_SET({site_text},FRZ_OFF)','  {',f'    {helper}();','  }']
    lines+=['}']
    return FirmwareBodyRender('\n'.join(lines)+'\n',tuple(resources),(),((helper,helper_source),))
