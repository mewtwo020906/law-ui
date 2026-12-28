(function () {
const documents = [
  { title: '劳动合同（2023-03-01）', category: '合同文件', source: '用户导入', version: 'v1', text: '约定岗位、绩效目标和解除条件。' },
  { title: '解除通知（2024-06-28）', category: '通知文件', source: '用户导入', version: 'v1', text: '载明解除理由、送达时间和补偿安排。' },
  { title: '绩效沟通记录（2024-06-15）', category: '证据材料', source: '用户导入', version: 'v2', text: '包含改进要求、沟通时间和员工回复。' },
];
const searchHits = [
  { title: '解除通知（2024-06-28）', location: '第 2 段', source: '劳动合同解除争议', text: '解除通知载明了解除理由，但未显示送达回执。' },
  { title: '绩效沟通记录（2024-06-15）', location: '第 4 段', source: '劳动合同解除争议', text: '记录显示曾提出改进要求，员工回复了具体情况。' },
];
const webHits = [
  { title: '最高人民法院劳动争议相关司法解释说明', location: '网页结果 1', source: 'DuckDuckGo', url: 'https://example.test/labor-law', text: '网页摘要用于提示核查方向，不能替代原文和现行法核验。' },
  { title: '人力资源和社会保障部政策问答', location: '网页结果 2', source: 'DuckDuckGo', url: 'https://example.test/hr-policy', text: '网页摘要显示了程序和证据留痕方面的常见审查要点。' },
];
const skills = [
  { id: 'legal-element-extraction', name: '法律要素提取', description: '从非结构化材料中提取事实、主体、行为、时间和法律效果。' },
  { id: 'evidence-evaluation', name: '证据评价', description: '围绕真实性、合法性、关联性和证明力形成审查清单。' },
  { id: 'deductive-reasoning', name: '演绎推理', description: '将规范、事实和结论组织为可复核的 P-F-C 推理链。' },
  { id: 'legal-risk-assessment', name: '法律风险评估', description: '按发生概率和影响程度整理风险点与应对建议。' },
];
let importedExtra = false;
let externalManifest = [];
let currentStep = 1;

const $ = (selector) => document.querySelector(selector);
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
}
function setStep(step) {
  currentStep = Math.max(currentStep, step);
  document.querySelectorAll('[data-demo-step]').forEach((node) => node.classList.toggle('active', Number(node.dataset.demoStep) <= currentStep));
}
function renderDocuments() {
  const items = importedExtra ? [...documents, { title: '补充证据清单（模拟）', category: '补充材料', source: '刚刚导入', version: 'v1', text: '新增一份用于观察重复和版本提示的模拟材料。' }] : documents;
  $('#demoDocuments').innerHTML = items.map((doc) => `<div class="document-row"><strong>${esc(doc.title)}</strong><span>${esc(doc.category)} · ${esc(doc.source)} · ${esc(doc.version)}</span><small>${esc(doc.text)}</small></div>`).join('');
}
function renderSearch(items = []) {
  $('#demoSearchResult').innerHTML = items.length ? items.map((hit) => `<article class="hit"><div class="hit-head"><strong>${esc(hit.title)}</strong><span>${esc(hit.location)}</span></div><p>${esc(hit.text)}</p><small>${esc(hit.source)}</small></article>`).join('') : '<p class="muted">输入“解除”“绩效”或“送达”查看模拟命中。</p>';
}
function selectedSkill() {
  return document.querySelector('[data-demo-skill]:checked');
}
function renderSkills() {
  $('#demoSkills').innerHTML = skills.map((skill) => `<label class="legal-skill-option"><input type="radio" name="demoSkill" data-demo-skill value="${esc(skill.id)}"><span><strong>${esc(skill.name)}</strong><small>${esc(skill.description)}</small></span></label>`).join('');
  document.querySelectorAll('[data-demo-skill]').forEach((node) => node.addEventListener('change', () => {
    document.querySelectorAll('.legal-skill-option').forEach((item) => item.classList.remove('demo-skill-selected'));
    node.closest('.legal-skill-option').classList.add('demo-skill-selected');
    const skill = skills.find((item) => item.id === node.value);
    $('#demoSkillPreview').innerHTML = `<strong>${esc(skill.name)}</strong><p>${esc(skill.description)}</p><small>模拟状态：将在研究计划和模型上下文中显示。</small>`;
  }));
}
function selectedMaterials() {
  const items = [...searchHits];
  if ($('#demoWebSearch').checked) items.push(...webHits);
  return items;
}
function renderExternalManifest() {
  if (!$('#demoExternal').checked) return;
  const materials = selectedMaterials();
  externalManifest = materials.map((item, index) => ({ ...item, passage_id: `demo_${index + 1}` }));
  const node = $('#demoExternalManifest');
  node.hidden = false;
  node.innerHTML = `<strong>本次拟发送 ${materials.length} 条材料</strong><ol>${materials.map((item, index) => `<li><strong>${esc(item.title)} · ${esc(item.location)}</strong><span>${esc(item.source)} · ${item.source === 'DuckDuckGo' ? '网页摘要，待核实' : '本地资料'}</span><p>${esc(item.text)}</p></li>`).join('')}</ol>`;
  $('#demoExternalNotice').classList.add('demo-confirmed');
  setStep(2);
}
function renderPlan() {
  const selected = selectedSkill();
  const skillText = selected ? `已选择技能：${selected.closest('label').querySelector('strong').textContent}` : '未选择额外技能';
  $('#demoPlanResult').hidden = false;
  $('#demoPlanResult').innerHTML = `<div class="plan-head"><strong>模拟研究计划</strong><span class="muted">${esc(skillText)}</span></div><ol class="step-list"><li><strong>S00 固定案件边界</strong><span class="step-status completed">completed</span><small>公开资料库 · 劳动合同解除争议</small></li><li><strong>S01 核对法源和版本</strong><span class="step-status pending">pending</span><small>等待查看当前版本和网页提示</small></li><li><strong>S02 整理事实与证据</strong><span class="step-status pending">pending</span><small>使用 3 份本地资料</small></li><li><strong>S05 争点和反方审查</strong><span class="step-status pending">pending</span><small>检查解除理由、送达和证据留痕</small></li><li><strong>S08 引用和质量复核</strong><span class="step-status pending">pending</span><small>输出待核清单和回查位置</small></li></ol>`;
  setStep(2);
}
function renderAudit() {
  $('#demoAuditLog').innerHTML = `<article class="card-row demo-audit-success"><strong>网页检索 · 成功（模拟）</strong><small>刚刚 · DuckDuckGo · 模拟网页检索</small><p>材料 2 条 · 耗时 420 ms</p></article><article class="card-row demo-audit-success"><strong>外部模型调用 · 成功（模拟）</strong><small>刚刚 · OpenAI 兼容模型 · demo-model</small><p>材料 ${externalManifest.length || 2} 条 · 耗时 1,280 ms</p></article>`;
}
function renderResearchResult() {
  const selected = selectedSkill();
  const skillName = selected ? selected.closest('label').querySelector('strong').textContent : '未选择额外技能';
  const webText = $('#demoWebSearch').checked ? '网页检索已开启，2 条网页摘要已标记为待核实。' : '本次未启用网页检索。';
  $('#demoResearchResult').hidden = false;
  $('#demoResearchResult').innerHTML = `<div class="demo-result-head"><strong>completed_with_warnings · 模拟结果</strong><button class="button-link" type="button" id="demoExport">下载 Word（模拟）</button></div><div class="demo-answer">研究意见（模拟）\n\n一、程序和证据\n解除通知已经说明解除理由，但当前模拟材料没有显示送达回执。绩效沟通记录可以支持曾有改进要求，但仍需核对原始记录和签收情况。\n\n二、风险提示\n建议补充送达凭证、绩效目标确认记录和员工回复原文。网页摘要只提供检索方向，不能替代有效法源。\n\n三、复核结论\n当前结论仅供用户或律师复核。${webText}\n使用的技能：${skillName}</div><p class="notice">citation_status：pending · guard_status：passed · model_call_status：success（模拟）</p><h3>引用与原文回查</h3>${searchHits.map((hit, index) => `<article class="demo-citation"><strong>[${index + 1}] ${esc(hit.title)} · ${esc(hit.location)}</strong><p>${esc(hit.text)}</p><small>本地资料 · 待核实：请回读保存的原文</small></article>`).join('')}${$('#demoWebSearch').checked ? `<h3>网页摘要（待核实）</h3>${webHits.map((hit, index) => `<article class="demo-citation"><strong>[W${index + 1}] ${esc(hit.title)}</strong><p>${esc(hit.text)}</p><small>${esc(hit.url)} · 网页摘要待核实</small></article>`).join('')}` : ''}`;
  $('#demoExport').addEventListener('click', () => alert('Demo：这里会生成 Word 草稿，当前没有真实文件。'));
  $('#caseState').textContent = '已生成模拟研究结果，等待人工复核';
  renderAudit();
  setStep(3);
}
function initDemoMode() {
  if (document.documentElement.dataset.demoInitialized === '1') return true;
  if (!$('#demoCase')) return false;
$('#demoCase').addEventListener('change', () => { $('#caseState').textContent = '已选择，等待研究'; $('#demoResearchResult').hidden = true; });
$('#demoImport').addEventListener('click', () => { importedExtra = true; renderDocuments(); $('#demoImportResult').hidden = false; $('#demoImportResult').textContent = '模拟导入成功：新增 1 份资料。'; setStep(2); });
$('#demoSearchForm').addEventListener('submit', (event) => { event.preventDefault(); const query = $('#demoSearchInput').value.trim(); const items = searchHits.filter((hit) => `${hit.title}${hit.text}`.includes(query) || !query); renderSearch(items); setStep(2); });
$('#demoExternal').addEventListener('change', () => { const enabled = $('#demoExternal').checked; $('#demoExternalNotice').hidden = !enabled; $('#demoConfirmWrap').hidden = !enabled; $('#demoExternalManifest').hidden = true; externalManifest = []; });
$('#demoWebSearch').addEventListener('change', () => { $('#demoExternalManifest').hidden = true; externalManifest = []; });
$('#demoPreviewExternal').addEventListener('click', () => { if (!$('#demoConfirmed').checked) { alert('Demo：请先勾选外发确认，再预览材料。'); return; } renderExternalManifest(); });
$('#demoPlan').addEventListener('click', renderPlan);
$('#demoResearch').addEventListener('click', () => {
  if ($('#demoExternal').checked && !$('#demoConfirmed').checked) return alert('Demo：请先确认外发范围。');
  if ($('#demoExternal').checked && !externalManifest.length) { renderExternalManifest(); return alert('Demo：请先核对材料清单，再次点击开始研究。'); }
  $('#demoResearch').disabled = true; $('#demoResearch').textContent = '模拟研究中…'; renderPlan();
  setTimeout(() => { renderResearchResult(); $('#demoResearch').disabled = false; $('#demoResearch').textContent = '重新运行模拟研究'; }, 550);
});
$('#demoConfirmed').addEventListener('change', () => { $('#demoExternalNotice').classList.toggle('demo-confirmed', $('#demoConfirmed').checked); });
$('#resetDemo').addEventListener('click', () => window.location.reload());
  renderDocuments(); renderSearch(); renderSkills(); setStep(1);
  document.documentElement.dataset.demoInitialized = '1';
  return true;
}
window.initDemoMode = initDemoMode;
if ($('#demoCase')) initDemoMode();
})();
