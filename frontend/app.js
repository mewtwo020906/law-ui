const query = new URLSearchParams(window.location.search);
const backend = query.get('backend') || 'http://127.0.0.1:8765';
const $ = (selector) => document.querySelector(selector);
let currentTask = null;
let externalManifestQuestion = '';
let externalManifestMaterials = [];
let researchPlanQuestion = '';
let researchPlanSteps = [];
let researchPlanMaterials = [];
let currentProviderId = '';
let providerCatalog = [];
let legalSkillCatalog = [];
let demoMode = false;
let formalInitialized = false;
// 通过 ?demo=1 直接进入演示模式，也可以在页面内切换。
const initialDemoMode = query.get('demo') === '1' || query.get('mode') === 'demo';

function updateDemoModeUrl(enabled) {
  const url = new URL(window.location.href);
  if (enabled) url.searchParams.set('demo', '1');
  else url.searchParams.delete('demo');
  window.history.replaceState({}, '', url);
}

async function loadDemoWorkspace() {
  const root = $('#demoWorkspace');
  if (!root.dataset.loaded) {
    const response = await fetch('demo.html', {cache: 'no-store'});
    if (!response.ok) throw new Error(`Demo 页面加载失败：HTTP ${response.status}`);
    const html = new DOMParser().parseFromString(await response.text(), 'text/html');
    const demoMain = html.querySelector('main.demo-shell');
    if (!demoMain) throw new Error('Demo 页面缺少主界面');
    root.innerHTML = demoMain.innerHTML;
    root.dataset.loaded = '1';
  }
  if (typeof window.initDemoMode !== 'function' || !window.initDemoMode()) {
    throw new Error('Demo 交互脚本未加载');
  }
}

async function setDemoMode(enabled) {
  if (enabled) {
    try {
      await loadDemoWorkspace();
    } catch (error) {
      alert(error.message);
      return;
    }
  }
  demoMode = enabled;
  $('#formalWorkspace').hidden = enabled;
  $('#demoModeBar').hidden = !enabled;
  $('#demoWorkspace').hidden = !enabled;
  $('#demoModeToggle').setAttribute('aria-pressed', String(enabled));
  $('#demoModeToggle').textContent = enabled ? '演示模式已开启' : '进入演示模式';
  updateDemoModeUrl(enabled);
  if (!enabled) await initFormalMode();
}

async function initFormalMode() {
  if (formalInitialized) return;
  formalInitialized = true;
  try {
    await checkHealth();
    await loadProviders();
    await loadCases();
    await loadDocuments();
    await loadCaseRecords();
    await loadHistory();
    await loadAudit();
    await loadCards();
    await loadLegalSkills();
    await loadLawCodeManifest();
  } catch (error) {
    setStatus('初始化失败', 'error', error.message);
  }
}

