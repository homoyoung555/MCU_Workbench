"""Regressions from PCD102 CP1 machine compilation feedback."""
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from program_gen.platform_program.facts import _compile_pin_bindings, PinBinding, compile_pin_group_facts, _target_pin_groups
from program_gen.platform_program.pattern import WorkspacePatternProducer
from program_gen.pin_dec import PinMapGenerationPlan, generate_pin_dec
import pandas as pd


class ChromaRegressionTests(unittest.TestCase):
    def test_power_type_follows_connection_not_letter_v(self):
        rows = pd.DataFrame([
            {'Trace':'596F0','E/C(Pad Name)':'VCC6','Site':1,'X [um]':1,'Y [um]':1},
            {'Trace':'1','E/C(Pad Name)':'VREFP','Site':1,'X [um]':1,'Y [um]':1},
            {'Trace':'320','E/C(Pad Name)':'VREFP','Site':2,'X [um]':1,'Y [um]':1},
            {'Trace':'597F0','E/C(Pad Name)':'VCC6','Site':2,'X [um]':1,'Y [um]':1},
        ])
        pins = _compile_pin_bindings('chroma', rows, 'PD7', 2)
        self.assertEqual({p.name:p.kind for p in pins}, {'VCC6':'pwr','VREFP':'io'})

    def test_site_columns_and_kp_align(self):
        pins = (PinBinding('VCC6','pwr',2,('596','597')),PinBinding('VREFP','io',3,('1','320')))
        plan=PinMapGenerationPlan('chroma','CP1',2,pins,compile_pin_group_facts('chroma',pins),('2501','2502'))
        rows=[r for r in generate_pin_dec(plan).decode().splitlines() if '=' in r and not r.strip().startswith('//') and r.count('=')==3]
        self.assertEqual(len({tuple(i for i,c in enumerate(r) if c=='=') for r in rows}),1)
        self.assertEqual(len({r.index(':') for r in rows}),1)

    def test_dc_groups_follow_target_cp(self):
        pins=tuple(PinBinding('PA'+str(i),'io',i+2,('1',)) for i in range(4))
        groups=compile_pin_group_facts('chroma',pins)
        operations=[NS(cp='CP3',typed_kind='DC_PARAMETRIC_TEST')]
        self.assertFalse(_target_pin_groups(groups,operations,'CP1').dc_groups)
        self.assertFalse(_target_pin_groups(groups,operations,'CP2').leakage_odd)
        self.assertTrue(_target_pin_groups(groups,operations,'CP3').dc_groups)

    def test_shared_transport_rebinds_both_clock_and_swd(self):
        facts=NS(platform='chroma',clk_pin='PD8',swd_pin='PD9')
        producer=WorkspacePatternProducer(Path('.'),_facts=facts)
        for clock in ('PA14','PA11','PD8'):
            with self.subTest(clock=clock):
                data=f'HEADER\r\n\r\n{clock}, PA13, NRST;\r\nSPM_PATTERN(x) {{\r\n *011*STOP;\r\n}}'.encode()
                out,tag=producer._project_chroma_clock_header(data)
                self.assertIn(b'PD8, PD9, NRST;',out)
                self.assertEqual(out.split(b'SPM_PATTERN')[1],data.split(b'SPM_PATTERN')[1])

    def test_single_pin_pattern_is_not_rewritten(self):
        producer=WorkspacePatternProducer(Path('.'),_facts=NS(platform='chroma',clk_pin='PD8',swd_pin='PD9'))
        data=b'HEADER\r\nPA0;\r\nSPM_PATTERN(x) { *1*STOP; }'
        self.assertEqual(producer._project_chroma_clock_header(data)[0],data)


if __name__ == '__main__': unittest.main()
