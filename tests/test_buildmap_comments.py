"""Workbook multiline descriptions must never become executable source."""
import unittest
from program_gen.core.flash_window import BuildMapPlan, BuildMapRegisterPlan, BuildMapTerm
from program_gen.platforms.chroma.flash_window_adapter import adapt_build_map as chroma
from program_gen.platforms.s100.flash_window_adapter import adapt_build_map as s100


class BuildMapCommentTests(unittest.TestCase):
    def test_every_description_line_is_commented_on_both_platforms(self):
        for render in (chroma, s100):
            for separator in ('\n', '\r\n', '\r', '\u2028'):
                with self.subTest(platform=render.__module__, separator=repr(separator)):
                    description=separator.join(['field one', 'field two', '', 'field three'])
                    reg=BuildMapRegisterPlan('trim0','trimcr',description,0,0,(BuildMapTerm(0,value=1),),())
                    source='\n'.join(render(BuildMapPlan('CP1',(reg,))).statements)
                    for line in source.splitlines():
                        if 'field ' in line: self.assertTrue(line.strip().startswith('//'), line)
                    self.assertIn('REG_TRIMCR[',source)


if __name__=='__main__':unittest.main()
