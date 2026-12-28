<template>
  <div class="vant-page">
    <van-nav-bar title="法律研究工作台" left-text="Law UI" @click-left="goClassic">
      <template #right><van-tag type="primary">Vant Vue</van-tag></template>
    </van-nav-bar>

    <main class="vant-content">
      <van-notice-bar left-icon="info-o" :type="demoMode ? 'warning' : 'primary'" :text="demoMode ? '演示模式：所有资料、研究结果和审计事件均为模拟数据。' : statusText" />
      <van-cell-group inset class="mode-cell-group">
        <van-cell title="演示模式" label="切换后可以先观察完整流程，正式模式继续使用本机后端">
          <template #right-icon><van-switch v-model="demoMode" size="22" aria-label="演示模式" /></template>
        </van-cell>
      </van-cell-group>

      <section class="hero-panel">
        <div><span class="eyebrow">VANT WEB WORKBENCH</span><h1>把资料、研究和引用放在同一个案件空间里</h1><p>先选案件，再查看资料，最后生成一份带出处、可人工复核的研究草稿。</p></div>
        <van-button plain type="primary" size="small" @click="goClassic">打开完整工具</van-button>
      </section>

      <section class="workspace-section">
        <div class="section-heading"><div><span class="eyebrow">01 · WORKSPACE</span><h2>当前案件</h2></div><van-tag type="success">{{ currentCaseName }}</van-tag></div>
        <van-cell-group inset>
          <van-cell title="案件" :value="currentCaseName" is-link @click="casePickerVisible = true" />
          <van-cell title="资料数量" :value="`${documents.length} 份本地资料 · ${webHits.length} 条网页摘要`" />
        </van-cell-group>
        <van-action-sheet v-model:show="casePickerVisible" :actions="caseActions" title="选择案件" @select="selectCase" />
      </section>

      <section class="workspace-section">
        <div class="section-heading"><div><span class="eyebrow">02 · MATERIALS</span><h2>已保存资料</h2></div><van-button size="small" type="primary" plain @click="importMockDocument">{{ demoMode ? '模拟导入' : '刷新资料' }}</van-button></div>
        <van-cell-group inset>
          <van-cell v-for="document in documents" :key="document.title" :title="document.title" :label="`${document.category} · ${document.source} · ${document.version}`"><template #value>{{ document.text }}</template></van-cell>
          <van-empty v-if="!documents.length" image="default" description="暂无资料" />
        </van-cell-group>
      </section>

      <section class="workspace-section">
        <div class="section-heading"><div><span class="eyebrow">03 · SEARCH</span><h2>原文检索</h2></div></div>
        <van-search v-model="searchQuery" placeholder="例如：解除通知、绩效或送达" show-action @search="search"><template #action><span @click="search">检索</span></template></van-search>
        <van-cell-group v-if="searchHits.length" inset>
          <van-cell v-for="hit in searchHits" :key="`${hit.title}-${hit.location}`" :title="hit.title" :label="`${hit.location} · ${hit.source}`"><template #value>{{ hit.text }}</template></van-cell>
        </van-cell-group>
        <van-empty v-else image="search" description="还没有检索结果" />
      </section>

      <section class="workspace-section research-section">
        <div class="section-heading"><div><span class="eyebrow">04 · RESEARCH</span><h2>研究任务</h2></div><van-tag :type="externalAllowed ? 'warning' : 'default'">{{ externalAllowed ? '外发已开启' : '本机资料' }}</van-tag></div>
        <van-cell-group inset>
          <van-cell title="允许外部模型" label="开启后需要确认拟发送材料范围"><template #right-icon><van-switch v-model="externalAllowed" size="22" /></template></van-cell>
          <van-cell v-if="externalAllowed" title="允许网页检索" label="网页摘要仅作为待核材料"><template #right-icon><van-switch v-model="webSearch" size="22" /></template></van-cell>
          <van-cell v-if="externalAllowed" title="确认接收方、用途和材料范围"><template #right-icon><van-checkbox v-model="externalConfirmed" shape="square" aria-label="确认外发范围" /></template></van-cell>
          <van-field v-model="question" rows="4" autosize type="textarea" label="问题" placeholder="输入本次研究问题" maxlength="500" show-word-limit />
        </van-cell-group>
        <div class="action-row"><van-button plain type="primary" @click="generatePlan">生成研究计划</van-button><van-button v-if="externalAllowed" plain type="warning" @click="previewExternal">预览拟外发材料</van-button><van-button type="primary" :loading="researching" @click="startResearch">{{ researching ? '研究中…' : '开始研究' }}</van-button></div>

        <van-cell-group v-if="externalManifest.length" inset class="material-manifest">
          <van-cell title="拟发送材料" :value="`${externalManifest.length} 条`" />
          <van-cell v-for="item in externalManifest" :key="item.passage_id || item.title" :title="item.title" :label="`${item.location} · ${item.source}`"><template #value>{{ item.text }}</template></van-cell>
        </van-cell-group>
        <van-cell-group v-if="researchPlan.length" inset class="plan-group">
          <van-cell title="研究计划" :value="selectedSkillName" /><van-steps direction="vertical" :active="0"><van-step v-for="step in researchPlan" :key="step.id">{{ step.id }} {{ step.name }}<span class="step-note">{{ step.note }}</span></van-step></van-steps>
        </van-cell-group>
        <div v-if="researchResult" class="result-panel">
          <van-notice-bar type="warning" left-icon="warning-o" text="completed_with_warnings · 结果需要人工复核" /><div class="answer-block">{{ researchResult.answer }}</div><van-divider content-position="left">引用与原文回查</van-divider>
          <van-cell-group inset><van-cell v-for="(citation, index) in researchResult.citations" :key="`${citation.title}-${index}`" :title="`[${index + 1}] ${citation.title}`" :label="`${citation.location || '网页摘要'} · 待核实`"><template #value>{{ citation.text }}</template></van-cell></van-cell-group>
          <van-button block plain type="primary" class="export-button" @click="exportDraft">下载 Word（模拟）</van-button>
        </div>
      </section>

      <section class="workspace-section provider-section">
        <div class="section-heading"><div><span class="eyebrow">05 · MODEL</span><h2>模型设置</h2></div><van-tag :type="providerConfigured ? 'success' : 'default'">{{ providerConfigured ? '已配置' : '未配置' }}</van-tag></div>
        <van-notice-bar v-if="demoMode" type="warning" left-icon="info-o" text="演示模式不会保存或测试真实模型配置，请关闭演示模式后操作。" />
        <van-cell-group inset>
          <van-cell title="已保存供应商" :value="activeProviderName" is-link :disabled="demoMode" @click="providerPickerVisible = true" />
          <van-field v-model="providerName" label="服务名称" placeholder="例如：本地模型服务" :disabled="demoMode" />
          <van-field value="OpenAI 兼容" label="协议" readonly :disabled="demoMode" />
          <van-field v-model="providerUrl" label="API 地址" placeholder="https://…/v1" :disabled="demoMode" />
          <van-field v-model="providerModel" label="模型名" placeholder="例如：gpt-4o-mini" :disabled="demoMode" />
          <van-field v-model="providerKey" label="API Key" type="password" placeholder="只保存在当前后端进程内" :disabled="demoMode" />
        </van-cell-group>
        <div class="action-row provider-actions"><van-button type="primary" :loading="providerTesting" :disabled="demoMode" @click="saveAndTestProvider">保存并测试</van-button><van-button plain type="warning" :disabled="demoMode || !activeProviderId" @click="clearProviderKey">清除当前密钥</van-button></div>
        <p class="provider-status">{{ providerStatus || 'API Key 不会写入项目文件或导出文档。' }}</p>
        <van-action-sheet v-model:show="providerPickerVisible" :actions="providerActions" title="选择供应商" @select="selectProvider" />
      </section>

      <van-tabs v-model:active="activeTab" shrink>
        <van-tab title="法律技能"><van-radio-group v-model="selectedSkill" class="tab-panel"><van-cell-group inset><van-cell v-for="skill in skills" :key="skill.id" :title="skill.name" :label="skill.description" clickable @click="selectedSkill = skill.id"><template #right-icon><van-radio :name="skill.id" /></template></van-cell></van-cell-group></van-radio-group></van-tab>
        <van-tab title="外发审计"><van-cell-group inset class="tab-panel"><van-cell v-for="event in auditEvents" :key="`${event.title}-${event.meta}`" :title="event.title" :label="event.meta"><template #value>{{ event.detail }}</template></van-cell><van-empty v-if="!auditEvents.length" image="default" description="尚未发生外发调用" /></van-cell-group></van-tab>
      </van-tabs>
      <van-divider /><p class="footer-note">Vant Vue 核心界面 · {{ demoMode ? '模拟数据用于流程演示' : '正式模式连接本机 API' }} · 高级工具可从完整工作台进入</p>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue';
