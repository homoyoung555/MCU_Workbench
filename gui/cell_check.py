"""Read-only checks on one selected location and its required dependencies."""
from dataclasses import asdict
import re
from openpyxl.utils.cell import coordinate_to_tuple
import fb_map
from preflight.reader import MasterReader
from preflight.rules import _check_flash_epr_fb_map, _check_pattern_fb_map


def selection(workbook, sheet, cell):
    if not isinstance(cell, str) or not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]*', cell):
        raise ValueError('请选择有效单元格')
    if sheet not in workbook.sheetnames:
        raise ValueError('工作表不存在')
    row, col = coordinate_to_tuple(cell)
    ws = workbook[sheet]
    if row > ws.max_row or col > ws.max_column:
        raise ValueError('单元格超出当前草稿范围')
    return row, col, str(ws.cell(row=1, column=col).value or '').strip()


def result(sheet, cell, status='unsupported', message='此单元格暂未提供局部检查规则。'):
    return dict(sheet=sheet, cell=cell, status=status, message=message,
                diagnostics=[], evidence=[], scope='局部检查，不替代整本检查或生成验证')


def check_mapping_cell(workbook, sheet, cell):
    row, col, header = selection(workbook, sheet, cell)
    out = result(sheet, cell)
    field_header = {'FLASH_EPR': 'configs', 'pattern': 'description'}.get(sheet)
    if row < 2 or not field_header or header not in ('addr', field_header):
        return out
    out['scope'] = f'{sheet} 第 {row} 行地址、字段及 FB MAP 映射；不替代整本检查'
    reader = MasterReader(workbook)
    headers = reader.header_map(sheet)
    if not {'addr', field_header} <= headers.keys():
        out.update(status='incomplete', message='本表缺少地址或字段列，无法核对。')
        return out
    index = fb_map.build_index_from_workbook(workbook)
    if not index:
        out.update(status='incomplete', message='没有可用的 FB MAP，未完成映射检查。')
        return out
    text = str(workbook[sheet].cell(row=row, column=headers[field_header]).value or '').strip()
    parser = fb_map.parse_epr_configs if sheet == 'FLASH_EPR' else fb_map.parse_pattern_description
    parsed = parser(text)
    issues = []
    def issue(message, severity='ERROR'):
        issues.append(dict(severity=severity, message=message, provenance=dict(sheet=sheet, coordinate=cell)))
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or len(parsed) != len(lines):
        issue('字段表达式为空或有无法解析的行，请核对语法。')
    raw_addr = workbook[sheet].cell(row=row, column=headers['addr']).value
    if raw_addr is not None and str(raw_addr).strip() and not re.fullmatch('[01]{1,7}', str(raw_addr).strip()):
        issue('addr 应为 1～7 位二进制串，或留空由 FB MAP 推导。')
    # Reuse the same mapping rule as whole-workbook validation, restricted to this row.
    class RowReader:
        def __getattr__(self, name): return getattr(reader, name)
        def column_cells(self, name, header):
            return [c for c in reader.column_cells(name, header) if c.row == row]
    findings = []
    try:
        (_check_flash_epr_fb_map if sheet == 'FLASH_EPR' else _check_pattern_fb_map)(RowReader(), findings, index)
    except (ValueError, StopIteration) as exc:
        issue('映射无法唯一解析：' + str(exc))
    for f in findings:
        issues.append(dict(severity=f.severity, message=f.message,
                           provenance=dict(sheet=f.sheet, coordinate=f.coord)))
    for name, start, end in parsed:
        hits = index.get(fb_map.normalize_field_name(name), [])
        for addr, hi, lo, register in hits:
            out['evidence'].append(dict(message=f'{name} → {register}，addr={addr:07b}，bit[{hi}:{lo}]',
                                        sheet='FB MAP', coordinate=_field_location(workbook, name, addr)))
        if sheet == 'FLASH_EPR' and start is not None and (start < 0 or end < 1 or start + end > 16):
            issue(f'{name} 的 offset/width 超出 16 位寄存器范围。')
    out['diagnostics'] = issues
    out.update(status='error' if any(d['severity'] == 'ERROR' for d in issues) else 'warning' if issues else 'passed',
               message='发现映射问题，详见下方。' if issues else '本行地址和字段位段与 FB MAP 核对通过。')
    return out


