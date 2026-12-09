"""Add only optional columns already understood by the compiler, preserving ZIP parts."""
from io import BytesIO
import re
from zipfile import ZipFile
from openpyxl.utils.cell import get_column_letter
from gui.workbook_editor import WorkbookEditor, _patch_sheet


def add_columns(raw, columns):
    if not columns:return raw
    editor=WorkbookEditor(raw,'reverse.xlsx');updates={}
    for entry in columns:
        from program_gen.core.current_cases import CASE_COLUMNS
        if set(entry)!={'sheet','label'} or (entry['sheet'],entry['label']) not in {('FLOW','cases'),('FREQ','output_hz')}|{('FLOW',c) for c in CASE_COLUMNS}:
            raise ValueError('未支持的回写列')
        info=editor.by_name[entry['sheet']]
        if any(c['label']==entry['label'] for c in info['columns']):raise ValueError('回写列已存在')
        if not any(c['editable'] for row in info['rows'][info['headerRows']:] for c in row):
            raise ValueError('只读工作表不能扩展列')
        path=editor.sheet_paths[entry['sheet']];values=updates.setdefault(path,{})
        col=get_column_letter(info['maxCol']+len(values)+1)
        values[col+str(info['headerRows'])]=('inlineStr',entry['label'])
    result=BytesIO()
    with ZipFile(BytesIO(raw)) as source,ZipFile(result,'w') as output:
        output.comment=source.comment
        for part in source.infolist():
            data=source.read(part)
            if part.filename in updates:
                values=updates[part.filename];xml=_patch_sheet(data.decode('utf-8-sig'),values)
                info=next(editor.by_name[n] for n,p in editor.sheet_paths.items() if p==part.filename)
                end=get_column_letter(info['maxCol']+len(values))+str(info['maxRow'])
                xml=re.sub(r'(<(?:[\w.-]+:)?dimension\b[^>]*\bref=["\'])[^"\']+(["\'])',lambda m:m[1]+'A1:'+end+m[2],xml,count=1)
                data=xml.encode('utf-8')
            output.writestr(part,data)
    return result.getvalue()
