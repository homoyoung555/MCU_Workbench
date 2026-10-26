import re
import unittest
from unittest.mock import patch
import pandas as pd

from flow_recipe import compile_recipe_rows
from program_gen.core.adc_test import compile_adc_test_plans, AdcTestCompileError
from program_gen.flow_kinds import compile_flow_rows
from program_gen.platform_program.facts import compile_platform_program_facts
from program_gen.render_plan import TargetKey
from program_gen.workbook import WorkbookReader
from tests.workspace_paths import FORMAL_MASTER


class SharedAdcMappingTests(unittest.TestCase):
    def test_adc123_expands_to_three_adcs_and_keeps_duplicate_detection(self):
        from program_gen.core.adc_test import _iomux_pin_map
        frame = pd.DataFrame({'pin': ['PA00'], 'analog': ['ADC123_IN0']})
        mapping = _iomux_pin_map(frame, 190)
        self.assertEqual(set(mapping), {'ADC1', 'ADC2', 'ADC3'})
        for adc in mapping:
            self.assertEqual(mapping[adc], {0: 'PA0'})
        frame.loc[1] = ['PA01', 'ADC2_IN0']
        with self.assertRaisesRegex(AdcTestCompileError, 'ADC.IOMUX.CHANNEL_DUPLICATE'):
            _iomux_pin_map(frame, 190)

    def test_adc123_shared_pin_index_matches_native(self):
        import analog_sweep
        from openpyxl import Workbook
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'IOMUX'
        sheet.append(['pin', 'analog'])
        sheet.append([None, 'ADC'])
        sheet.append(['PA00', 'ADC123_IN0'])
        self.assertEqual(analog_sweep._adc_iomux_pin_index(workbook),
                         {(1, 0): 'PA00', (2, 0): 'PA00', (3, 0): 'PA00'})

    def test_legacy_platform_readers_expand_only_shared_owners(self):
        from openpyxl import Workbook
        from program_gen import state
        from program_gen.platforms.chroma.adc_writer import _adc_channels
        from program_gen.platforms.s100.adc_writer import _adc_channels_full
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'IOMUX'
        sheet.append(['pin', 'analog', None, None])
        sheet.append([None, 'ADC', 'ADC FORCE', 'ADC LIMIT'])
        sheet.append(['PA00', 'ADC123_IN0', 1.0, 16])
        sheet.append(['PA01', 'ADC12_IN1', 1.2, 16])
        original = state.wb
        try:
            state.wb = workbook
            with patch('program_gen.platforms.chroma.adc_writer._normalize_pin', side_effect=lambda pin: pin):
                for reader in (_adc_channels, _adc_channels_full):
                    for adc in (1, 2, 3):
                        channels = reader(adc, {'PA0', 'PA1'})
                        self.assertEqual([row[0] for row in channels],
                                         [0] if adc == 3 else [0, 1])
        finally:
            state.wb = original


class VariableAdcSlotsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workbook = WorkbookReader().read(FORMAL_MASTER)

    def compile(self, count, *, sram_count=None, missing=None, pin_count=None):
        w = self.workbook
        adc = w.dataframe('ADC').copy()
        column = next(c for c in adc.columns if str(c).lower() == 'chanel')
        channels = adc[column].astype(float)
        adc = adc[(channels < count) & (channels != missing)]
        iomux = w.dataframe('IOMUX').copy()
        column = next(c for c in iomux.columns if str(c).lower() == 'analog')
        def trim(value):
            return '/'.join(t for t in str(value).split('/')
                            if not (m := re.fullmatch(r'ADC(?:12|\d+)_IN(\d+)', t.strip(), re.I))
                            or int(m[1]) < (count if pin_count is None else pin_count))
        iomux[column] = iomux[column].map(trim)
        # Isolate the ADC slice from unrelated invalid recipes later in the master.
        flow = w.dataframe('FLOW').iloc[:197].copy()
        if sram_count is not None:
            flow.loc[[195, 196], 'mode'] = 'keil'
            flow.loc[[195, 196], 'Recipe'] = f'RUN_SEQUENCE-SRAM_CAPTURE(0X3000,{sram_count}x16@2)-ADC_JUDGE'
            flow.loc[[195, 196], 'step'] = 'PA0:HL-5ms-222-15'
        return compile_adc_test_plans(
            compile_flow_rows(flow, workbook_identity=w.identity, source_sha256=w.source_sha256),
            compile_recipe_rows(flow, w.dataframe('pattern')), flow, adc, iomux,
            w.dataframe('VERSION'))[195]

    def test_twelve_slots_compile_and_render_on_both_platforms(self):
        plan = self.compile(12)
        for phase in plan.phases:
            self.assertEqual(phase.capture.slot_count, 12)
            self.assertEqual(tuple(s.channel for s in phase.slots), tuple(range(12)))
        from program_gen.platforms.chroma.adc_test_renderer import render_adc_test as chroma
        from program_gen.platforms.s100.adc_test_renderer import render_adc_test as s100
        for platform, renderer in [('chroma', chroma), ('s100', s100)]:
            facts = compile_platform_program_facts(self.workbook, TargetKey(platform, 'CP3', 'lab', 'ADC_TEST'))
            content = renderer(plan, 'Adc_Test', 9, facts).content
            self.assertIn('[MAX_SITE][12]', content)
            if platform == 'chroma':
                self.assertIn('PA13, 0, 191, temp_cap_data', content)
            else:
                self.assertIn('LOGIC_DAQ_DATA_READ(DATA_COUNT=192)', content)

    def test_original_twenty_two_slots_unchanged(self):
        self.assertEqual(self.compile(22).phases[0].capture.slot_count, 22)

    def test_twelve_slot_sram_layout(self):
        self.assertEqual(self.compile(12, sram_count=12).phases[0].sram_capture.layout.count, 12)

    def test_wrong_sram_layout_rejected(self):
        with self.assertRaisesRegex(AdcTestCompileError, 'ADC.SRAM_CAPTURE.LAYOUT_MISMATCH'):
            self.compile(12, sram_count=22)

    def test_channel_gap_rejected(self):
        with self.assertRaisesRegex(AdcTestCompileError, 'ADC.SLOTS.NOT_CONTIGUOUS'):
            self.compile(12, missing=7)

    def test_missing_iomux_rejected(self):
        with self.assertRaisesRegex(AdcTestCompileError, 'ADC.IOMUX.NOT_CONTIGUOUS'):
            self.compile(12, pin_count=11)
