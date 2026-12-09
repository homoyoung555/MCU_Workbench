import pytest
from program_gen.core.chroma_sd_bridge import convert

def test_capture_repeats_preserve_number_of_samples():
    src='HEADER PE5,PE3; SPM_PATTERN(P){START:*00*TS2; cap:*1K*RPT 16; *00*STOP;}'
    sd,facts=convert(src)
    assert sd.count('PTN_TRIG;')==16 and facts['captureBits']==16 and facts['cycles']==18

def test_getkey_start_field_is_separate_from_whole_pattern_start():
    src='HEADER PE5,PE3; SPM_PATTERN(P){*00*TS1; START:*11*; *11*; *00*STOP;}'
    sd,facts=convert(src,write_regions={'START':2})
    assert 'FIELD_START_st:11;' in sd and 'FIELD_START_sp:11;' in sd
    assert facts['writeRanges']['START']==('FIELD_START_st','FIELD_START_sp')

def test_unknown_timing_or_instruction_is_rejected():
    with pytest.raises(ValueError):convert('HEADER A; SPM_PATTERN(P){*0*TS3;*0*STOP;}')
    with pytest.raises(ValueError):convert('HEADER A; SPM_PATTERN(P){*0*; JUMP X; *0*STOP;}')

def test_confirmed_s100_swd50k_timing_is_defined():
    from types import SimpleNamespace
    from program_gen.platform_program.s100 import _tim
    text=_tim(SimpleNamespace(clk_pin='PE5',erase_time_ms=7,program_time_ms=1.5),('G1_3',))
    assert 'TS_50K' in text and '20000' in text

def test_getkey_adapter_calls_existing_api_and_registers_its_resources():
    from program_gen.platforms.s100.getkey_bridge import apply_getkey
    from program_gen.render_plan import TargetKey,ArtifactPlan,RenderPlan
    target=TargetKey('s100','CP3','lab','Demo')
    plan=RenderPlan.from_artifacts(target,(ArtifactPlan('Demo.prg',b'@@PLAN Download_Code\nCALL_MACRO POWER_ON(_C_VCC_TYP);\n@@END_PLAN','PROGRAM',('test',)),ArtifactPlan('Demo.prj',b'PATTERN_NAME = enter.sd;','PROGRAM',('test',))))
    updated=apply_getkey(plan,[('KEY',0x48000000,32)],'prog',{'KEY':('KEY_st','KEY_sp')},pin='PE3',enter='enter',apply_trim='settrim',erase='erase')
    text=updated.artifact('Demo.prg').content.decode()
    assert 'write_pat_temp_fixed(0x48000000)' in text and 'BIT_COUNT=32,SERIAL,MSB_LSB' in text
    assert text.index('@@MACRO GETKEY_INITIALIZE')<text.index('@@PLAN Download_Code')
    assert text.count('CALL_MACRO GETKEY_INITIALIZE();')==1
    assert b'prog.sd' in updated.artifact('Demo.prj').content and b'erase.sd' in updated.artifact('Demo.prj').content