import { showToast } from 'vant';

const query = new URLSearchParams(window.location.search);
const backend = query.get('backend') || 'http://127.0.0.1:8765';
const demoMode = ref(query.get('demo') === '1');
const statusText = ref(demoMode.value ? '演示模式' : '连接中…');
const currentCase = ref('');
const casePickerVisible = ref(false);
const caseOptions = ref([{ id: '', name: '公开资料库' }, { id: 'labor-demo', name: '劳动合同解除争议（模拟）' }, { id: 'equity-demo', name: '公司股权转让审查（模拟）' }]);
const documents = ref([]); const searchQuery = ref(''); const searchHits = ref([]);
const webHits = ref([{ title: '最高人民法院劳动争议相关司法解释说明', location: '网页结果 1', source: 'DuckDuckGo', url: 'https://example.test/labor-law', text: '网页摘要用于提示核查方向，不能替代原文和现行法核验。' }, { title: '人力资源和社会保障部政策问答', location: '网页结果 2', source: 'DuckDuckGo', url: 'https://example.test/hr-policy', text: '网页摘要显示了程序和证据留痕方面的常见审查要点。' }]);
const question = ref('根据已保存的解除通知、绩效沟通记录和劳动合同，分析解除程序、证据完整性与经济补偿风险，形成一份带出处的研究意见。');
const externalAllowed = ref(false); const webSearch = ref(false); const externalConfirmed = ref(false); const externalManifest = ref([]); const researchPlan = ref([]); const researching = ref(false); const researchResult = ref(null); const activeTab = ref(0); const selectedSkill = ref(''); const auditEvents = ref([]); const importedExtra = ref(false);
const providerPickerVisible = ref(false); const providerCatalog = ref([]); const activeProviderId = ref(''); const providerName = ref(''); const providerProtocol = ref('openai_compatible'); const providerUrl = ref(''); const providerModel = ref(''); const providerKey = ref(''); const providerStatus = ref(''); const providerTesting = ref(false);
const mockDocuments = [{ title: '劳动合同（2023-03-01）', category: '合同文件', source: '用户导入', version: 'v1', text: '约定岗位、绩效目标和解除条件。' }, { title: '解除通知（2024-06-28）', category: '通知文件', source: '用户导入', version: 'v1', text: '载明解除理由、送达时间和补偿安排。' }, { title: '绩效沟通记录（2024-06-15）', category: '证据材料', source: '用户导入', version: 'v2', text: '包含改进要求、沟通时间和员工回复。' }];
const mockSearchHits = [{ title: '解除通知（2024-06-28）', location: '第 2 段', source: '劳动合同解除争议', text: '解除通知载明了解除理由，但未显示送达回执。' }, { title: '绩效沟通记录（2024-06-15）', location: '第 4 段', source: '劳动合同解除争议', text: '记录显示曾提出改进要求，员工回复了具体情况。' }];
const skills = [{ id: 'legal-element-extraction', name: '法律要素提取', description: '从非结构化材料中提取事实、主体、行为、时间和法律效果。' }, { id: 'evidence-evaluation', name: '证据评价', description: '围绕真实性、合法性、关联性和证明力形成审查清单。' }, { id: 'deductive-reasoning', name: '演绎推理', description: '将规范、事实和结论组织为可复核的 P-F-C 推理链。' }, { id: 'legal-risk-assessment', name: '法律风险评估', description: '按发生概率和影响程度整理风险点与应对建议。' }];
const caseActions = computed(() => caseOptions.value.map((item) => ({ name: item.name, value: item.id }))); const currentCaseName = computed(() => caseOptions.value.find((item) => item.id === currentCase.value)?.name || '公开资料库'); const selectedSkillName = computed(() => skills.find((item) => item.id === selectedSkill.value)?.name || '未选择额外技能'); const providerActions = computed(() => providerCatalog.value.map((item) => ({ name: `${item.name} · ${item.model}`, value: item.id }))); const activeProviderName = computed(() => providerCatalog.value.find((item) => item.id === activeProviderId.value)?.name || (activeProviderId.value ? '当前供应商' : '新建供应商配置')); const providerConfigured = computed(() => Boolean(providerCatalog.value.find((item) => item.id === activeProviderId.value)?.configured));