def _field_location(workbook, name, address):
    ws = workbook['FB MAP']
    wanted = fb_map.normalize_field_name(name)
    current_addr = None
    for row in ws.iter_rows(min_row=2):
        if row[0].value is not None: current_addr = int(str(row[0].value).strip())
        if current_addr != address: continue
        for c in row[2:]:
            if c.value is not None and any(fb_map.normalize_field_name(p) == wanted for p in str(c.value).split(',')):
                return c.coordinate
    return ''


def check_cell(session, payload):
    editor = session.editor
    if editor is None: raise ValueError('请先载入 Excel')
    sheet, cell = payload.get('sheet'), payload.get('cell')
    editor.ensure_source_current()
    raw = editor.apply(payload.get('baseSha256'), payload.get('changes'), payload.get('appendRows', []),
                       payload.get('flowOrder', []), payload.get('trimStorageMappings'),
                       payload.get('verifyStorageMappings'), payload.get('patternEdits'), payload.get('patternLinks'))
    from program_gen.workbook import WorkbookReader
    workbook = WorkbookReader(byte_loader=lambda _: raw).read('cell-check.xlsx')
    if payload.get('patternSelection') is not None:
        from gui.pattern_editor import pattern_items
        from gui.workbook_editor import WorkbookEditor
        selected = payload['patternSelection']
        if not isinstance(selected, dict) or type(selected.get('group')) is not int or type(selected.get('step')) is not int or min(selected['group'], selected['step']) < 0:
            raise ValueError('Pattern 写入位置无效')
        try:
            item = next(i for i in pattern_items(WorkbookEditor(raw, editor.name)) if i['item'] == selected.get('item'))
            cell = 'C' + str(item['groups'][selected['group']]['steps'][selected['step']]['sourceRow'])
            sheet = 'pattern'
        except (StopIteration, IndexError):
            raise ValueError('Pattern 写入已变动，请重新选择') from None
    row, col, header = selection(workbook, sheet, cell)
    if sheet != 'FLOW':
        out = check_mapping_cell(workbook, sheet, cell)
    else:
        out = result(sheet, cell)
        if row >= 2 and any(t in header.casefold() for t in ('pin', 'step', 'recipe', 'pattern', 'fv/fi')):
            platform, variant = payload.get('platform', 'chroma'), payload.get('variant', 'lab')
            if platform not in ('chroma', 's100') or variant not in ('lab', 'production'):
                raise ValueError('请选择有效平台与版本')
            out['scope'] = f'FLOW 第 {row} 行所属测试项 · {platform}/{variant} · 管脚与引用；不替代整本检查'
            from program_gen.compiler import ProductCompiler
            compiled = ProductCompiler().compile(workbook)
            if not compiled.is_valid:
                out.update(status='incomplete', message='当前草稿存在编译前校验错误，无法完成本项关联检查。')
                out['diagnostics'] = [asdict(d) for d in compiled.diagnostics.errors]
            else:
                from gui.item_preview import render_item_preview
                try:
                    preview = render_item_preview(workbook, compiled, row, platform, variant)
                    out.update(status='passed', message='当前测试项管脚与代码引用解析通过；外部 Pattern 实体及占位内容仍需生成验证。')
                    out['evidence'].append(dict(message=f"测试项：{preview.get('item', '')}；目标：{preview.get('target', '')}"))
                    from gui.links import pattern_links
                    from gui.workbook_editor import WorkbookEditor
                    links = pattern_links(compiled, WorkbookEditor(raw, editor.name), workbook.dataframe('FLOW'), workbook)
                    for link in links:
                        if link.get('flowRow') != row: continue
                        for p in link.get('patterns', []):
                            out['evidence'].append(dict(message='Pattern：' + str(p.get('name', ''))))
                            out['evidence'].extend(dict(message='关联配置', **loc) for loc in p.get('locations', []))
                        if link.get('unexpanded') or any(s.get('status') != 'generated' for s in link.get('resourceSlots', [])):
                            out.update(status='warning', message='本项管脚与代码引用已解析；存在外部或占位资源，尚未验证 Pattern 实体及内容，需继续生成验证。')
                    # A successful local check explicitly excludes resource-content readiness.
                except (ValueError, KeyError) as exc:
                    out.update(status='error', message=str(exc))
    editor.ensure_source_current()
    if session.editor is not editor: raise ValueError('母本已重新载入，请重新检查')
    return out
