import pytest

from program_gen.core.pattern_reverse import reverse_page_pattern


def pattern(value, mode="prog", comment="FFFF_FFFF", word=0):
    symbols = "01" if mode == "prog" else "LH"
    rows = [f"*1{symbols[(value >> bit) & 1]}1*;" for bit in range(31, -1, -1)]
    rows[0] += f" // ADDR_MAP trim0 Word[{word:02}] = 32'h{comment}, offset=0"
    return ("HEADER\nPD8, PD9, NRST;\nSPM_PATTERN(test) {\n" + "\n".join(rows) + "\n}\n").encode()


@pytest.mark.parametrize("mode", ["prog", "read"])
def test_actual_vectors_and_stale_comment(mode):
    result = reverse_page_pattern(pattern(0xFFFFFFFF, mode), pattern(0xFFFD0002, mode))
    assert len(result) == 1
    assert {k: result[0][k] for k in ("page", "word", "before", "after", "mask")} == {
        "page": "trim0", "word": 0, "before": 0xFFFFFFFF, "after": 0xFFFD0002,
        "mask": 0x2FFFD,
    }
    assert result[0]["comment"]["after_stale"] is True


def test_unchanged_and_comment_only():
    assert reverse_page_pattern(pattern(1), pattern(1, comment="0000_0001")) == []


def test_labels_and_cp3_header():
    before = pattern(0).replace(b"PD8, PD9", b"PE5, PE3")
    after = pattern(1).replace(b"PD8, PD9", b"PE5, PE3")
    before = before.replace(b"*101*;\n}", b"data_label:\n*101*;\n}")
    after = after.replace(b"*111*;\n}", b"data_label:\n*111*;\n}")
    assert reverse_page_pattern(before, after)[0]["after"] == 1


def test_real_cp1_read_evidence():
    from pathlib import Path
    from zipfile import ZipFile

    baseline = Path(r"D:\Codex\MCU\TEMP\CP3_固定值同步_20261102\CP1_Excel生成\pat")
    archive = Path(r"D:\Codex\MCU\TEMP\PY32F430_CP1_NEW\最终回导交付_20261029\Chroma_CP1_72Site_最终程序.zip")
    if not baseline.exists() or not archive.exists():
        pytest.skip("Local CP1 delivery fixtures unavailable")
    result = []
    with ZipFile(archive) as bundle:
        for page in ("trim0", "trim1", "factory23"):
            name = f"fbist_page_read_{page}.pat"
            member = next(n for n in bundle.namelist() if n.endswith("/" + name))
            result.extend(reverse_page_pattern((baseline / name).read_bytes(), bundle.read(member)))
    assert {(r["page"], r["word"]) for r in result} == {
        ("trim0", 9), ("trim0", 10), ("trim1", 20), ("trim1", 21),
        ("factory23", 26), ("factory23", 27), ("factory23", 28), ("factory23", 29),
    }
    factory = next(r for r in result if r["page"] == "factory23" and r["word"] == 26)
    assert factory["after"] == 0xFFFD0002
    assert factory["comment"]["after_stale"]


@pytest.mark.parametrize("bad", [
    lambda b: b.replace(b"*101*;", b"*101*RPT 1;", 1),
    lambda b: b.replace(b"*101*;", b"*1X1*;", 1),
    lambda b: b.replace(b"*101*;", b"*001*;", 1),
    lambda b: b.replace(b"Word[00]", b"Word[01]"),
    lambda b: b.replace(b"PD8, PD9, NRST", b"PD9, PD8, NRST"),
    lambda b: b.replace(b"\n}", b"\n*111*;\n}"),
])
def test_reject_unsafe_structure(bad):
    with pytest.raises(ValueError):
        reverse_page_pattern(pattern(0), bad(pattern(1)))


def test_reject_duplicate_marker_and_short_word():
    original = pattern(0)
    for edited in (original.replace(b"\n}", original[original.index(b"*101*"):]),
                   original.replace(b"*101*;\n}", b"}")):
        with pytest.raises(ValueError):
            reverse_page_pattern(original, edited)


