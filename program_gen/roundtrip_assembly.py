"""One render-plan boundary for customization reconciliation and provenance."""
from dataclasses import asdict
import json

from program_gen.core.chroma_source import functions, test_names
from program_gen.core.debug_roundtrip import apply_profile
from program_gen.render_plan import ArtifactPlan, RenderPlan


def assemble_roundtrip(plan, compilation, profile=None, *, facts=None):
    if plan.target.platform != 'chroma':
        if profile is not None:
            raise ValueError('回导配置只适用于 Chroma，不能自动应用到 S100')
        return plan
    source = next(a for a in plan.artifacts if a.relative_path.endswith('.pln'))
    text = source.content.decode('gb18030').replace('\r', '')
    tests = test_names(text)
    scope = compilation.for_cp(plan.target.cp)
    definitions = {d.render_name: d for d in scope.canonical_schedule.definitions}
    snapshot = {
        'schema': 'mcu.roundtrip-baseline/1', 'target': asdict(plan.target),
        'compilationIdentity': compilation.identity, 'customProfileId': profile.get('id') if profile else None,
        'functions': {name: {'kind': 'test' if name in tests else 'helper',
                             'sourceRows': list(definitions[name].source_rows) if name in definitions else []}
                      for name in functions(text)},
        'artifacts': {a.relative_path: a.sha256 for a in plan.artifacts},
        'validation': {'generated': True, 'compiled': False, 'hardware': False},
    }
    if facts is not None:
        snapshot['configuration'] = {name: getattr(facts, name) for name in
                                     ('site_count', 'clk_pin', 'swd_pin', 'nrst_pin', 'page_bytes', 'program_version_token')}
        snapshot['configuration']['storageLayout'] = [
            [r.page, r.register, r.page_row_index, r.real_half, r.complement_half,
             [(f.name, f.width, f.lsb) for f in r.storage_fields]]
            for r in compilation.plan.catalogs.addr_map.registers if r.applies_to(plan.target.cp)
        ]
    metadata = ArtifactPlan('roundtrip-baseline.json', json.dumps(snapshot, ensure_ascii=False, indent=2).encode(),
                            'METADATA', ('roundtrip-baseline',))
    normal = RenderPlan.from_artifacts(plan.target, (*plan.artifacts, metadata))
    return apply_profile(normal, profile) if profile is not None else normal