async function api(path, options = {}) { const response = await fetch(backend + path, { cache: 'no-store', ...options }); const type = response.headers.get('content-type') || ''; const body = type.includes('json') ? await response.json() : await response.arrayBuffer(); if (!response.ok || (body && body.ok === false)) throw new Error(body?.error || `HTTP ${response.status}`); return body; }
async function loadProviders() { const result = await api('/api/providers'); providerCatalog.value = result.providers || []; activeProviderId.value = result.active_provider_id || ''; const active = providerCatalog.value.find((item) => item.id === activeProviderId.value); if (active) { providerName.value = active.name || ''; providerProtocol.value = active.protocol || 'openai_compatible'; providerUrl.value = active.base_url || ''; providerModel.value = active.model || ''; } }
async function saveAndTestProvider() { if (!providerUrl.value.trim() || !providerModel.value.trim()) return showToast('请填写 API 地址和模型名'); providerTesting.value = true; providerStatus.value = '正在保存并测试…'; try { const result = await api('/api/provider', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider_id: activeProviderId.value || null, name: providerName.value, protocol: providerProtocol.value, base_url: providerUrl.value, model: providerModel.value, api_key: providerKey.value }) }); activeProviderId.value = result.provider_id || activeProviderId.value; await api('/api/provider/test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); providerStatus.value = '连接测试成功'; providerKey.value = ''; await loadProviders(); await loadLive(); } catch (error) { providerStatus.value = `连接失败：${error.message}`; } finally { providerTesting.value = false; } }
async function clearProviderKey() { if (!activeProviderId.value) return showToast('请先选择已保存供应商'); providerStatus.value = '正在清除密钥…'; try { await api('/api/provider/clear-key', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider_id: activeProviderId.value }) }); providerKey.value = ''; providerStatus.value = '密钥已清除，重新测试前需要输入'; await loadProviders(); await loadLive(); } catch (error) { providerStatus.value = `清除失败：${error.message}`; } }
async function selectProvider(action) { activeProviderId.value = action.value; providerPickerVisible.value = false; providerStatus.value = ''; const active = providerCatalog.value.find((item) => item.id === activeProviderId.value); if (active) { providerName.value = active.name || ''; providerProtocol.value = active.protocol || 'openai_compatible'; providerUrl.value = active.base_url || ''; providerModel.value = active.model || ''; providerKey.value = ''; } try { await api('/api/providers/switch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider_id: activeProviderId.value }) }); await loadProviders(); await loadLive(); } catch (error) { providerStatus.value = `切换失败：${error.message}`; } }
function resetDemo() { documents.value = [...mockDocuments]; searchHits.value = []; externalManifest.value = []; researchPlan.value = []; researchResult.value = null; auditEvents.value = []; importedExtra.value = false; statusText.value = '演示模式'; }
async function loadLive() { statusText.value = '连接中…'; try { const documentsPath = `/api/documents${currentCase.value ? `?case_id=${encodeURIComponent(currentCase.value)}` : ''}`; const auditPath = `/api/audit${currentCase.value ? `?case_id=${encodeURIComponent(currentCase.value)}` : ''}`; const [health, cases, docs, audit] = await Promise.all([api('/api/health'), api('/api/cases'), api(documentsPath), api(auditPath)]); statusText.value = health.provider?.configured ? `后端已连接 · ${health.provider.model}` : '后端已连接 · 外部模型未配置'; caseOptions.value = [{ id: '', name: '公开资料库' }, ...(cases.cases || [])]; documents.value = docs.documents || []; auditEvents.value = (audit.events || []).map((event) => ({ title: event.event_type?.includes('web_search') ? '网页检索' : '外部模型调用', meta: `${event.created_at} · ${event.provider || '未命名供应商'} · ${event.model || '未注明模型'}`, detail: `${event.status} · ${event.material_count || 0} 条材料` })); await loadProviders(); } catch (error) { statusText.value = `正式模式暂不可用 · ${error.message}`; } }
function updateModeUrl(enabled) { const url = new URL(window.location.href); if (enabled) url.searchParams.set('demo', '1'); else url.searchParams.delete('demo'); window.history.replaceState({}, '', url); }
watch(demoMode, async (enabled) => { updateModeUrl(enabled); if (enabled) resetDemo(); else await loadLive(); });
async function selectCase(action) { currentCase.value = action.value || ''; casePickerVisible.value = false; if (!demoMode.value) await loadLive(); }
function importMockDocument() { if (!demoMode.value) return loadLive(); if (!importedExtra.value) { documents.value.push({ title: '补充证据清单（模拟）', category: '补充材料', source: '刚刚导入', version: 'v1', text: '新增一份用于观察资料补充的模拟材料。' }); importedExtra.value = true; showToast('模拟导入成功'); } else showToast('资料已经导入'); }
async function search() { const text = searchQuery.value.trim(); if (!text) return; if (demoMode.value) { searchHits.value = mockSearchHits.filter((hit) => `${hit.title}${hit.text}`.includes(text)); return; } try { const result = await api('/api/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q: text, case_id: currentCase.value || null }) }); searchHits.value = result.hits || []; } catch (error) { showToast(`检索失败：${error.message}`); } }
function selectedMaterials() { const items = [...searchHits.value]; if (webSearch.value) items.push(...webHits.value); return items.map((item, index) => ({ ...item, passage_id: item.passage_id || `vant_${index + 1}` })); }
async function previewExternal() { if (!externalConfirmed.value) return showToast('请先确认外发范围'); if (demoMode.value) { externalManifest.value = selectedMaterials(); return showToast(`已生成 ${externalManifest.value.length} 条模拟材料`); } try { const result = await api('/api/research/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: question.value, case_id: currentCase.value || null, external_allowed: true, external_confirmed: true, web_search: webSearch.value }) }); externalManifest.value = result.materials || []; } catch (error) { showToast(`预览失败：${error.message}`); } }
function generatePlan() { researchPlan.value = [{ id: 'S00', name: '固定案件边界', note: `当前案件 · ${currentCaseName.value}` }, { id: 'S01', name: '核对法源和版本', note: '等待查看当前版本和网页提示' }, { id: 'S02', name: '整理事实与证据', note: `使用 ${documents.value.length} 份本地资料` }, { id: 'S05', name: '争点和反方审查', note: '检查解除理由、送达和证据留痕' }, { id: 'S08', name: '引用和质量复核', note: '输出待核清单和回查位置' }]; }
async function startResearch() { if (externalAllowed.value && !externalConfirmed.value) return showToast('请先确认外发范围'); if (externalAllowed.value && !externalManifest.value.length) { await previewExternal(); return showToast('请先核对拟外发材料，再次点击开始研究'); } researching.value = true; generatePlan(); try { if (demoMode.value) { await new Promise((resolve) => setTimeout(resolve, 500)); researchResult.value = { answer: `研究意见（模拟）\n\n一、程序和证据\n解除通知已经说明解除理由，但当前模拟材料没有显示送达回执。绩效沟通记录可以支持曾有改进要求，但仍需核对原始记录和签收情况。\n\n二、风险提示\n建议补充送达凭证、绩效目标确认记录和员工回复原文。网页摘要只提供检索方向，不能替代有效法源。\n\n三、复核结论\n当前结论仅供用户或律师复核。${webSearch.value ? '网页检索已开启，2 条网页摘要已标记为待核实。' : '本次未启用网页检索。'}\n使用的技能：${selectedSkillName.value}`, citations: [...mockSearchHits, ...(webSearch.value ? webHits.value : [])] }; auditEvents.value = [{ title: '外部模型调用 · 成功（模拟）', meta: '刚刚 · Vant Demo · demo-model', detail: `${externalManifest.value.length || 2} 条材料 · 1,280 ms` }, ...(webSearch.value ? [{ title: '网页检索 · 成功（模拟）', meta: '刚刚 · DuckDuckGo · 模拟网页检索', detail: '2 条材料 · 420 ms' }] : [])]; return; } const result = await api('/api/research', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: question.value, case_id: currentCase.value || null, external_allowed: externalAllowed.value, external_confirmed: externalConfirmed.value, web_search: webSearch.value, external_material_ids: externalManifest.value.map((item) => item.passage_id).filter(Boolean) }) }); researchResult.value = { answer: result.task?.answer || '', citations: result.task?.citations || [] }; await loadLive(); } catch (error) { showToast(`研究失败：${error.message}`); } finally { researching.value = false; } }
function exportDraft() { showToast('Demo：这里会生成 Word 草稿'); }
function goClassic() { const url = new URL('../classic.html', window.location.href); if (query.get('backend')) url.searchParams.set('backend', query.get('backend')); window.location.assign(url.toString()); }
onMounted(() => { if (demoMode.value) resetDemo(); else loadLive(); });
</script>
