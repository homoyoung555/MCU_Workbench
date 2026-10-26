"""Local checks must use the draft and never grant whole-workbook approval."""
from io import BytesIO
import unittest
from openpyxl import Workbook
from program_gen.workbook import WorkbookReader
from gui.cell_check import check_mapping_cell, check_cell
from gui.workbook_editor import WorkbookEditor
from types import SimpleNamespace
from unittest.mock import patch


def workbook(config='FIELD(0,4)', addr='0000001', field='FIELD[3:0]', raw=False):
    book = Workbook(); book.remove(book.active)
    ws = book.create_sheet('FB MAP')
    ws.append(['addr', 'register', 3, 2, 1, 0])
    ws.append([1, 'REG', field]); ws.merge_cells('C2:F2')
    ws = book.create_sheet('FLASH_EPR')
    ws.append(['addr', 'configs']); ws.append([addr, config])
    ws = book.create_sheet('pattern')
    ws.append(['addr', 'description']); ws.append([addr, 'FIELD=0000'])
    ws = book.create_sheet('FLOW'); ws.append(['step']); ws.append(['PA1(1)'])
    stream = BytesIO(); book.save(stream)
    if raw: return stream.getvalue()
    return WorkbookReader(byte_loader=lambda _: stream.getvalue()).read('cell.xlsx')


class CellCheckTests(unittest.TestCase):
    def test_match_reports_evidence_and_location(self):
        result = check_mapping_cell(workbook(), 'FLASH_EPR', 'B2')
        self.assertEqual(result['status'], 'passed')
        self.assertTrue(any('bit[3:0]' in e['message'] for e in result['evidence']))
        self.assertTrue(any(e.get('coordinate') == 'C2' for e in result['evidence']))

    def test_manual_mismatch_is_warning(self):
        result = check_mapping_cell(workbook('FIELD(0,3)'), 'FLASH_EPR', 'B2')
        self.assertEqual(result['status'], 'warning')

    def test_missing_field_is_not_pass(self):
        result = check_mapping_cell(workbook('UNKNOWN'), 'FLASH_EPR', 'B2')
        self.assertNotEqual(result['status'], 'passed')

    def test_malformed_expression_is_not_silently_skipped(self):
        result = check_mapping_cell(workbook('FIELD(bad)'), 'FLASH_EPR', 'B2')
        self.assertEqual(result['status'], 'error')

    def test_bad_address_is_error(self):
        self.assertEqual(check_mapping_cell(workbook(addr='/'), 'FLASH_EPR', 'A2')['status'], 'error')

    def test_pattern_uses_same_mapping(self):
        self.assertEqual(check_mapping_cell(workbook(), 'pattern', 'B2')['status'], 'passed')

    def test_unrelated_cell_is_unsupported(self):
        self.assertEqual(check_mapping_cell(workbook(), 'FB MAP', 'C2')['status'], 'unsupported')

    def test_header_is_unsupported_and_bad_coordinate_rejected(self):
        self.assertEqual(check_mapping_cell(workbook(), 'FLASH_EPR', 'B1')['status'], 'unsupported')
        with self.assertRaises(ValueError): check_mapping_cell(workbook(), 'FLASH_EPR', 'B999')

    def test_endpoint_logic_uses_draft_without_granting_approval(self):
        raw = workbook(raw=True)
        editor = WorkbookEditor(raw, 'cell.xlsx')
        session = SimpleNamespace(editor=editor, checked={'id': 'prior-check'})
        payload = dict(baseSha256=editor.sha256, sheet='FLASH_EPR', cell='B2',
                       changes=[dict(sheet='FLASH_EPR', cell='B2', old='FIELD(0,4)', value='FIELD(0,3)')])
        self.assertEqual(check_cell(session, payload)['status'], 'warning')
        self.assertEqual(session.checked, {'id': 'prior-check'})
        self.assertEqual(editor.raw, raw)

    def test_stale_base_is_rejected(self):
        editor = WorkbookEditor(workbook(raw=True), 'cell.xlsx')
        with self.assertRaises(ValueError):
            check_cell(SimpleNamespace(editor=editor), dict(baseSha256='wrong', changes=[], sheet='FLASH_EPR', cell='B2'))

    def test_empty_fb_map_does_not_pass(self):
        self.assertEqual(check_mapping_cell(workbook(field=''), 'FLASH_EPR', 'B2')['status'], 'incomplete')

    def test_flow_dependency_failure_is_incomplete(self):
        editor = WorkbookEditor(workbook(raw=True), 'cell.xlsx')
        compiled = SimpleNamespace(is_valid=False, diagnostics=SimpleNamespace(errors=[]))
        with patch('program_gen.compiler.ProductCompiler.compile', return_value=compiled):
            out = check_cell(SimpleNamespace(editor=editor), dict(baseSha256=editor.sha256, changes=[], sheet='FLOW', cell='A2'))
        self.assertEqual(out['status'], 'incomplete')

    def test_flow_native_pin_failure_is_reported(self):
        editor = WorkbookEditor(workbook(raw=True), 'cell.xlsx')
        with patch('program_gen.compiler.ProductCompiler.compile', return_value=SimpleNamespace(is_valid=True)), patch('gui.item_preview.render_item_preview', side_effect=ValueError('PIN_UNDECLARED: PA13')):
            out = check_cell(SimpleNamespace(editor=editor), dict(baseSha256=editor.sha256, changes=[], sheet='FLOW', cell='A2'))
        self.assertEqual(out['status'], 'error')
        self.assertIn('PA13', out['message'])

    def test_flow_external_resource_is_warning(self):
        editor = WorkbookEditor(workbook(raw=True), 'cell.xlsx')
        links = [dict(flowRow=2, patterns=[], resourceSlots=[dict(status='referenced')])]
        with patch('program_gen.compiler.ProductCompiler.compile', return_value=SimpleNamespace(is_valid=True)), patch('gui.item_preview.render_item_preview', return_value=dict(valid=True)), patch('gui.links.pattern_links', return_value=links):
            out = check_cell(SimpleNamespace(editor=editor), dict(baseSha256=editor.sha256, changes=[], sheet='FLOW', cell='A2'))
        self.assertEqual(out['status'], 'warning')


if __name__ == '__main__': unittest.main()
