(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let state = null;
  let pending = false;
  let analysisId = null;
  const selected = new Set();
  const modes = new Map();
  let token = '';
  try { token = JSON.parse($('connection')?.textContent || '{}').token || ''; }
  catch (_) { /* Report a missing session through the normal request error path. */ }
  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = String(text);
    if (cls) el.className = cls;
    return el;
  }
  function message(text, error = false) {
    $('status').textContent = text;
    $('status').dataset.error = String(error);
  }
  function targetId() { return $('target').value; }
  function projectMode() { return $('scope').value === 'project'; }
  function incrementalMode() { return $('scope').value === 'incremental'; }
  function changes() { return state?.analysis?.changes || []; }
  function needsOmissionAck() { return !!state?.analysis && (selected.size < changes().length || (state.analysis.unsupported || []).length > 0); }
  function sameTarget() { return state?.analysis?.targetId === targetId(); }
  function controls() {
    document.querySelectorAll('button,input,select').forEach(el => { el.disabled = pending; });
    if (pending) return;
    $('target').disabled = !state?.loaded;
    $('analyze').disabled = !state?.loaded || !targetId() || !state?.uploads?.baseline || !state?.uploads?.edited;
    $('save').disabled = !state?.analysis || !sameTarget() || !$('profile-name').value.trim() || !$('ack-save').checked || (incrementalMode() ? (!$('ack-incremental').checked || !!state.analysis.incrementalError) : projectMode() ? !$('ack-project').checked : (!selected.size || (needsOmissionAck() && !$('ack-omitted').checked)));
    $('project-explanation').hidden = !projectMode(); $('project-ack-wrap').hidden = !projectMode();
    $('incremental-summary').hidden = !incrementalMode(); $('incremental-changes').hidden = !incrementalMode(); $('incremental-ack-wrap').hidden = !incrementalMode();
    $('preview-button').disabled = !state?.loaded || !targetId();
    $('deactivate').disabled = !state?.activeProfileId;
    $('writeback-prepare').disabled = !state?.activeProfileId || !state?.loaded;
    $('writeback-apply').disabled = state?.lastWriteback?.status !== 'prepared' || !(state.lastWriteback.changes?.length || state.lastWriteback.patternLinks?.length) || !$('ack-writeback').checked;
    ['baseline', 'edited'].forEach(role => { $('upload-' + role).disabled = !$(role + '-file').files.length; });
    $('import-profile').disabled = !$('profile-file').files.length;
    document.querySelectorAll('[data-unavailable="true"]').forEach(el => { el.disabled = true; });
  }
  async function request(path, options = {}) {
    if (!token) throw new Error('缺少 GUI 会话令牌，请从当前工作台重新打开本页。');
    const response = await fetch('/api/roundtrip/' + path, { ...options, headers: { 'X-GUI-Session': token, ...(options.headers || {}) } });
    if (!response.ok) {
      let detail = '';
      const raw = await response.text();
      try { const body = JSON.parse(raw); detail = body.error || body.message || raw; }
      catch (_) { detail = raw; }
      throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return response;
  }
  async function action(task, success) {
    if (pending) return;
    pending = true; controls(); message('正在处理，请稍候…');
    try {
      await task();
      message(success);
    } catch (error) { message('操作失败：' + error.message, true); }
    finally { pending = false; controls(); }
  }
  async function update(path, body) {
    state = await (await request(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
    render();
  }
  function list(host, items, empty) {
    host.replaceChildren();
    if (!items.length) { host.append(node('p', empty, 'muted')); return; }
    const ul = node('ul', undefined, 'list');
    items.forEach(value => ul.append(node('li', value)));
    host.append(ul);
  }
  function code(title, value) {
    const wrap = node('div');
    wrap.append(node('h3', title), node('pre', value || '（空）', 'code'));
    return wrap;
  }
  function renderOmitted() {
    const host = $('omitted-changes');
    host.replaceChildren();
    if (incrementalMode()) {
      host.append(node('p','增量模式保存下方全部输入操作；上方旧版单项勾选和“不支持项”不决定本模式范围。'));
      $('omitted-wrap').hidden = true;return;
    }
    if (projectMode()) {
      host.append(node('p', '工程快照将保留完整 PLN/PAT/DEC；上列“暂不支持”针对单项回导。其他工程资源若有修改，将阻止快照保存。'));
      $('omitted-wrap').hidden = true;
      return;
    }
    if (state?.analysis) {
      const omitted = changes().filter(change => !selected.has(change.id));
      host.append(node('p', `未选中 ${omitted.length} 项，不会纳入本次 Profile：`));
      if (omitted.length) {
        const items = node('div');
        list(items, omitted.map(change => change.name), '');
        host.append(items);
      }
    }
    $('omitted-wrap').hidden = !needsOmissionAck();
  }
  function renderChanges() {
    const analysis = state?.analysis;
    $('changes').replaceChildren();
    if (analysisId !== (analysis?.id || null)) {
      analysisId = analysis?.id || null;
      selected.clear(); modes.clear();
      $('ack-save').checked = false; $('ack-omitted').checked = false;
      $('ack-project').checked = false;
      $('ack-incremental').checked = false;
    }
    $('analysis-summary').textContent = analysis ? `分析目标：${analysis.targetId}；${changes().length} 项差异；已选择 ${selected.size} 项。` : '上传两个程序并对比后显示差异。';
    list($('warnings'), analysis?.warnings || [], '');
    if ((analysis?.ignoredArtifacts || []).length) {
      const ignored = node('details');
      ignored.append(node('summary', `已排除的厂商编译产物 / 缓存（${analysis.ignoredArtifacts.length}）`));
      ignored.append(node('pre', analysis.ignoredArtifacts.map(entry => `${entry.role}: ${entry.path} · ${entry.reason}`).join('\n'), 'code'));
      $('warnings').append(ignored);
    }
    const kinds = { test: '测试函数', helper: '公共函数', resource: '资源', declaration: '声明' };
    const statuses = { modified: '修改', added: '新增', removed: '删除' };
    changes().forEach(change => {
      const card = node('article', undefined, 'item');
      const label = node('label');
      const check = node('input'); check.type = 'checkbox'; check.checked = selected.has(change.id);
      check.addEventListener('change', () => {
        check.checked ? selected.add(change.id) : selected.delete(change.id);
        $('ack-save').checked = false; $('ack-omitted').checked = false;
        $('analysis-summary').textContent = `分析目标：${analysis.targetId}；${changes().length} 项差异；已选择 ${selected.size} 项。`;
        renderOmitted(); controls();
      });
      label.append(check, document.createTextNode(' 保留 ' + change.name));
      card.append(label, node('span', kinds[change.kind] || change.kind, 'badge'), node('span', statuses[change.status] || change.status, 'badge'));
      const modeLabel = node('label', '保留方式', 'mode');
      const select = node('select'); select.setAttribute('aria-label', change.name + ' 保留方式');
      const custom = node('option', change.kind === 'test' || change.kind === 'helper' ? '自定义：整个函数主体' : '自定义：完整内容'); custom.value = 'custom'; select.append(custom);
      if (change.canParameter) { const option = node('option', '参数 JSON（确认下列参数映射）'); option.value = 'parameter'; select.append(option); }
      select.value = modes.get(change.id) || 'custom';
      select.addEventListener('change', () => { modes.set(change.id, select.value); $('ack-save').checked = false; $('ack-omitted').checked = false; controls(); });
      modeLabel.append(select); const modeWrap = node('div'); modeWrap.append(modeLabel); card.append(modeWrap);
      if (!change.canParameter) card.append(node('p', '此项不能唯一映射为参数 JSON，将保留代码 / 完整内容。', 'muted'));
      const detail = node('details'); detail.append(node('summary', '查看前后差异、参数映射与依赖'));
      detail.addEventListener('toggle', () => {
      if (!detail.open || detail.dataset.loaded) return;
      detail.dataset.loaded = 'true';
      const comparison = node('div', undefined, 'grid'); comparison.append(code('原始内容', change.before), code('调试内容', change.after));
      detail.append(comparison, code('差异 Diff', change.diff));
      if ((change.parameterCandidates || []).length) {
        detail.append(node('h3', '参数 JSON 映射候选（选择参数模式即确认保存这些映射）'), code('映射详情', JSON.stringify(change.parameterCandidates, null, 2)));
      }
      detail.append(node('h3', '资源 / 声明 / 公共函数依赖'));
      const deps = node('div'); list(deps, change.dependencies || [], '未报告依赖；请结合代码审核。'); detail.append(deps);
      detail.append(node('h3', '受影响测试项'));
      const affected = node('div'); list(affected, change.affectedItems || [], '未报告受影响项。'); detail.append(affected);
      });
      card.append(detail); $('changes').append(card);
    });
    list($('unsupported'), (analysis?.unsupported || []).map(item => item.name + '：' + item.reason), analysis ? '未报告暂不支持项。' : '尚未分析');
    renderOmitted();
    $('incremental-summary').textContent = analysis?.incrementalError || `增量输入 ${(analysis?.incrementalChanges || []).length} 项：参数/等待按位置合并，复杂函数单项接管，流程和全局分别保存。可在第5步将明确字段回写Excel/Recipe。`;
    $('incremental-changes').replaceChildren();
    (analysis?.incrementalChanges || []).forEach(c => {
      const d=node('details');d.append(node('summary',`${c.kind} · ${c.name} · ${c.mode}`));
      d.append(code('前后差异（长资源为摘要）',c.diff));
      if ((c.parameterCandidates || []).length) d.append(code('参数及步骤操作',JSON.stringify(c.parameterCandidates,null,2)));
      $('incremental-changes').append(d);
    });
  }
  function button(text, handler) { const el = node('button', text); el.addEventListener('click', handler); return el; }
  function renderProfiles() {
    const host = $('profile-list'); host.replaceChildren();
    if (!(state?.profiles || []).length) { host.append(node('p', '尚无 Profile。', 'muted')); return; }
    state.profiles.forEach(profile => {
      const item = node('article', undefined, 'item');
      item.append(node('strong', profile.name), node('span', profile.enabled ? '已启用' : '未启用', 'badge'), node('p', `目标：${profile.targetId} · ${profile.changeCount} 项改动`));
      item.append(node('p', profile.scope === 'incremental' ? '增量输入：参数/等待、单项代码、流程、全局与资源；母本无关更新继续生效。' : profile.scope === 'project' ? '归档兼容：完整工程快照，非增量生成。' : `单项回导：未纳入 ${(profile.omitted || []).length} 项修改、${(profile.unsupported || []).length} 类不支持内容。`, 'notice'));
      const validation = profile.validation || {};
      item.append(node('p', `导入：${validation.imported ? '已完成' : '未完成'}　编译：${validation.compiled ? '已有通过记录' : '未验证'}　上机：${validation.hardware ? '已有通过记录' : '未验证'}`, 'muted'));
      const actions = node('div', undefined, 'actions');
      const enable = button('确认目标并启用此 Profile', () => action(() => update('activate', { profileId: profile.id }), 'Profile 已启用，请执行三方预览。'));
      if (profile.targetId !== targetId() || profile.enabled) enable.dataset.unavailable = 'true';
      actions.append(enable, button('导出 Profile JSON', () => action(async () => {
        const blob = await (await request('export?id=' + encodeURIComponent(profile.id))).blob();
        const url = URL.createObjectURL(blob); const link = node('a'); link.href = url;
        link.download = (profile.name || 'roundtrip-profile').replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_') + '.json';
        document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      }, 'Profile JSON 已导出。')));
      item.append(actions); host.append(item);
    });
  }
  function renderPreview() {
    const host = $('preview-result'); host.replaceChildren();
    const preview = state?.lastPreview;
    if (!preview) { host.append(node('p', '尚未预览。预览结果不代表编译或上机通过。')); return; }
    const warnings = node('div'); list(warnings, preview.warnings || [], ''); host.append(warnings);
    if (!(preview.conflicts || []).length) host.append(node('p', '本次预览未报告三方冲突。请继续独立执行编译与上机验证。'));
    (preview.conflicts || []).forEach(conflict => {
      const card = node('article', undefined, 'item'); card.append(node('h3', conflict.name), node('p', conflict.reason), code('原始基线', conflict.base));
      const comparison = node('div', undefined, 'grid'); comparison.append(code('自定义内容', conflict.custom), code('当前母本生成内容', conflict.generated)); card.append(comparison);
      if (conflict.resolvable === false) {
        card.append(node('p', '此冲突无法通过覆盖解决。请补齐资源 / 声明 / 公共函数依赖后重新导入，并再次预览。', 'notice'));
        host.append(card);
        return;
      }
      const actions = node('div', undefined, 'actions');
      [['custom', '确认保留自定义内容'], ['generated', '确认保留当前生成内容']].forEach(([choice, text]) => {
        const resolve = button(text, () => action(() => update('resolve', { profileId: state.activeProfileId, conflictId: conflict.id, choice }), '已保存冲突选择。请重新预览验证结果。'));
        if (!state.activeProfileId) resolve.dataset.unavailable = 'true';
        actions.append(resolve);
      });
      card.append(actions); host.append(card);
    });
  }
  function render() {
    const oldTarget = targetId();
    $('workbook').textContent = state.loaded ? '已载入母本：' + state.name : '未载入母本。请返回工作台载入 Excel 后刷新本页。';
    $('target').replaceChildren();
    const targets = (state.targets || []).filter(target => String(target.platform).toLowerCase() === 'chroma');
    if (!targets.length) { const empty = node('option', '没有可用的 Chroma 目标'); empty.value = ''; $('target').append(empty); }
    targets.forEach(target => { const option = node('option', [target.program_name || target.id, target.cp, target.variant, target.id].filter(Boolean).join(' · ')); option.value = target.id; $('target').append(option); });
    if (targets.some(target => target.id === oldTarget)) $('target').value = oldTarget;
    ['baseline', 'edited'].forEach(role => {
      const upload = state.uploads?.[role]; const host = $(role + '-info'); host.replaceChildren();
      host.append(node('p', upload ? '已上传：' + upload.name : '尚未上传', 'muted'));
      if (upload) host.append(node('p', 'SHA256：' + upload.sha256, 'hash'));
    });
    renderChanges(); renderProfiles(); renderPreview();
    const wb=$('writeback-result');wb.replaceChildren();
    const written=state?.lastWriteback;
    if(written){
      if(written.status==='saved'){
        wb.append(node('p','已另存：'+written.workbookPath),node('p','剩余配置：'+(written.remainingProfilePath || '无')),
          node('p','请先在主页面载入回写副本，再启用剩余配置。原母本保留，已回写操作不再由JSON覆盖。','notice'));
      }else{
        wb.append(node('p',`拟修改 ${written.changes.length} 个单元格，保存 ${(written.patternLinks || []).length} 条 Pattern 映射，移除 ${written.consumed.length} 个函数的JSON覆盖。`));
        if(written.schemaColumns?.length)wb.append(code('补充已有编译器支持的列',JSON.stringify(written.schemaColumns,null,2)));
        if(written.appendRows?.length)wb.append(code('新增FLOW行',JSON.stringify(written.appendRows,null,2)));
        if(written.warnings?.length)wb.append(code('需要核对的测量条件（保留来源值）',JSON.stringify(written.warnings,null,2)));
        if(written.patternLinks?.length)wb.append(code('随母本保存的 Pattern 映射',JSON.stringify(written.patternLinks,null,2)));
        if(written.fixedMapUpdates?.length){
          wb.append(code('ADDR_MAP固定段与共享范围',JSON.stringify(written.fixedMapUpdates,null,2)),
            node('p','固定段、默认字（含反码）及相关编程/读回Pattern一起更新。保存时逐字核对波形，只允许对应默认字变化；其他CP需分别生成检查，范围不代表已验证。','notice'));
        }
        wb.append(code('准确回写清单',JSON.stringify(written.changes,null,2)),code('保留的差异及回写边界',JSON.stringify(written.unresolved,null,2)));
      }
    }
    controls();
  }
  async function upload(role, inputId) {
    const file = $(inputId).files[0];
    if (!file) return;
    await action(async () => {
      state = await (await request('upload', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Role': role, 'X-File-Name': encodeURIComponent(file.name) }, body: file })).json();
      render();
    }, role === 'profile' ? 'Profile JSON 已导入，请审核目标与验证状态后再启用。' : '程序已上传，请重新对比差异。');
  }
  $('refresh').addEventListener('click', () => action(async () => { state = await (await request('state')).json(); render(); }, '已刷新母本与回导状态。'));
  $('upload-baseline').addEventListener('click', () => upload('baseline', 'baseline-file'));
  $('upload-edited').addEventListener('click', () => upload('edited', 'edited-file'));
  $('import-profile').addEventListener('click', () => upload('profile', 'profile-file'));
  $('analyze').addEventListener('click', () => action(() => update('analyze', { targetId: targetId() }), '差异分析完成，请逐项审核。'));
  $('save').addEventListener('click', () => action(() => update('save', { analysisId: state.analysis.id, name: $('profile-name').value.trim(), selected: [...selected], modes: Object.fromEntries([...selected].map(id => [id, modes.get(id) || 'custom'])), acknowledgeOmitted: $('ack-omitted').checked, scope: $('scope').value, acknowledgeProject: $('ack-project').checked, acknowledgeIncremental: $('ack-incremental').checked }), 'Profile 已保存，尚未启用。请在第 3 步审核并启用。'));
  $('scope').addEventListener('change', () => { $('ack-save').checked = false; $('ack-project').checked = false; $('ack-incremental').checked=false; renderOmitted(); controls(); });
  $('deactivate').addEventListener('click', () => action(() => update('activate', { profileId: null }), '已停用当前 Profile。'));
  $('preview-button').addEventListener('click', () => action(() => update('preview', { targetId: targetId() }), '三方预览完成，请审核结果。'));
  $('writeback-prepare').addEventListener('click',()=>action(async()=>{$('ack-writeback').checked=false;await update('writeback_prepare',{});},'回写清单已生成，请审核后另存。'));
  $('writeback-apply').addEventListener('click',()=>action(()=>update('writeback_apply',{planId:state.lastWriteback.planId,confirm:$('ack-writeback').checked}),'母本副本和剩余配置已保存；请载入副本后使用剩余配置。'));
  $('ack-writeback').addEventListener('change',controls);
  $('target').addEventListener('change', () => { $('ack-save').checked = false; renderProfiles(); controls(); });
  ['baseline-file', 'edited-file', 'profile-file', 'ack-save', 'ack-omitted', 'ack-project','ack-incremental'].forEach(id => $(id).addEventListener('change', controls));
  $('profile-name').addEventListener('input', controls);
  action(async () => { state = await (await request('state')).json(); render(); }, '已连接。请按步骤确认目标并上传程序。');
})();