async function api(path, options = {}) {
  const response = await fetch(backend + path, { cache: 'no-store', ...options });
  const type = response.headers.get('content-type') || '';
  const body = type.includes('json') ? await response.json() : await response.arrayBuffer();
  if (!response.ok || (body && body.ok === false)) throw new Error(body.error || `HTTP ${response.status}`);
  return body;
}
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function caseId() { return $('#caseSelect').value || ''; }
function setStatus(text, kind = 'pending', detail = '') {
  $('#status').textContent = text;
  $('#statusDot').className = 'dot ' + kind;
  $('#statusDetail').textContent = detail;
}
async function checkHealth() {
  setStatus('连接中…');
  try {
    const health = await api('/api/health');
    const provider = health.provider || {};
    setStatus('后端已连接', 'ok', provider.configured ? `模型：${provider.model}` : '外部模型未配置');
  } catch (error) {
    setStatus('未连接', 'error', error.message);
  }
}
async function loadProviders() {
  try {
    const result = await api('/api/providers');
    providerCatalog = result.providers || [];
    const select = $('#providerSelect');
    const selected = currentProviderId || result.active_provider_id || '';
    select.innerHTML = '<option value="">新建供应商配置</option>' + providerCatalog.map(provider => `<option value="${esc(provider.id)}">${esc(provider.name)} · ${esc(provider.model)}</option>`).join('');
    currentProviderId = selected;
    if (selected && providerCatalog.some(provider => provider.id === selected)) select.value = selected;
    const active = providerCatalog.find(provider => provider.id === selected);
    if (active && !$('#providerName').value) {
      $('#providerName').value = active.name || '';
      $('#providerProtocol').value = active.protocol || 'openai_compatible';
      $('#providerUrl').value = active.base_url || '';
      $('#providerModel').value = active.model || '';
    }
  } catch (error) {
    $('#providerResult').textContent = '供应商配置加载失败：' + error.message;
  }
}
function selectedLegalSkillIds() {
  return [...document.querySelectorAll('[data-legal-skill]:checked')].map(node => node.value).filter(Boolean);
}
async function previewLegalSkill() {
  const selected = selectedLegalSkillIds();
  const node = $('#legalSkillsPreview');
  if (!selected.length) {
    node.innerHTML = '<p class="muted">选择技能后查看触发条件和能力边界。</p>';
    return;
  }
  try {
    const result = await api('/api/legal-skills/' + encodeURIComponent(selected[0]));
    const skill = result.skill || {};
    node.innerHTML = `<strong>${esc(skill.name || skill.id)}</strong><p>${esc(skill.description || '未提供触发说明。')}</p><small>已选择 ${selected.length} 项。技能正文只在确认外部模型发送范围后作为方法论上下文使用。</small>`;
  } catch (error) {
    node.innerHTML = `<p class="error-text">技能读取失败：${esc(error.message)}</p>`;
  }
}
async function loadLegalSkills() {
  try {
    const result = await api('/api/legal-skills');
    legalSkillCatalog = result.skills || [];
    $('#legalSkillsStatus').textContent = legalSkillCatalog.length
      ? `已载入 ${legalSkillCatalog.length} 项技能。来源：Legal-Skills-Chinese`
      : '未发现技能文件。可设置 LEGAL_SKILLS_DIR 指向上游仓库或 skills 目录。';
    $('#legalSkillsList').innerHTML = legalSkillCatalog.length
      ? legalSkillCatalog.map(skill => `<label class="legal-skill-option"><input type="checkbox" data-legal-skill value="${esc(skill.id)}"><span><strong>${esc(skill.name || skill.id)}</strong><small>${esc(skill.description || '')}</small></span></label>`).join('')
      : '<p class="muted">当前没有可选技能。</p>';
    document.querySelectorAll('[data-legal-skill]').forEach(node => node.addEventListener('change', previewLegalSkill));
  } catch (error) {
    $('#legalSkillsStatus').textContent = '技能库加载失败：' + error.message;
    $('#legalSkillsList').innerHTML = '';
  }
}
async function loadCases() {
  const result = await api('/api/cases');
  const select = $('#caseSelect');
  const selected = select.value;
  select.innerHTML = '<option value="">公开资料库</option>' + (result.cases || []).map(c => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join('');
  if ([...select.options].some(o => o.value === selected)) select.value = selected;
  $('#scopeHint').textContent = caseId() ? '当前检索公开资料和本案私人资料' : '当前只检索公开资料';
}
async function loadDocuments() {
  const result = await api('/api/documents' + (caseId() ? `?case_id=${encodeURIComponent(caseId())}` : ''));
  $('#documents').innerHTML = result.documents?.length ? result.documents.map(doc => { const versions = doc.versions || [{id: doc.version_id, version_no: doc.version_no, filename: doc.filename}]; const versionActions = versions.map(version => `<button class="ghost" data-delete-version="${esc(version.id)}" data-document="${esc(doc.id)}" data-title="${esc(doc.title)}" data-version="${esc(version.version_no)}">\u5220\u9664 v${esc(version.version_no)}</button>`).join(''); return `<div class="document-row"><strong>${esc(doc.title)}</strong><span>${esc(doc.category || '\u672a\u5206\u7c7b')} ? ${esc(doc.visibility === 'private' ? '\u79c1\u4eba\u6848\u4ef6\u8d44\u6599' : '\u516c\u5f00\u8d44\u6599')} ? v${esc(doc.version_no)}${Number(doc.version_count || 1) > 1 ? ` ? \u5171 ${esc(doc.version_count)} \u4e2a\u7248\u672c` : ''}</span><div class="version-actions">${versionActions}</div></div>`; }).join('') : '<p class="muted">\u8fd8\u6ca1\u6709\u5df2\u5bfc\u5165\u8d44\u6599\u3002</p>';
  document.querySelectorAll('[data-delete-version]').forEach((node) => node.addEventListener('click', () => deleteDocumentVersion(node)));
}
async function loadCaseRecords() {
  try {
    const result = await api('/api/case-records' + (caseId() ? `?case_id=${encodeURIComponent(caseId())}` : ''));
    $('#caseRecords').innerHTML = result.records?.length ? result.records.map(record => `<div class="document-row"><strong>${esc(record.title)}</strong><span>${esc(record.case_number || '案号待补')} · ${esc(record.court || '法院待补')} · ${esc(record.judgment_date || '日期待补')} · ${esc(record.body_status)}</span></div>`).join('') : '<p class="muted">还没有案例记录。</p>';
  } catch (error) { $('#caseRecords').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
}
function lawCodeStatusLabel(status) {
  return ({not_configured: '未配置', missing: '目录不存在', invalid: '目录无效', unavailable: '目录不可用', partial: '部分文件不可读', ready: '已读取'})[status] || status || '未知状态';
}
async function loadLawCodeManifest() {
  const node = $('#lawCodeManifest');
  const statusNode = $('#lawCodeStatus');
  try {
    const result = await api('/api/law-code/manifest');
    const manifest = result.manifest || {};
    const files = Array.isArray(manifest.files) ? manifest.files : [];
    const status = manifest.status || 'unknown';
    const errors = Array.isArray(manifest.errors) ? manifest.errors : [];
    statusNode.className = `law-code-status ${esc(status)}`;
    statusNode.textContent = `${lawCodeStatusLabel(status)} · ${manifest.total_files || 0} 个文件`;
    const summary = `<div class="law-code-summary"><span>摘要算法 ${esc((manifest.digest_algorithm || 'sha256').toUpperCase())}</span>${manifest.digest ? `<small id="lawCodeDigest">聚合摘要 ${esc(manifest.digest)}</small>` : ''}</div>`;
    const rows = files.length ? `<div class="law-code-files">${files.map(file => `<div class="document-row law-code-file" data-law-code-file="${esc(file.path)}"><strong>${esc(file.path)}</strong><span>${esc(file.size)} 字节 · 修改时间 ${esc(file.modified_at)}</span><small>SHA-256 ${esc(file.sha256)}</small></div>`).join('')}</div>` : '<p class="muted">没有可显示的文件摘要。</p>';
    const errorMarkup = errors.length ? `<p class="warning">${esc(errors.join('；'))}</p>` : '';
    node.innerHTML = summary + errorMarkup + rows;
  } catch (error) {
    statusNode.className = 'law-code-status error';
    statusNode.textContent = '法律代码清单读取失败';
    node.innerHTML = `<p class="error-text">法律代码清单加载失败：${esc(error.message)}</p>`;
  }
}
async function loadLawVersion() {
  const lawName = $('#lawName').value.trim(); const article = $('#lawArticle').value.trim(); const onDate = $('#lawDate').value;
  if (!lawName || !onDate) return;
  $('#lawResult').innerHTML = '<p class="muted">查询中…</p>';
  try {
    const result = await api('/api/law-sources/query', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({law_name: lawName, article, on_date: onDate}) });
    const source = result.source || {};
    $('#lawResult').innerHTML = source.status === 'matched' ? `<article class="hit"><div class="hit-head"><strong>${esc(source.law_name)} ${esc(source.article || '')} · ${esc(source.version_label)}</strong><span>施行：${esc(source.effective_from)}</span></div><p>${esc(source.text)}</p><small>${esc(source.source_name)} · ${esc(source.source_url)} · ${esc(source.source_status)}</small></article>` : `<p class="warning">${esc(source.message || source.status || '没有可核验版本')}</p>`;
  } catch (error) { $('#lawResult').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
}
async function importCases(event) {
  event.preventDefault(); const files = [...$('#caseFiles').files]; if (!files.length) return alert('请先选择案例文件');
  const visibility = $('#caseVisibility').value; if (visibility === 'private' && !caseId()) return alert('私人案例需要先选择案件');
  try {
    const result = await api('/api/case-records/import', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({files: await Promise.all(files.map(readFile)), case_id: caseId() || null, visibility}) });
    $('#caseImportResult').hidden = false; $('#caseImportResult').textContent = `导入 ${result.counts.imported || 0} 篇，重复 ${result.counts.duplicate || 0} 篇，待补 ${result.counts.pending || 0} 篇，失败 ${result.counts.failed || 0} 篇。`; await loadCaseRecords(); await loadDocuments();
  } catch (error) { $('#caseImportResult').hidden = false; $('#caseImportResult').textContent = '案例导入失败：' + error.message; }
}
async function loadHistory() {
  try {
    const params = new URLSearchParams();
    if (caseId()) params.set('case_id', caseId());
    const query = $('#historyQuery')?.value.trim();
    const createdFrom = $('#historyFrom')?.value;
    const createdTo = $('#historyTo')?.value;
    if (query) params.set('q', query);
    if (createdFrom) params.set('created_from', createdFrom);
    if (createdTo) params.set('created_to', createdTo);
    const result = await api('/api/tasks' + (params.toString() ? `?${params.toString()}` : ''));
    $('#history').innerHTML = result.tasks?.length ? result.tasks.map(task => `<div class="history-item"><button class="history-open" data-task="${esc(task.id)}"><strong>${esc(task.question)}</strong><span>${esc(task.status)} / ${esc(task.updated_at)}</span></button><button class="ghost" data-delete-task="${esc(task.id)}" data-question="${esc(task.question)}">\u5220\u9664\u4f1a\u8bdd</button></div>`).join('') : '<p class="muted">\u8fd8\u6ca1\u6709\u5386\u53f2\u4efb\u52a1\u3002</p>';
    document.querySelectorAll('[data-task]').forEach((node) => node.addEventListener('click', () => openTask(node.dataset.task)));
    document.querySelectorAll('[data-delete-task]').forEach((node) => node.addEventListener('click', () => deleteTask(node)));
  } catch (error) { $('#history').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
}
async function deleteTask(node) {
  const id = node.dataset.deleteTask;
  const question = node.dataset.question || '\u672a\u547d\u540d\u7814\u7a76';
  if (!window.confirm(`\u5220\u9664\u4f1a\u8bdd\u201c${question}\u201d\uff1f\n\u5c06\u5220\u9664\u672c\u6b21\u7814\u7a76\u8bb0\u5f55\u548c\u72b6\u6001\uff0c\u4fdd\u7559\u8d44\u6599\u539f\u6587\u4e0e\u5f15\u7528\u5feb\u7167\u3002`)) return;
  try {
    await api('/api/tasks/' + encodeURIComponent(id) + (caseId() ? `?case_id=${encodeURIComponent(caseId())}` : ''), { method: 'DELETE' });
    if (currentTask?.id === id) { currentTask = null; $('#researchResult').hidden = true; }
    await loadHistory();
  } catch (error) { alert('\u5220\u9664\u4f1a\u8bdd\u5931\u8d25\uff1a' + error.message); }
}
async function deleteDocumentVersion(node) {
  const documentId = node.dataset.document;
  const versionId = node.dataset.deleteVersion;
  const title = node.dataset.title || '\u672a\u547d\u540d\u8d44\u6599';
  const version = node.dataset.version || '?';
  if (!window.confirm(`\u5220\u9664\u201c${title}\u201d\u7684\u7b2c ${version} \u7248\uff1f\n\u5982\u679c\u8fd9\u662f\u552f\u4e00\u7248\u672c\uff0c\u8d44\u6599\u6761\u76ee\u548c\u6848\u4f8b\u8bb0\u5f55\u4e5f\u4f1a\u5220\u9664\uff0c\u5df2\u6709\u7814\u7a76\u4e2d\u7684\u5f15\u7528\u5feb\u7167\u4ecd\u4f1a\u4fdd\u7559\u3002`)) return;
  try {
    await api(`/api/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}${caseId() ? `?case_id=${encodeURIComponent(caseId())}` : ''}`, { method: 'DELETE' });
    await loadDocuments();
    await loadCaseRecords();
  } catch (error) { alert('\u5220\u9664\u8d44\u6599\u7248\u672c\u5931\u8d25\uff1a' + error.message); }
}
async function openTask(id) {
  try {
    const result = await api('/api/tasks/' + encodeURIComponent(id) + (caseId() ? `?case_id=${encodeURIComponent(caseId())}` : ''));
    showTask(result.task);
  } catch (error) { alert(error.message); }
}
function showTask(task) {
  currentTask = task;
  const citations = task.citations || [];
  const steps = task.steps || [];
  const stepMarkup = steps.length ? `<h3>研究流程</h3><ol class="step-list">${steps.map(step => `<li><strong>${esc(step.id)} ${esc(step.name)}</strong><span class="step-status ${esc(step.status)}">${esc(step.status)}</span><small>${esc(step.reason || '')}${step.writing_cards?.length ? ' · 写法卡：' + esc(step.writing_cards.join('、')) : ''}</small></li>`).join('')}</ol>` : '';
  const externalMaterials = task.external_materials || [];
  const externalMarkup = task.external_allowed
    ? `<h3>外发材料清单</h3>${externalMaterials.length ? `<ol class="external-material-list">${externalMaterials.map(item => `<li><strong>${esc(item.title)} · ${esc(item.location)}</strong><span>${esc(item.source || '本地资料')} · ${esc(item.source_type === 'web_search' ? '网页摘要，待核实' : (item.visibility === 'private' ? '私人案件资料' : '公开资料'))}</span><p>${esc(item.excerpt || '')}</p></li>`).join('')}</ol>` : '<p class="muted">没有命中材料，本次未向外部模型发送原文。</p>'}`
    : '<h3>外发材料清单</h3><p class="muted">本次未开启外发，没有材料发送给外部模型。</p>';
  const meta = task.answer_meta || {};
  const sections = meta.sections || {};
  const metaList = (items, empty = 'none') => Array.isArray(items) && items.length
    ? `<ul>${items.map(item => `<li>${esc(item.text || item.title || item.excerpt || item.source || item)}</li>`).join('')}</ul>`
    : `<p class="muted">${esc(empty)}</p>`;
  const answerMetaMarkup = Object.keys(meta).length ? `<section class="answer-meta">
    <h3>Answer evidence status</h3>
    <p><strong>citation_status</strong> ${esc(meta.citation_status || 'not_required')} | <strong>guard_status</strong> ${esc(meta.guard_status || 'passed')} | <strong>model_call_status</strong> ${esc(meta.model_call_status || (task.external_allowed ? 'unknown' : 'not_requested'))}${meta.web_search ? ` | <strong>web_search</strong> ${esc(meta.web_search.status)} (${esc(meta.web_search.result_count || 0)} 条)` : ''}</p>
    <h4>Material facts</h4>${metaList(meta.local_facts)}
    <h4>Sources</h4>${metaList(meta.sources)}
    <h4>External materials</h4>${metaList(meta.external_materials)}
    <h4>Analysis</h4>${metaList(sections.analysis)}
    <h4>Counterarguments</h4>${metaList(sections.counterarguments)}
    <h4>Pending review</h4>${metaList(meta.missing_data, 'none')}
  </section>` : '';
  $('#researchResult').hidden = false;
  $('#researchResult').innerHTML = `<div class="result-head"><strong>${esc(task.status)}</strong><a class="button-link" href="${backend}/api/tasks/${encodeURIComponent(task.id)}/export${caseId() ? `?case_id=${encodeURIComponent(caseId())}` : ''}">下载 Word</a></div><pre>${esc(task.answer || '')}</pre>${answerMetaMarkup}${stepMarkup}${externalMarkup}<h3>引用与原文回查</h3>${citations.length ? citations.map((c, i) => `<article class="citation"><strong>[${i + 1}] ${esc(c.title)} · ${esc(c.location)}</strong><p>${esc(c.text)}</p><small>${esc(c.url || c.source || '')} ${c.case_number ? '· ' + c.case_number : ''} ${c.court ? '· ' + c.court : ''} ${c.judgment_date ? '· ' + c.judgment_date : ''} · ${esc(c.verification || '待核实')}</small></article>`).join('') : '<p class="muted">没有可靠命中。</p>'}`;
}
function renderExternalManifest(materials, question) {
  const node = $('#externalManifest');
  externalManifestQuestion = question;
  externalManifestMaterials = materials;
  node.hidden = false;
  node.innerHTML = materials.length
    ? `<strong>本次拟发送 ${materials.length} 条材料</strong><ol>${materials.map(item => `<li><strong>${esc(item.title)} · ${esc(item.location)}</strong><span>${esc(item.source || '本地资料')} · ${esc(item.source_type === 'web_search' ? '网页摘要，待核实' : (item.visibility === 'private' ? '私人案件资料' : '公开资料'))}</span><p>${esc(item.excerpt || '')}</p></li>`).join('')}</ol>`
    : '<strong>本次没有可靠命中材料</strong><p>为避免空材料外发，本次开启外部模型时会被阻止。请补充资料或关闭外发。</p>';
}
function selectedResearchStepIds() {
  return [...document.querySelectorAll('[data-plan-step]:checked')].map(node => node.value);
}
function selectedResearchMaterialIds() {
  return [...document.querySelectorAll('[data-plan-material]:checked')].map(node => node.value);
}
function renderResearchPlan(steps, question, materials = []) {
  researchPlanQuestion = question;
  researchPlanSteps = steps || [];
  researchPlanMaterials = materials || [];
  const node = $('#researchPlan');
  const stepsNode = $('#planSteps');
  const materialsNode = $('#planMaterials');
  node.hidden = false;
  stepsNode.innerHTML = researchPlanSteps.map(step => `<label class="plan-step"><input type="checkbox" data-plan-step value="${esc(step.id)}" ${step.status !== 'skipped' ? 'checked' : ''}><span><strong>${esc(step.id)} ${esc(step.name)}</strong><small>${esc(step.status === 'skipped' ? '\u81ea\u52a8\u8ba1\u5212\u672a\u9009\u62e9' : '\u5c06\u6267\u884c')}</small></span></label>`).join('');
  materialsNode.innerHTML = researchPlanMaterials.length ? researchPlanMaterials.map(item => `<label class="plan-material"><input type="checkbox" data-plan-material value="${esc(item.passage_id)}" checked><span><strong>${esc(item.title)} · ${esc(item.location)}</strong><small>${esc(item.visibility === 'private' ? '\u79c1\u4eba\u6848\u4ef6\u8d44\u6599' : '\u516c\u5f00\u8d44\u6599')} · ${esc(item.excerpt || '')}</small></span></label>`).join('') : '<p class="muted">\u5f53\u524d\u95ee\u9898\u6ca1\u6709\u547d\u4e2d\u53ef\u7528\u8d44\u6599</p>';
}
async function previewResearchPlan() {
  const question = $('#question').value.trim();
  if (!question) return false;
  const node = $('#researchPlan');
  node.hidden = false;
  $('#planSteps').textContent = '\u6b63\u5728\u751f\u6210\u7814\u7a76\u8ba1\u5212\u2026';
  try {
    const result = await api('/api/research/preview', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({question, case_id: caseId() || null}) });
    renderResearchPlan(result.steps || [], question, result.materials || []);
    return true;
  } catch (error) {
    $('#planSteps').innerHTML = `<p class="error-text">\u8ba1\u5212\u751f\u6210\u5931\u8d25\uff1a${esc(error.message)}</p>`;
    return false;
  }
}
async function previewExternalMaterials() {
  const question = $('#question').value.trim();
  if (!question) return alert('请先填写研究问题');
  const node = $('#externalManifest'); node.hidden = false; node.textContent = '正在生成拟外发材料清单…';
  try {
    const payload = {question, case_id: caseId() || null, external_allowed: $('#externalAllowed').checked, external_confirmed: $('#externalConfirmed').checked, web_search: $('#webSearch').checked};
    if (researchPlanQuestion === question && researchPlanMaterials.length) payload.material_ids = selectedResearchMaterialIds();
    const result = await api('/api/research/preview', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload) });
    renderExternalManifest(result.materials || [], question);
  } catch (error) { node.textContent = '清单生成失败：' + error.message; }
}
function importFileName(file) {
  return file.webkitRelativePath || file.name;
}
function collectImportFiles() {
  const files = [...$('#files').files, ...$('#folderFiles').files];
  const unique = new Map();
  for (const file of files) {
    const key = `${importFileName(file)}\u0000${file.size}\u0000${file.lastModified}`;
    if (!unique.has(key)) unique.set(key, file);
  }
  return [...unique.values()];
}
function updateImportSelection() {
  const files = collectImportFiles();
  $('#importSelection').textContent = files.length ? `已选择 ${files.length} 个文件，可合并导入。` : '尚未选择资料。';
}
async function readFile(file) {
  return new Promise((resolve) => {
    const reader = new FileReader();
    const filename = importFileName(file);
    reader.onload = () => resolve({ filename, content_base64: String(reader.result).split(',')[1] });
    reader.onerror = () => resolve({ filename, status: 'failed', reason: '读取文件失败' });
    reader.readAsDataURL(file);
  });
}
const IMPORT_BATCH_JSON_LIMIT = 24 * 1024 * 1024;
function splitImportBatches(files, limit = IMPORT_BATCH_JSON_LIMIT) {
  const batches = []; let batch = []; let size = 2;
  for (const file of files) {
    const estimate = JSON.stringify({filename: file.filename, content_base64: file.content_base64 || ''}).length + 32;
    if (batch.length && size + estimate > limit) { batches.push(batch); batch = []; size = 2; }
    batch.push(file); size += estimate;
  }
  if (batch.length) batches.push(batch);
  return batches;
}
function mergeImportCounts(target, counts = {}) {
  for (const key of ['imported', 'versioned', 'duplicate', 'pending', 'failed']) target[key] = (target[key] || 0) + (counts[key] || 0);
}
const importStatusLabels = { imported: '新增', versioned: '新版本', duplicate: '重复', pending: '待补', failed: '失败' };
const importStatusClasses = { imported: 'success', versioned: 'versioned', duplicate: 'duplicate', pending: 'pending', failed: 'failed' };
function importStatusLabel(status) { return importStatusLabels[status] || status || '未知状态'; }
function renderImportResults(items) {
  const node = $('#importItems');
  if (!items.length) {
    node.hidden = true;
    node.innerHTML = '';
    return;
  }
  node.hidden = false;
  node.innerHTML = items.map((item) => {
    const status = item.status || 'failed';
    const detail = [item.title, item.version_no ? `v${item.version_no}` : '', item.reason].filter(Boolean).join(' · ');
    return `<div class="import-item ${importStatusClasses[status] || 'pending'}">
      <div class="import-item-head"><strong>${esc(item.filename || '未命名文件')}</strong><span class="import-status">${esc(importStatusLabel(status))}</span></div>
      ${detail ? `<p class="import-item-detail">${esc(detail)}</p>` : ''}
    </div>`;
  }).join('');
}
function importSummary(counts) {
  return `导入 ${counts.imported || 0} 篇，新增版本 ${counts.versioned || 0} 篇，重复 ${counts.duplicate || 0} 篇，待补 ${counts.pending || 0} 篇，失败 ${counts.failed || 0} 篇。`;
}
$('#demoModeToggle').addEventListener('click', () => setDemoMode(true));
$('#exitDemoMode').addEventListener('click', () => setDemoMode(false));
$('#refresh').addEventListener('click', checkHealth);
$('#files').addEventListener('change', updateImportSelection);
$('#folderFiles').addEventListener('change', updateImportSelection);
$('#caseSelect').addEventListener('change', () => { externalManifestQuestion = ''; externalManifestMaterials = []; $('#externalManifest').hidden = true; researchPlanQuestion = ''; researchPlanSteps = []; researchPlanMaterials = []; $('#researchPlan').hidden = true; loadDocuments(); loadCaseRecords(); loadHistory(); loadAudit(); $('#scopeHint').textContent = caseId() ? '当前检索公开资料和本案私人资料' : '当前只检索公开资料'; });
$('#newCase').addEventListener('click', async () => {
  const name = prompt('案件名称');
  if (!name?.trim()) return;
  try { await api('/api/cases', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({name: name.trim()}) }); await loadCases(); $('#caseSelect').value = [...$('#caseSelect').options].at(-1).value; await loadDocuments(); } catch (error) { alert(error.message); }
});
$('#importForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  const files = collectImportFiles();
  if (!files.length) return alert('请先选择资料');
  const visibility = $('#visibility').value;
  if (visibility === 'private' && !caseId()) return alert('私人资料需要先选择案件');
  const resultNode = $('#importResult');
  resultNode.hidden = false; resultNode.textContent = '正在读取并导入…';
  try {
    const prepared = await Promise.all(files.map(readFile));
    const readFailures = prepared.filter(item => item.status === 'failed');
    const payloadFiles = prepared.filter(item => item.status !== 'failed');
    const result = { counts: {}, items: [] };
    for (const batch of splitImportBatches(payloadFiles)) {
      const batchResult = await api('/api/import', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ files: batch, case_id: caseId() || null, visibility }) });
      mergeImportCounts(result.counts, batchResult.counts);
      result.items.push(...(batchResult.items || []));
    }
    const counts = {...result.counts};
    counts.failed = (counts.failed || 0) + readFailures.length;
    resultNode.textContent = importSummary(counts);
    renderImportResults([...readFailures, ...(result.items || [])]);
    await loadDocuments();
  } catch (error) {
    resultNode.textContent = '导入失败：' + error.message;
    renderImportResults([]);
  }
});
async function search() {
  const q = $('#searchInput').value.trim();
  if (!q) return;
  $('#searchResult').innerHTML = '<p class="muted">检索中…</p>';
  try {
    const result = await api('/api/search', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({q, case_id: caseId() || null}) });
    $('#searchResult').innerHTML = result.hits?.length ? result.hits.map(hit => `<article class="hit"><div class="hit-head"><strong>${esc(hit.title)}</strong><span>${esc(hit.location)} · ${esc(hit.category || '未分类')}</span></div><p>${esc(hit.text)}</p><small>${esc(hit.source || '')} ${hit.url ? '· ' + esc(hit.url) : ''} ${hit.case_number ? ' · ' + esc(hit.case_number) : ''} ${hit.court ? ' · ' + esc(hit.court) : ''} ${hit.judgment_date ? ' · ' + esc(hit.judgment_date) : ''} ${hit.verification ? ' · ' + esc(hit.verification) : ''}</small></article>`).join('') : '<p class="warning">未找到可靠命中。请补充资料或调整问题。</p>';
  } catch (error) { $('#searchResult').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
}
$('#searchForm').addEventListener('submit', (event) => { event.preventDefault(); search(); });
$('#lawForm').addEventListener('submit', (event) => { event.preventDefault(); loadLawVersion(); });
$('#caseImportForm').addEventListener('submit', importCases);
$('#externalAllowed').addEventListener('change', () => { $('#externalNotice').hidden = !$('#externalAllowed').checked; $('#confirmWrap').hidden = !$('#externalAllowed').checked; if (!$('#externalAllowed').checked) $('#webSearch').checked = false; externalManifestQuestion = ''; externalManifestMaterials = []; $('#externalManifest').hidden = true; });
$('#webSearch').addEventListener('change', () => { externalManifestQuestion = ''; externalManifestMaterials = []; $('#externalManifest').hidden = true; });
$('#previewExternal').addEventListener('click', previewExternalMaterials);
$('#question').addEventListener('input', () => { externalManifestQuestion = ''; externalManifestMaterials = []; $('#externalManifest').hidden = true; researchPlanQuestion = ''; researchPlanSteps = []; researchPlanMaterials = []; $('#researchPlan').hidden = true; });
$('#previewPlan').addEventListener('click', previewResearchPlan);
$('#researchForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  const question = $('#question').value.trim();
  if (!question) return;
  if ($('#externalAllowed').checked && !$('#externalConfirmed').checked) return alert('请先确认外发范围');
  const button = event.submitter;
  button.disabled = true; button.textContent = '研究中…';
  try {
    const planIds = selectedResearchStepIds();
    const materialIds = selectedResearchMaterialIds();
    const planPayload = researchPlanQuestion === question && planIds.length ? {steps: planIds, material_ids: materialIds} : {};
    if ($('#externalAllowed').checked && externalManifestQuestion !== question) {
      await previewExternalMaterials();
      alert('请先核对拟外发材料清单，再次点击开始研究');
      return;
    }
    if ($('#externalAllowed').checked && externalManifestQuestion === question && !externalManifestMaterials.length) {
      alert('没有可靠命中材料，已阻止外发。请补充资料或关闭外部模型');
      return;
    }
    const lawName = $('#lawName').value.trim();
    const lawDate = $('#lawDate').value;
    const lawArticle = $('#lawArticle').value.trim();
    const skillIds = selectedLegalSkillIds();
    const result = await api('/api/research', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({question, case_id: caseId() || null, ...planPayload, external_allowed: $('#externalAllowed').checked, external_confirmed: $('#externalConfirmed').checked, web_search: $('#webSearch').checked, ...(skillIds.length ? {skill_ids: skillIds} : {}), ...(externalManifestQuestion === question ? {external_material_ids: externalManifestMaterials.map(item => item.passage_id).filter(Boolean)} : {}), ...(lawName && lawDate ? {law_name: lawName, law_date: lawDate, law_article: lawArticle || null} : {})}) });
    showTask(result.task); await loadHistory(); await loadAudit();
  } catch (error) { $('#researchResult').hidden = false; $('#researchResult').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; await loadAudit(); } finally { button.disabled = false; button.textContent = '开始研究'; }
});
$('#refreshHistory').addEventListener('click', loadHistory);
$('#historyFilter').addEventListener('submit', (event) => { event.preventDefault(); loadHistory(); });
$('#clearHistoryFilter').addEventListener('click', () => {
  $('#historyQuery').value = '';
  $('#historyFrom').value = '';
  $('#historyTo').value = '';
  loadHistory();
});
async function readScholarFile() {
  const file = $('#scholarFile').files[0];
  if (!file) return null;
  return await readFile(file);
}
async function loadScholarBooks() {
  const scholar = $('#scholarName').value.trim();
  if (!scholar) { $('#scholarBooks').innerHTML = '<p class="muted">请先填写学者姓名。</p>'; return; }
  try {
    const result = await api('/api/scholars/books?scholar=' + encodeURIComponent(scholar));
    $('#scholarBooks').innerHTML = result.books?.length ? result.books.map(book => `<label class="scholar-book"><input type="checkbox" value="${esc(book.id)}"><span><strong>${esc(book.title)}</strong><small>${esc(book.edition || '未注明版次')} · ${esc(book.version || '未注明版本')} · ${esc(book.source || book.filename)}</small></span></label>`).join('') : '<p class="muted">该学者还没有已导入著作。</p>';
  } catch (error) { $('#scholarBooks').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
}
$('#scholarName').addEventListener('change', loadScholarBooks);
$('#refreshScholarBooks').addEventListener('click', loadScholarBooks);
$('#scholarImportForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  const resultNode = $('#scholarImportResult');
  resultNode.hidden = false; resultNode.textContent = '正在解析著作…';
  try {
    const file = await readScholarFile();
    const payload = { scholar: $('#scholarName').value.trim(), title: $('#scholarTitle').value.trim(), edition: $('#scholarEdition').value.trim(), version: $('#scholarVersion').value.trim(), source: $('#scholarSource').value.trim(), content_kind: $('#scholarKind').value };
    if (file) { payload.filename = file.filename; payload.content_base64 = file.content_base64; } else { payload.filename = 'scholar.txt'; payload.content = $('#scholarContent').value; }
    const result = await api('/api/scholars/import', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload) });
    resultNode.textContent = result.book?.status === 'duplicate' ? '该著作版本已导入，未重复保存。' : `已导入 ${result.book?.title || payload.title}，识别 ${result.book?.passage_count || 0} 段。`;
    $('#scholarContent').value = ''; $('#scholarFile').value = ''; await loadScholarBooks();
  } catch (error) { resultNode.textContent = '导入失败：' + error.message; }
});
$('#scholarSearchButton').addEventListener('click', async () => {
  const scholar = $('#scholarName').value.trim();
  const queryText = $('#scholarQuery').value.trim();
  const bookIds = [...document.querySelectorAll('#scholarBooks input[type="checkbox"]:checked')].map(node => node.value);
  if (!scholar || !queryText || !bookIds.length) return alert('请填写学者、问题并至少勾选一本著作');
  $('#scholarResult').innerHTML = '<p class="muted">检索中…</p>';
  try {
    const result = await api('/api/scholars/search', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ scholar, query: queryText, book_ids: bookIds, content_kind: $('#scholarSearchKind').value || null }) });
    $('#scholarResult').innerHTML = result.hits?.length ? result.hits.map(hit => `<article class="hit"><div class="hit-head"><strong>${esc(hit.title)} · ${esc(hit.content_kind)}</strong><span>${esc(hit.location)} · ${esc(hit.edition || '')} ${esc(hit.version || '')}</span></div><p>${esc(hit.text)}</p><small>${esc(hit.scholar)} · ${esc(hit.source || '')} · ${esc(hit.verification || '待核实')}</small></article>`).join('') : `<p class="warning">${esc(result.reason || '没有找到直接依据')}</p>`;
  } catch (error) { $('#scholarResult').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
});
async function downloadBackup() {
  const includePrivate = $('#backupPrivate').checked;
  if (includePrivate && !caseId()) return alert('备份私人资料前请先选择案件');
  const params = new URLSearchParams();
  if (includePrivate) { params.set('include_private', '1'); params.set('case_id', caseId()); }
  try {
    const response = await fetch(`${backend}/api/backup?${params.toString()}`, { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    const anchor = document.createElement('a'); anchor.href = URL.createObjectURL(blob); anchor.download = 'law-workbench-backup.json'; anchor.click(); URL.revokeObjectURL(anchor.href);
    $('#backupResult').hidden = false; $('#backupResult').textContent = includePrivate ? '已下载包含当前案件的备份。' : '已下载公开资料、写法卡和供应商配置模板备份。';
  } catch (error) { $('#backupResult').hidden = false; $('#backupResult').textContent = '备份失败：' + error.message; }
}
async function downloadBackupPackage() {
  const includePrivate = $('#backupPrivate').checked;
  if (includePrivate && !caseId()) return alert('备份私人资料前请先选择案件');
  const params = new URLSearchParams({format: 'zip'});
  if (includePrivate) { params.set('include_private', '1'); params.set('case_id', caseId()); }
  try {
    const response = await fetch(`${backend}/api/backup?${params.toString()}`, { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    const anchor = document.createElement('a'); anchor.href = URL.createObjectURL(blob); anchor.download = 'law-workbench-backup.zip'; anchor.click(); URL.revokeObjectURL(anchor.href);
    $('#backupResult').hidden = false; $('#backupResult').textContent = includePrivate ? '已下载包含当前案件原件和导出文件的迁移包。' : '已下载公开资料原件和导出文件迁移包。';
  } catch (error) { $('#backupResult').hidden = false; $('#backupResult').textContent = '迁移包下载失败：' + error.message; }
}
async function restoreBackup() {
  const file = $('#restoreFile').files[0];
  if (!file) return alert('请先选择 JSON 备份文件或 ZIP 迁移包');
  const includePrivate = $('#backupPrivate').checked;
  if (includePrivate && !caseId()) return alert('恢复私人资料前请先选择案件');
  try {
    let body;
    if (file.name.toLowerCase().endsWith('.zip')) {
      const bytes = new Uint8Array(await file.arrayBuffer()); let binary = '';
      for (let offset = 0; offset < bytes.length; offset += 0x8000) binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
      body = { backup_package_base64: btoa(binary), include_private: includePrivate, case_ids: includePrivate ? [caseId()] : [] };
    } else {
      body = { backup: JSON.parse(await file.text()), include_private: includePrivate, case_ids: includePrivate ? [caseId()] : [] };
    }
    const result = await api('/api/restore', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    $('#backupResult').hidden = false; $('#backupResult').textContent = `恢复完成。新增资料 ${result.counts.documents_added || 0} 篇，版本 ${result.counts.versions_added || 0} 个，写法卡 ${result.counts.cards_added || 0} 张，学者著作 ${result.counts.scholar_books_added || 0} 部。跳过私人资料 ${result.counts.private_skipped || 0} 篇。`;
    await loadDocuments(); await loadCards(); await loadHistory();
  } catch (error) { $('#backupResult').hidden = false; $('#backupResult').textContent = '恢复失败：' + error.message; }
}
$('#downloadBackup').addEventListener('click', downloadBackup);
$('#downloadPackage').addEventListener('click', downloadBackupPackage);
$('#restoreBackup').addEventListener('click', restoreBackup);
$('#providerForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  const node = $('#providerResult'); node.textContent = '测试中…';
  try {
    const result = await api('/api/provider', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({provider_id: currentProviderId || null, name: $('#providerName').value, protocol: $('#providerProtocol').value, base_url: $('#providerUrl').value, model: $('#providerModel').value, api_key: $('#providerKey').value}) });
    currentProviderId = result.provider_id || currentProviderId;
    await api('/api/provider/test', { method: 'POST', headers: {'Content-Type':'application/json'}, body: '{}' });
    node.textContent = '连接测试成功'; await loadProviders(); await checkHealth();
  } catch (error) { node.textContent = '连接失败：' + error.message; }
});
$('#clearProviderKey').addEventListener('click', async () => {
  const providerId = currentProviderId || $('#providerSelect').value;
  const node = $('#providerResult');
  if (!providerId) { node.textContent = '\u8bf7\u5148\u9009\u62e9\u5df2\u4fdd\u5b58\u7684\u4f9b\u5e94\u5546'; return; }
  if (!window.confirm('\u786e\u5b9a\u6e05\u9664\u5f53\u524d\u4f9b\u5e94\u5546\u7684\u5bc6\u94a5\u5f15\u7528\u5417\uff1f\u6e05\u9664\u540e\u9700\u8981\u91cd\u65b0\u8f93\u5165\u5bc6\u94a5\u624d\u80fd\u8c03\u7528\u6a21\u578b\u3002')) return;
  try {
    await api('/api/provider/clear-key', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({provider_id: providerId}) });
    $('#providerKey').value = '';
    node.textContent = '\u5bc6\u94a5\u5df2\u6e05\u9664\uff0c\u8bf7\u91cd\u65b0\u8f93\u5165';
    await loadProviders(); await checkHealth();
  } catch (error) { node.textContent = '\u6e05\u9664\u5bc6\u94a5\u5931\u8d25\uff1a' + error.message; }
});
$('#providerSelect').addEventListener('change', () => {
  currentProviderId = $('#providerSelect').value;
  const provider = providerCatalog.find(item => item.id === currentProviderId);
  if (!provider) {
    $('#providerName').value = ''; $('#providerProtocol').value = 'openai_compatible'; $('#providerUrl').value = ''; $('#providerModel').value = ''; $('#providerKey').value = '';
    return;
  }
  $('#providerName').value = provider.name || '';
  $('#providerProtocol').value = provider.protocol || 'openai_compatible';
  $('#providerUrl').value = provider.base_url || '';
  $('#providerModel').value = provider.model || '';
  $('#providerKey').value = '';
});
$('#switchProvider').addEventListener('click', async () => {
  if (!currentProviderId) return;
  try {
    const result = await api('/api/providers/switch', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({provider_id: currentProviderId}) });
    $('#providerResult').textContent = `已切换：${result.provider?.model || currentProviderId}`;
    await loadProviders(); await checkHealth();
  } catch (error) { $('#providerResult').textContent = '切换失败：' + error.message; }
});
async function loadCards() {
  try {
    const result = await api('/api/cards');
    $('#cards').innerHTML = result.cards?.length ? result.cards.map(card => `<article class="card-row"><strong>${esc(card.name)}</strong><small>${esc(card.applicable_document || '通用')} · ${esc(card.source || '未注明来源')} · ${card.confirmed ? '已确认' : '待确认'}</small><p>${esc(card.content)}</p><small>步骤：${(card.steps || []).map(esc).join('；') || '待补充'}</small></article>`).join('') : '<p class="muted">还没有写法卡。</p>';
  } catch (error) { $('#cards').innerHTML = `<p class="error-text">${esc(error.message)}</p>`; }
}
async function loadAudit() {
  try {
    const query = caseId() ? `?case_id=${encodeURIComponent(caseId())}` : '';
    const result = await api('/api/audit' + query);
    const statusLabels = {success: '成功', failed: '失败', blocked: '阻断'};
    $('#auditLog').innerHTML = result.events?.length ? result.events.map(event => { const label = event.event_type?.includes('web_search') ? '网页检索' : '外部模型调用'; return `<article class="card-row"><strong>${label} · ${esc(statusLabels[event.status] || event.status)}</strong><small>${esc(event.created_at)} · 任务 ${esc(event.task_id || '未关联')} · ${esc(event.provider || '未命名供应商')} · ${esc(event.model || '未注明模型')}</small><p>材料 ${esc(event.material_count)} 条 · 耗时 ${esc(event.duration_ms)} ms${event.error ? ` · ${esc(event.error)}` : ''}</p></article>`; }).join('') : '<p class="muted">当前范围没有外发调用记录。</p>';
  } catch (error) { $('#auditLog').innerHTML = `<p class="error-text">审计日志加载失败：${esc(error.message)}</p>`; }
}
$('#refreshAudit').addEventListener('click', loadAudit);
$('#refreshLawCode').addEventListener('click', loadLawCodeManifest);
$('#refreshLegalSkills').addEventListener('click', loadLegalSkills);
$('#refreshCards').addEventListener('click', loadCards);
$('#cardForm').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!$('#cardConfirmed').checked) return alert('请确认卡片不含私人案件事实');
  const split = (value) => value.split(/[,，]/).map(item => item.trim()).filter(Boolean);
  try {
    await api('/api/cards', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({
      name: $('#cardName').value.trim(), content: $('#cardContent').value.trim(), source: $('#cardSource').value.trim(),
      applicable_document: $('#cardDoc').value.trim(), issues: split($('#cardIssues').value), steps: split($('#cardSteps').value), forbidden: split($('#cardForbidden').value), confirmed: true
    }) });
    event.target.reset(); await loadCards();
  } catch (error) { alert(error.message); }
});
(async function init() {
  if (initialDemoMode) {
    await setDemoMode(true);
    return;
  }
  await initFormalMode();
})();
