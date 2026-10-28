"""Read framing must retain the machine reference's first/group/close clocks."""
from dataclasses import replace
import re
import unittest

from program_gen.core.flash_compare_plan import Operation, Scope, compile_flash_compare_plan
from program_gen.core.flash_compare_renderer import render_flash_compare_plan
from program_gen.core.flash_label_plan import (
    FlashLabelPageNames, FlashLabelPagePlan, FlashLabelWordPlan,
)
from program_gen.core.flash_label_renderer import _FlashLabelRenderer
from tests.test_flash_compare_plan import RENDER_FACTS, request


def expanded(text, platform):
    result = []
    for line in text.splitlines():
        code = line.split('//')[0]
        match = re.search(r'\*([01HLXK]{3})\*', code) if platform == 'chroma' else re.search(r'([01HLXK]{3})[01]?;', code)
        if match:
            rpt = re.search(r'RPT\s+(\d+)', code)
            result.extend([match[1]] * (int(rpt[1]) if rpt else 1))
    return result


class FlashReadProtocolTests(unittest.TestCase):
    def test_page_read_first_group_delimiters_ecc_and_close(self):
        for platform in ('chroma', 's100'):
            for ecc in (0, 2):
                facts = replace(RENDER_FACTS, ecc_cycles=ecc)
                plan = compile_flash_compare_plan(request(operation=Operation.READ), facts)
                text = render_flash_compare_plan(plan, platform).artifacts[0].content.decode()
                suffix = text.split('Cmd[3:0]=1000', 1)[1]
                vectors = expanded(suffix, platform)
                # The command comment is attached to its 111 RPT 2 line.
                vectors = vectors[vectors.index('1X1') + 1:]
                expected = []
                for group in range(32):
                    if group: expected += ['111', '1X1']
                    expected += ['1X1'] * ecc + ['1L1'] * 64
                expected += ['101', '011']
                self.assertEqual(vectors, expected, (platform, ecc))

    def test_label_read_capture_and_check_share_the_reference_frame(self):
        facts = RENDER_FACTS
        plan = compile_flash_compare_plan(request(operation=Operation.READ), facts)
        page = FlashLabelPagePlan('trim0', 0x1D,
            tuple(FlashLabelWordPlan(0, 'fixed') for _ in range(64)),
            FlashLabelPageNames('trim0', 'erase', 'program', 'read', 'capture'))
        for platform in ('chroma', 's100'):
            for role in ('read', 'capture', 'check'):
                text = _FlashLabelRenderer(plan, platform, facts.hardware, page, role, None).render()
                vectors = expanded(text.split('Cmd[3:0]=1000', 1)[1], platform)
                vectors = vectors[vectors.index('1X1') + 1:]
                self.assertNotEqual(vectors[0], '111', (platform, role))
                self.assertEqual(vectors[64:66], ['111', '1X1'], (platform, role))
                self.assertEqual(vectors[-2:], ['101', '011'], (platform, role))

    def test_register_comments_include_binary_hex_and_full_value(self):
        plan = compile_flash_compare_plan(request(operation=Operation.READ), RENDER_FACTS)
        for platform in ('chroma', 's100'):
            text = render_flash_compare_plan(plan, platform).artifacts[0].content.decode()
            self.assertIn('addr = 0b0100000 (0x20)', text)
            self.assertIn('data = 0x0005', text)

    def test_each_page_read_closes_before_the_next_pass(self):
        for operation in (Operation.READ, Operation.EPR):
            plan = compile_flash_compare_plan(request(operation=operation), RENDER_FACTS)
            plan = replace(plan, passes=(plan.passes[0], plan.passes[0]))
            text = render_flash_compare_plan(plan, 'chroma').artifacts[0].content.decode()
            suffix = expanded(text.split('Cmd[3:0]=1000', 1)[1], 'chroma')
            data = suffix[suffix.index('1X1') + 1:]
            self.assertEqual(data[2110:2112], ['101', '110'], operation)
            self.assertEqual(data[-2:], ['101', '011'], operation)


if __name__ == '__main__':
    unittest.main()
