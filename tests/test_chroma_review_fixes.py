import re
import unittest
from types import SimpleNamespace as NS
from program_gen.platforms.chroma.verify_module_adapter import adapt_judge
from program_gen.core.verify_modules import JudgePlan, JudgeMeasurementPlan, JudgeMeasurementKind
from program_gen.system_tests.function_blocks import render_system_read_body


class ReviewFixTests(unittest.TestCase):
    def test_final_judge_current_range_contains_both_limits(self):
        for low,high,unit,expected in [(-4.7,-4.3,'uA','@20uA'),(9.4,10.6,'uA','@20uA'),(-500,100,'nA','@2uA'),(-3,2,'mA','@32mA')]:
            with self.subTest(low=low,high=high):
                fact=JudgeMeasurementPlan(JudgeMeasurementKind.CURRENT,'TP','0.7V',low,high,unit,'','50uS','test')
                text='\n'.join(adapt_judge(JudgePlan('test',fact)).statements)
                self.assertIn(expected,text)

    def test_voltage_judge_range_follows_forced_current(self):
        fact=JudgeMeasurementPlan(JudgeMeasurementKind.VOLTAGE,'TP','-6mA',0,1,'V','','50uS','test')
        text='\n'.join(adapt_judge(JudgePlan('test',fact)).statements)
        self.assertIn('FORCE_I_PPMU(TP, -6mA, @32mA',text)

    def test_chroma_global_patterns_never_inside_site_loop(self):
        for kind in ('SYSTEM_OTP_READ','SYSTEM_NM_DATA_READ'):
            with self.subTest(kind=kind):
                spec=NS(typed_kind=kind,page_bytes=256,read_bit=64,ra_addresses=(1,2),swd_pin='PD9',page_count=4)
                text=render_system_read_body(spec,NS(platform='chroma'))
                stack=[];pending=False
                for line in text.splitlines():
                    if 'SOCKET_INC(' in line:pending=True
                    clean=re.sub(r'"(?:\\.|[^"\\])*"','""',line.split('//')[0])
                    if 'JUDGE_PAT(' in clean:self.assertNotIn(True,stack,line)
                    for ch in clean:
                        if ch=='{':stack.append(pending);pending=False
                        elif ch=='}' and stack:stack.pop()


if __name__=='__main__':unittest.main()
