import json
import unittest
from program_gen.render_plan import ArtifactPlan, RenderPlan, TargetKey
from program_gen.platform_program.chroma_pattern_names import shorten_pattern_names


class PatternNameTests(unittest.TestCase):
    def test_names_and_all_resource_references_are_consistent(self):
        old='PCD102_SWD_FREQ_HSI_16M_M1_D128'
        pattern=f'SPM_PATTERN({old}) {{\r\n *101*STOP;\r\n}}'.encode()
        main=f'JUDGE_PAT({old},__{old}); WRITE_PAT_MEM(SOCKET,PE3,{old}:start,,"1");\nDATALOG_MSG="{old}";'.encode()
        plan=RenderPlan.from_artifacts(TargetKey('chroma','CP3','production','P'),(
            ArtifactPlan('pat/'+old+'.pat',pattern,'resource',('owner',)),ArtifactPlan('P.pln',main,'program',('owner',))))
        result=shorten_pattern_names(plan)
        mapping=json.loads(result.artifact('pattern_name_map.json').content);new=mapping[old]
        self.assertLessEqual(len(new),24)
        self.assertIn(f'SPM_PATTERN({new})'.encode(),result.artifact('pat/'+new+'.pat').content)
        self.assertIn(f'JUDGE_PAT({new},__{new})'.encode(),result.artifact('P.pln').content)
        self.assertIn((new+':start').encode(),result.artifact('P.pln').content)
        self.assertIn(f'DATALOG_MSG="{old}"'.encode(),result.artifact('P.pln').content)
        self.assertEqual(result.artifact('pat/'+new+'.pat').content.split(b'{',1)[1],pattern.split(b'{',1)[1])
        self.assertEqual(result,shorten_pattern_names(plan))

    def test_s100_is_unchanged(self):
        plan=RenderPlan.from_artifacts(TargetKey('s100','CP3','lab','P'),())
        self.assertIs(shorten_pattern_names(plan),plan)