def test_ft_page_uses_same_address_word_contract():
    before=pattern(0).replace(b'trim0',b'ft')
    after=pattern(4).replace(b'trim0',b'ft')
    assert reverse_page_pattern(before,after)[0]['after']==4


@pytest.mark.parametrize('pins',['CLK_Z, DATA_Y, RESET_X','PB12, PA3, PD4'])
def test_addrmap_protocol_uses_header_slots_not_product_pin_names(pins):
    before=pattern(0).replace(b'PD8, PD9, NRST',pins.encode())
    after=pattern(7).replace(b'PD8, PD9, NRST',pins.encode())
    assert reverse_page_pattern(before,after)[0]['after']==7


@pytest.mark.parametrize('pins',['CLK, CLK, RESET','CLK, DATA','CLK, DATA, RESET, OTHER','CLK+OTHER, DATA, RESET'])
def test_addrmap_rejects_invalid_or_ambiguous_header_contract(pins):
    before=pattern(0).replace(b'PD8, PD9, NRST',pins.encode())
    after=pattern(7).replace(b'PD8, PD9, NRST',pins.encode())
    with pytest.raises(ValueError):reverse_page_pattern(before,after)


def test_page_identity_and_size_are_not_product_allowlists():
    before=pattern(0,word=128).replace(b'trim0',b'calibration_bank_z')
    after=pattern(9,word=128).replace(b'trim0',b'calibration_bank_z')
    facts=reverse_page_pattern(before,after)
    assert (facts[0]['page'],facts[0]['word'],facts[0]['after'])==('calibration_bank_z',128,9)


@pytest.mark.parametrize('page_size,declared_size,marker_page',[(128,128,'calibration_z'),(16,16,'calibration_z'),(16,64,'calibration_z'),(16,16,'different_page')])
def test_addrmap_writeback_uses_workbook_page_identity_size_and_column(page_size,declared_size,marker_page):
    from types import SimpleNamespace
    from program_gen.core.debug_roundtrip import analyze_packages,compile_profile,_package
    from program_gen.render_plan import TargetKey
    from tests.test_debug_roundtrip import package
    from gui.roundtrip_projection import extend_projection
    name='calibration_z'
    before=dict(package().files)
    before['V_OTHER.pln']=before.pop('V_TEST_CP1.pln')
    after=dict(before)
    for mode in ('prog','read'):
        path=f'pat/fbist_page_{mode}_{name}.pat'
        before[path]=pattern(0,mode,word=page_size-1).replace(b'trim0',marker_page.encode())
        after[path]=pattern(7,mode,word=page_size-1).replace(b'trim0',marker_page.encode())
    profile=compile_profile(analyze_packages(_package(before),_package(after),TargetKey('chroma','CP2','lab','V_OTHER')),[],{},'Generic',scope='incremental')
    # Page identity deliberately is not in column A.
    labels=['CP Data[31:0]','data type','Word No.']
    editor=SimpleNamespace(by_name={
        'FLOW':{'columns':[],'rows':[[]]},
        'VERSION':{'columns':[{'label':'CP num'},{'label':'page word'}],'rows':[[],[{'value':'CP1'},{'value':64}],[{'value':'CP2'},{'value':declared_size}]]},
        'ADDR_MAP':{'columns':[{'label':v} for v in labels],'rows':[[]]+[[{'value':"32'h0000_0000"},{'value':'reserved'},{'value':name}] for _ in range(page_size)]}})
    result=extend_projection(editor,profile,{'changes':[],'projections':[],'consumed':[],'unresolved':[]})
    if declared_size==page_size and marker_page==name:
        assert {(v['cell'],v['value']) for v in result['changes']}=={('A'+str(page_size+1),"32'h0000_0007"),('B'+str(page_size+1),'fixed')}
        assert len(result['consumed'])==2
    else:
        assert not result['changes'] and not result['consumed']
        assert result['unresolved']
