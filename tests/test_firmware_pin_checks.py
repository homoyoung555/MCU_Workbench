import unittest
from types import SimpleNamespace
from unittest.mock import patch
import pandas as pd

from program_gen.core.firmware_test import KeilPhase
from program_gen.core.run_sequence import LevelSequenceAction
from program_gen.core.firmware_judge import DigitalCompareJudgePlan
from program_gen.diagnostics import WorkbookProvenance
from program_gen.firmware_pin_checks import check_firmware_target_pins


class FirmwarePinCheckTests(unittest.TestCase):
    def check(self, *, digital_pins=('PA13', 'PA11'), declared_production=('PA11',), production_kind='io'):
        version = pd.DataFrame([{'CP num': 'CP2', 'tester': 'chroma'}])
        workbook = SimpleNamespace(dataframe=lambda _: version, identity='test', source_sha256='hash')
        provenance = WorkbookProvenance('FLOW', 'row 148', 'test', 'hash')
        phase = KeilPhase(146, 'SRAM', provenance, 'VCC_MAX', (),
                          (LevelSequenceAction('PA13', 'HL', 5000000),),
                          DigitalCompareJudgePlan(digital_pins, tuple('H' for _ in digital_pins), '/', 'SRAM', provenance))
        plan = SimpleNamespace(cp='CP2', item='SRAM_CKBB_Test', phases=(phase,))
        def facts(_, target):
            names = ('PA13', 'PA11') if target.variant == 'lab' else declared_production
            return SimpleNamespace(pins=tuple(SimpleNamespace(name=n, kind=production_kind if target.variant=='production' else 'io') for n in names))
        with patch('program_gen.firmware_pin_checks.compile_pin_map_facts', side_effect=facts):
            return check_firmware_target_pins(workbook, {146: plan})

    def test_missing_pin_identifies_both_step_and_judge_before_rendering(self):
        findings = self.check()
        self.assertEqual({d.provenance.coordinate for d in findings}, {'L148', 'Q148'})
        self.assertTrue(all('量产' in d.message and 'PA13' in d.message and 'CP2' in d.message for d in findings))
        self.assertTrue(all(d.severity == 'WARN' for d in findings))

    def test_changed_judge_does_not_hide_unchanged_step(self):
        findings = self.check(digital_pins=('PA11',))
        self.assertEqual([d.provenance.coordinate for d in findings], ['L148'])

    def test_fully_declared_targets_do_not_warn(self):
        self.assertEqual(self.check(declared_production=('PA13', 'PA11')), [])

    def test_declared_power_pin_cannot_be_used_as_digital_io(self):
        findings = self.check(declared_production=('PA13', 'PA11'), production_kind='pwr')
        self.assertTrue(findings)
        self.assertTrue(all(d.code == 'PF.TARGET.PIN_KIND_INVALID' for d in findings))
