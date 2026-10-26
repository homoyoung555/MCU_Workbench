import unittest
import pandas as pd
from program_gen.platform_program.facts import PinBinding, _dac_group


class DacGroupNameTests(unittest.TestCase):
    def test_numbered_dac_names_and_existing_names_are_supported(self):
        pin = PinBinding('PC0', 'io', 1, ('1',))
        for name in ('DAC_OUT', 'DAC_OUT1', 'DAC_OUT2', 'DAC1_OUT',
                     'DAC2_OUT', 'DAC1_OUT2', 'dac2_out1'):
            with self.subTest(name=name):
                frame = pd.DataFrame({'pin': [None, 'PC00'], 'analog': ['DAC', name]})
                self.assertEqual(_dac_group(frame, (pin,)), (pin,))

    def test_nonmatching_names_and_unbonded_pins_are_excluded(self):
        pin = PinBinding('PC0', 'io', 1, ('1',))
        for name in ('DAC1OUT', 'XDAC1_OUT', 'DAC1_OUTX'):
            frame = pd.DataFrame({'pin': [None, 'PC00'], 'analog': ['DAC', name]})
            self.assertEqual(_dac_group(frame, (pin,)), ())
        frame = pd.DataFrame({'pin': [None, 'PC01'], 'analog': ['DAC', 'DAC2_OUT']})
        self.assertEqual(_dac_group(frame, (pin,)), ())
