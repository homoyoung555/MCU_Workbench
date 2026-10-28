"""System read resources must be compiled, never copied from another product."""
from dataclasses import replace
import re
import unittest

from program_gen.core.system_read import compile_system_read_pattern_plans
from program_gen.core.flash_compare_renderer import render_system_read_patterns
from tests.test_flash_compare_plan import RENDER_FACTS
from tests.test_flash_read_protocol import expanded
from program_gen.platform_program.pattern import GeneratedPatternProducer
from program_gen.render_plan import ResourceRequirement
from tests.workspace_paths import WORKSPACE_ROOT
from program_gen.workbook import WorkbookReader
from program_gen.core.flash_compare_product import compile_flash_compare_facts
from program_gen.core.addr_map import compile_addr_map_catalog
from program_gen.core.flash_label_plan import compile_flash_label_plan
from program_gen.core.flash_label_renderer import render_flash_label_plan


class SystemReadPatternTests(unittest.TestCase):
    def plans(self, shift=0, read_bits=64, ecc=0):
        hw = replace(RENDER_FACTS.hardware, registers=tuple(
            replace(r, addr_bits=f'{int(r.addr_bits, 2) + shift:07b}')
            for r in RENDER_FACTS.hardware.registers))
        facts = replace(RENDER_FACTS, hardware=hw, read_bits=read_bits, ecc_cycles=ecc)
        return compile_system_read_pattern_plans(facts, (0x17, 0x1D, 0x1E))

    def test_otp_uses_compiled_product_addresses_and_patchable_ra_window(self):
        for shift in (0, 1):
            for platform in ('chroma', 's100'):
                result = render_system_read_patterns(self.plans(shift), platform)
                text = next(a.content.decode() for a in result.artifacts if a.pattern_name == 'otp_read')
                addresses = re.findall(r'addr = 0b([01]{7})', text)
                self.assertEqual([int(a, 2) for a in addresses],
                    [x + shift for x in (0x20, 0x24, 0x33, 0x1E, 0x1F, 0x21, 0x23)])
                self.assertIn('data = 0x0800', text)
                if platform == 'chroma':
                    window = expanded(text.split('addr:', 1)[1], platform)[:8]
                    self.assertEqual(''.join(v[1] for v in window), '00010111')
                    self.assertEqual(expanded(text, platform).count('1K1'), 2048)
                else:
                    self.assertRegex(text, r'START2:.*1010;')
                    self.assertRegex(text, r'END2:.*1110;')
                    self.assertIn('START1:', text)
                    self.assertEqual(text.count('PTN_TRIG;'), 2048)

    def test_chroma_nm_capture_retains_counter_and_continuous_read_contract(self):
        result = render_system_read_patterns(self.plans(1), 'chroma')
        text = next(a.content.decode() for a in result.artifacts if a.pattern_name == 'nm_read')
        self.assertIn('SETX0 16383;', text)
        self.assertIn('SETX1 16383;', text)
        self.assertIn('JNZ0 LOOP0;', text)
        self.assertIn('JNZ1 LOOP1;', text)
        self.assertEqual(text.count('READ_MODE=1'), 2)
        self.assertNotIn('COMPARE_NUMBER=', text)
        self.assertNotIn('COMP_ECC=', text)
        self.assertEqual(text.count('Cmd[3:0]=1000'), 2)

    def test_s100_nm_exports_both_existing_page_spans(self):
        result = render_system_read_patterns(self.plans(1), 's100')
        for bank in (0, 1):
            text = next(a.content.decode() for a in result.artifacts
                        if a.pattern_name == f'fbist_capture_nm_bank{bank}')
            for label in ('START:', 'END1:', 'START2:', 'END2:', 'END:'):
                self.assertIn(label, text)
            self.assertEqual(text.count('RPT 64;'), 64)

    def test_read_width_and_ecc_are_product_facts(self):
        for width in (32, 64):
            result = render_system_read_patterns(self.plans(read_bits=width, ecc=2), 'chroma')
            text = next(a.content.decode() for a in result.artifacts if a.pattern_name == 'otp_read')
            self.assertEqual(text.count('// ECC read'), 2048 // width)
            self.assertEqual(expanded(text, 'chroma').count('1K1'), 2048)

    def test_generated_capture_resources_never_consult_old_seed(self):
        class ForbiddenSeed:
            def produce(self, requirement):
                raise AssertionError('system read reached seed fallback')
        for platform in ('chroma', 's100'):
            result = render_system_read_patterns(self.plans(1), platform)
            producer = GeneratedPatternProducer(result, fallback=ForbiddenSeed())
            for artifact in result.artifacts:
                produced = producer.produce(ResourceRequirement(
                    'pattern:' + artifact.pattern_name, artifact.relative_path, 'test'))
                self.assertEqual(produced.content, artifact.content)
                self.assertTrue(produced.source_identity.startswith('system-read:'))

    def test_pcd009_capture_vectors_match_the_existing_reference(self):
        for platform, directory, extension in (('chroma', 'Chroma', 'pat'), ('s100', 'S100', 'sd')):
            root = WORKSPACE_ROOT / 'golden/PCD009_V0.9' / directory
            if not root.is_dir():
                self.skipTest('external PCD009 reference not configured')
            plans = compile_system_read_pattern_plans(RENDER_FACTS, (0x19, 0x1D))
            result = render_system_read_patterns(plans, platform)
            for artifact in result.artifacts:
                with self.subTest(platform=platform, pattern=artifact.pattern_name):
                    reference = next(root.glob(f'**/{artifact.pattern_name}.{extension}'))
                    self.assertEqual(expanded(artifact.content.decode(), platform),
                                     expanded(reference.read_text(encoding='utf8'), platform))

    def test_pcd009_label_page_read_matches_complete_reference_after_initial_wait(self):
        master = WORKSPACE_ROOT / 'input/workbook/program_PCD009_V1.0.xlsx'
        if not master.is_file():
            self.skipTest('external PCD009 reference not configured')
        workbook = WorkbookReader().read(master)
        plan = compile_flash_label_plan(compile_addr_map_catalog(workbook.dataframe('ADDR_MAP')),
                                       compile_flash_compare_facts(workbook))
        root = WORKSPACE_ROOT / 'golden/PCD009_V0.9/Chroma'
        artifacts = render_flash_label_plan(plan, 'chroma').artifacts
        for name in ('fbist_page_read_trim0', 'fbist_page_read_cp1_id'):
            actual = expanded(next(a.content.decode() for a in artifacts if a.pattern_name == name), 'chroma')
            golden = expanded(next(root.glob(f'**/{name}.pat')).read_text(encoding='utf8'), 'chroma')
            self.assertEqual(actual[actual.index('110'):], golden[golden.index('110'):], name)


if __name__ == '__main__':
    unittest.main()
