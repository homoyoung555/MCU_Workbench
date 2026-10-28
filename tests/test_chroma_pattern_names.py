import json
import unittest
from program_gen.render_plan import ArtifactPlan, RenderPlan, TargetKey
from program_gen.platform_program.chroma_pattern_names import shorten_pattern_names


class PatternNameTests(unittest.TestCase):
    def test_names_and_all_resource_references_are_consistent(self):
        old='PCD102_SWD_FREQ_HSI_16M_MODE1_DIV128'
        pattern=f'SPM_PATTERN({old}) {{\r\n *101*STOP;\r\n}}'.encode()
        main=f'JUDGE_PAT({old},__{old}); WRITE_PAT_MEM(SOCKET,PE3,{old}:start,,"1");\nDATALOG_MSG="{old}";'.encode()
        plan=RenderPlan.from_artifacts(TargetKey('chroma','CP3','production','P'),(
            ArtifactPlan('pat/'+old+'.pat',pattern,'resource',('owner',)),ArtifactPlan('P.pln',main,'program',('owner',))))
        result=shorten_pattern_names(plan)
        mapping=json.loads(result.artifact('pattern_name_map.json').content);new=mapping[old]
        self.assertLessEqual(len(new),32)
        self.assertIn(f'SPM_PATTERN({new})'.encode(),result.artifact('pat/'+new+'.pat').content)
        self.assertIn(f'JUDGE_PAT({new},__{new})'.encode(),result.artifact('P.pln').content)
        self.assertIn((new+':start').encode(),result.artifact('P.pln').content)
        self.assertIn(f'DATALOG_MSG="{old}"'.encode(),result.artifact('P.pln').content)
        self.assertEqual(result.artifact('pat/'+new+'.pat').content.split(b'{',1)[1],pattern.split(b'{',1)[1])
        self.assertEqual(result,shorten_pattern_names(plan))


    def test_fixed_names_up_to_32_characters_are_preserved(self):
        names=('fbist_erase_main_1st_page','enter_vref0p8_default_verify',
            'A'*31,'B'*32)
        plan=RenderPlan.from_artifacts(TargetKey('chroma','CP1','production','P'),tuple(
            ArtifactPlan('pat/'+name+'.pat',f'SPM_PATTERN({name}) {{}}'.encode(),'resource',('owner',))
            for name in names))
        self.assertIs(shorten_pattern_names(plan),plan)

    def test_overlong_names_use_readable_aliases_without_hash_suffixes(self):
        names=('PCD102_SWD_FREQ_HSI_16M_MODE1_DIV128',
            'PCD102_SWD_FREQ_HSI_16M_MODE1_DIV256')
        plan=RenderPlan.from_artifacts(TargetKey('chroma','CP3','production','P'),tuple(
            ArtifactPlan('pat/'+name+'.pat',f'SPM_PATTERN({name}) {{}}'.encode(),'resource',('owner',))
            for name in names))
        result=shorten_pattern_names(plan)
        mapping=json.loads(result.artifact('pattern_name_map.json').content)
        self.assertEqual(len(set(mapping.values())),2)
        for new in mapping.values():
            self.assertLessEqual(len(new),32)
            self.assertIn('HSI_16M',new)
            self.assertNotRegex(new,r'_[0-9a-f]{8}$')


    def test_readable_alias_collision_keeps_existing_name_and_allocates_a_number(self):
        old='PCD102_SWD_FREQ_HSI_16M_MODE1_DIV128'
        short='PCD102_SWD_F_HSI_16M_M1_DIV128'
        plan=RenderPlan.from_artifacts(TargetKey('chroma','CP3','production','P'),tuple(
            ArtifactPlan('pat/'+name+'.pat',f'SPM_PATTERN({name}) {{}}'.encode(),'resource',('owner',))
            for name in (old,short)))
        result=shorten_pattern_names(plan)
        self.assertEqual(result.artifact('pat/'+short+'.pat').content,plan.artifact('pat/'+short+'.pat').content)
        mapping=json.loads(result.artifact('pattern_name_map.json').content)
        self.assertTrue(mapping[old].endswith('_2'))
        self.assertLessEqual(len(mapping[old]),32)
        self.assertEqual(result,shorten_pattern_names(plan))

    def test_s100_is_unchanged(self):
        plan=RenderPlan.from_artifacts(TargetKey('s100','CP3','lab','P'),())
        self.assertIs(shorten_pattern_names(plan),plan)
