import re
import zipfile
from pathlib import Path
import pytest
from program_gen.core.sequence_reverse import reverse_firmware_function, SequenceReverseError

ZIP = Path(r"D:\Codex\MCU\TEMP\PY32F430_CP1_NEW\最终回导交付_20261029\Chroma_CP1_72Site_最终程序.zip")

@pytest.fixture
def actual():
    if not ZIP.exists():
        pytest.skip('delivery fixture unavailable')
    with zipfile.ZipFile(ZIP) as archive:
        return {n: archive.read(n) for n in archive.namelist()}

@pytest.mark.parametrize('name,count,tail', [('Flash_160M_Test',2,'PD10:1-PD10:26-PD10:1-W75'), ('Flash_Rww_Test',1,'PD10:1-PD10:27-W70'), ('Lsi_Iwdg_Test',1,'PD10:1-PD10:12-W50-PD10:165-W10')])
def test_actual_vectors(actual,name,count,tail):
    source = next(v.decode('gb18030') for n,v in actual.items() if n.endswith('.pln'))
    function = re.search(r'(?m)^'+name+r'\(\).*?^}',source,re.S).group()
    phases = reverse_firmware_function(function,actual)
    assert len(phases) == count
    assert phases[0]['step'] == 'PD10:LHLHL-5000000ns-'+tail
    assert phases[0]['compare_pins'] == ('PD10','PC1')
    assert phases[0]['compare_levels'] == 'HH'
    assert phases[0]['sub']

@pytest.mark.parametrize('statement', ['for(int i=0;i<3;i++){WAIT(1mS);}', 'if(flag){WAIT(1mS);}', 'DEBUG_BREAK();', 'UNKNOWN();'])
def test_reject_non_linear_or_unknown(statement):
    with pytest.raises(SequenceReverseError):
        reverse_firmware_function('Test(){POWER_ON(VCC_TYP);'+statement+'POWER_OFF();}',{})

def test_does_not_guess_waveform_from_name():
    files={'misleading.pat':b'HEADER PB7; SPM_PATTERN(TrigPin_hl_5ms){ *X*TS1; *1*RPT 3; *0*RPT 4; *X*STOP; }'}
    with pytest.raises(SequenceReverseError,match='unequal/unsupported'):
        reverse_firmware_function('Test(){POWER_ON(VCC_TYP);JUDGE_PAT(TrigPin_hl_5ms,__TrigPin_hl_5ms);POWER_OFF();}',files)


def test_generated_resources():
    from program_gen.core.run_sequence import LevelSequenceAction, SendCodeAction
    from program_gen.platforms.chroma.firmware_test_renderer import (
        generate_level_sequence_resource, generate_send_code_resource, action_pattern_span)
    level = LevelSequenceAction('PB7','LHLHL',5000000,True)
    send = SendCodeAction('PB7',165,True)
    resources = [generate_level_sequence_resource(level),generate_send_code_resource(send)]
    files = {r.relative_path:r.content for r in resources}
    files['compare.pat'] = b'HEADER PB7,PC1; SPM_PATTERN(Result){\nHH_ST:\n *XX*TS1; *HH*RPT 100;\nHH_SP:\n *XX*; }'
    calls = ''.join('JUDGE_PAT('+','.join(action_pattern_span(a))+');' for a in (level,send))
    phases=reverse_firmware_function('Test(){POWER_ON(VCC_TYP);'+calls+'DATALOG_MSG="Alias";JUDGE_PAT(Result:HH_ST,Result:HH_SP);POWER_OFF();}',files)
    assert phases[0]['step']=='PB7:LHLHL-5000000ns-PB7:165'
    assert phases[0]['sub']=='Alias'
