import unittest

from program_gen.compiler import ProductCompiler
from program_gen.workbook import WorkbookReader
from tests.workspace_paths import WORKSPACE_ROOT


class DefaultRecipeWarningTests(unittest.TestCase):
    def test_pcd102_defaults_do_not_warn_about_migration(self):
        master = WORKSPACE_ROOT / 'input/workbook/program_PCD102_V0.1_draft_draft_draft.xlsx'
        if not master.exists():
            self.skipTest('PCD102 integration workbook not available')
        compilation = ProductCompiler().compile(WorkbookReader().read(master))
        self.assertTrue(compilation.is_valid)
        self.assertNotIn('PF.RECIPE.MIGRATION_INCOMPLETE',
                         [item.code for item in compilation.diagnostics.items])
        self.assertIn('PF.FBMAP.FIELD_MISSING',
                      [item.code for item in compilation.diagnostics.warnings])
        adc = next(d for cp in compilation.plan.cp_plans.values()
                   for d in cp.definitions if d.item == 'Adc_Test')
        self.assertEqual(adc.effective_recipe, ('SWD_CAPTURE', 'ADC_JUDGE'))
