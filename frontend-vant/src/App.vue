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

      <section class="workspace-section import-section">
        <div class="section-heading"><div><span class="eyebrow">02 · IMPORT</span><h2>导入本地资料</h2></div><van-tag type="primary">PDF · Word · TXT · MD</van-tag></div>
        <van-cell-group inset>
          <van-cell title="上传方式" label="大文件会自动分批发送，避免 macOS 浏览器一次请求过大" />
          <van-cell title="资料可见性" :value="formalImportVisibility === 'private' ? `${currentCaseName}（私人）` : '公开资料库'" is-link @click="formalImportVisibilityVisible = true" />
        </van-cell-group>
        <div class="action-row import-actions">
          <van-button type="primary" plain :loading="formalImporting" @click="openFormalFilePicker">{{ demoMode ? '模拟导入文件' : '选择文件' }}</van-button>
          <van-button type="primary" plain :loading="formalImporting" @click="openFormalFolderPicker">{{ demoMode ? '模拟导入文件夹' : '选择文件夹' }}</van-button>
        </div>
        <input ref="formalFileInput" class="native-file-input" type="file" multiple accept=".pdf,.docx,.txt,.md,.markdown" @change="onFormalFileSelected" />
        <input ref="formalFolderInput" class="native-file-input" type="file" webkitdirectory directory multiple @change="onFormalFolderSelected" />
        <van-action-sheet v-model:show="formalImportVisibilityVisible" :actions="formalImportVisibilityActions" title="选择资料可见性" @select="selectFormalImportVisibility" />
        <van-loading v-if="formalImporting" size="24px" vertical>正在读取并导入资料…</van-loading>
        <van-cell-group v-if="formalImportResult" inset class="import-result"><van-cell title="导入结果" :value="formalImportResult" /></van-cell-group>
      </section>

      <section class="workspace-section wechat-section">
        <div class="section-heading"><div><span class="eyebrow">02 · MINI PROGRAM</span><h2>导入微信小程序</h2></div><van-tag type="success">源码安全解析</van-tag></div>
        <van-cell-group inset>
          <van-cell title="导入边界" label="仅保存 WXML、WXSS、JS、TS、JSON 等源码文本和项目配置，不执行代码" />
          <van-cell title="资料可见性" :value="wechatVisibility === 'private' ? `${currentCaseName}（私人）` : '公开资料库'" is-link @click="wechatVisibilityVisible = true" />
        </van-cell-group>
        <div class="action-row wechat-actions">
          <van-button type="primary" plain :loading="wechatImporting" @click="openWechatZipPicker">{{ demoMode ? '模拟导入 ZIP' : '选择 ZIP 源码包' }}</van-button>
          <van-button type="primary" plain :loading="wechatImporting" @click="openWechatFolderPicker">{{ demoMode ? '模拟导入文件夹' : '选择项目文件夹' }}</van-button>
        </div>
        <input ref="wechatZipInput" class="native-file-input" type="file" accept=".zip,.wxapkg" @change="onWechatZipSelected" />
        <input ref="wechatFolderInput" class="native-file-input" type="file" webkitdirectory directory multiple @change="onWechatFolderSelected" />
        <van-action-sheet v-model:show="wechatVisibilityVisible" :actions="wechatVisibilityActions" title="选择资料可见性" @select="selectWechatVisibility" />
        <van-loading v-if="wechatImporting" size="24px" vertical>正在解析小程序源码…</van-loading>
        <van-cell-group v-if="wechatResult" inset class="wechat-result">
          <van-cell title="导入结果" :value="wechatResult.project?.name || '微信小程序项目'" />
          <van-cell title="项目 AppID" :value="wechatResult.project?.appid || '未提供'" />
          <van-cell title="页面与源码" :value="`${wechatResult.summary?.pages || 0} 个页面 · ${wechatResult.summary?.source_files || 0} 个源码文件`" />
          <van-cell title="已写入资料" :value="`${wechatResult.counts?.imported || 0} 个新增 · ${wechatResult.counts?.versioned || 0} 个新版本`" />
          <van-cell v-if="wechatResult.skipped?.length" title="跳过的文件" :value="`${wechatResult.skipped.length} 个`" label="图片、依赖目录和 wxapkg 会明确列出原因，不会被执行或误导入" />
          <van-cell v-for="item in (wechatResult.skipped || []).slice(0, 3)" :key="`${item.filename}-${item.reason}`" :title="item.filename || '未命名文件'" :label="item.reason" />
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
        <van-tab title="法律技能">
          <van-cell-group inset class="tab-panel skill-panel">
            <van-cell title="高价值技能" :label="`从 Legal-Skills-Chinese 精选 ${skills.length} 项，选择后会进入研究方法上下文`" :value="`${selectedSkillIds.length} 项已选`" />
            <div class="skill-options">
              <van-cell v-for="skill in skills" :key="skill.id" clickable @click="toggleSkill(skill.id)">
                <template #title><div class="skill-title">{{ skill.name }} <van-tag type="primary" plain>{{ skill.stage }}</van-tag></div></template>
                <template #label><span>{{ skill.description }}</span><small class="skill-use">{{ skill.use }}</small></template>
                <template #value><van-button size="mini" plain type="primary" @click.stop="openSkill(skill)">方法</van-button></template>
                <template #right-icon><van-checkbox :model-value="selectedSkillIds.includes(skill.id)" @click.stop="toggleSkill(skill.id)" /></template>
              </van-cell>
            </div>
            <van-empty v-if="!skills.length" image="default" description="技能目录暂不可用" />
          </van-cell-group>
        </van-tab>
        <van-tab title="外发审计"><van-cell-group inset class="tab-panel"><van-cell v-for="event in auditEvents" :key="`${event.title}-${event.meta}`" :title="event.title" :label="event.meta"><template #value>{{ event.detail }}</template></van-cell><van-empty v-if="!auditEvents.length" image="default" description="尚未发生外发调用" /></van-cell-group></van-tab>
      </van-tabs>
      <van-popup v-model:show="skillDetailVisible" position="bottom" round :style="{ padding: '20px' }">
        <div v-if="activeSkill" class="skill-detail">
          <div class="section-heading"><div><span class="eyebrow">SKILL METHOD</span><h2>{{ activeSkill.name }}</h2></div><van-tag type="primary">{{ activeSkill.stage }}</van-tag></div>
          <p>{{ activeSkill.description }}</p>
          <van-divider content-position="left">适用方式</van-divider>
          <p>{{ activeSkill.use }}</p>
          <van-divider content-position="left">验收要点</van-divider>
          <ul><li v-for="check in activeSkill.checks" :key="check">{{ check }}</li></ul>
        </div>
      </van-popup>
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
const externalAllowed = ref(false); const webSearch = ref(false); const externalConfirmed = ref(false); const externalManifest = ref([]); const researchPlan = ref([]); const researching = ref(false); const researchResult = ref(null); const activeTab = ref(0); const selectedSkillIds = ref([]); const auditEvents = ref([]); const importedExtra = ref(false); const skillDetailVisible = ref(false); const activeSkill = ref(null); const skillsLoading = ref(false);
const providerPickerVisible = ref(false); const providerCatalog = ref([]); const activeProviderId = ref(''); const providerName = ref(''); const providerProtocol = ref('openai_compatible'); const providerUrl = ref(''); const providerModel = ref(''); const providerKey = ref(''); const providerStatus = ref(''); const providerTesting = ref(false);
const formalFileInput = ref(null); const formalFolderInput = ref(null); const formalImportVisibility = ref('public'); const formalImportVisibilityVisible = ref(false); const formalImporting = ref(false); const formalImportResult = ref('');
const wechatZipInput = ref(null); const wechatFolderInput = ref(null); const wechatVisibility = ref('public'); const wechatVisibilityVisible = ref(false); const wechatImporting = ref(false); const wechatResult = ref(null); const wechatMockImported = ref(false);
const mockDocuments = [{ title: '劳动合同（2023-03-01）', category: '合同文件', source: '用户导入', version: 'v1', text: '约定岗位、绩效目标和解除条件。' }, { title: '解除通知（2024-06-28）', category: '通知文件', source: '用户导入', version: 'v1', text: '载明解除理由、送达时间和补偿安排。' }, { title: '绩效沟通记录（2024-06-15）', category: '证据材料', source: '用户导入', version: 'v2', text: '包含改进要求、沟通时间和员工回复。' }];
const mockSearchHits = [{ title: '解除通知（2024-06-28）', location: '第 2 段', source: '劳动合同解除争议', text: '解除通知载明了解除理由，但未显示送达回执。' }, { title: '绩效沟通记录（2024-06-15）', location: '第 4 段', source: '劳动合同解除争议', text: '记录显示曾提出改进要求，员工回复了具体情况。' }];
const featuredSkills = [{ id: 'legal-element-extraction', name: '法律要素提取', stage: '事实整理', description: '把材料拆成主体、行为、时间、证据与法律效果，减少事实遗漏。', use: '先做事实底稿，再进入法源和风险判断。', checks: ['主体、行为和时间都有出处', '区分原文事实与用户推测', '缺失信息保留待核标记'] }, { id: 'dispute-issue-identification', name: '争点识别', stage: '问题聚焦', description: '从事实、证据和法律关系中提炼真正需要回答的争点。', use: '把宽泛问题改写成可检索、可证明的研究问题。', checks: ['每个争点都有事实基础', '区分事实问题、法律问题和程序问题', '排除与案件无关的枝节'] }, { id: 'evidence-evaluation', name: '证据评价', stage: '证据审查', description: '围绕真实性、合法性、关联性和证明力形成审查清单。', use: '对每个结论标出支持证据、反方证据和证据缺口。', checks: ['明确证据来源和版本', '说明证明力强弱与原因', '不把摘要当作原始证据'] }, { id: 'evidence-argument-chain', name: '证据论证链', stage: '论证组织', description: '把事实、证据、规则和结论连成可回查的论证链。', use: '适合研究意见、答辩提纲和反方审查。', checks: ['每个结论可以回查到材料', '标明中间推理步骤', '同时列出相反解释'] }, { id: 'legal-norm-validity-check', name: '法规范效力核查', stage: '法源核验', description: '按施行日期、效力层级、修订状态和适用范围核对法源。', use: '在引用法律条文前先确认它在案件日期有效。', checks: ['核对案件日期与施行期间', '区分现行、历史和失效文本', '无法确认时标为待查'] }, { id: 'legal-interpretation-argument', name: '法律解释论证', stage: '规范解释', description: '结合文义、体系和目的解释，说明为何选择某种规范含义。', use: '处理条文歧义、规则冲突和事实难以直接对应的案件。', checks: ['先给出文义范围', '说明体系和目的依据', '保留存在分歧的解释路径'] }, { id: 'strategic-risk-prioritization', name: '风险优先级排序', stage: '行动排序', description: '按发生概率、影响程度和可控性排序风险与应对动作。', use: '把长风险清单转成下一步可以执行的行动列表。', checks: ['区分高概率与高影响风险', '每个高风险项有应对动作', '说明判断依据和信息缺口'] }, { id: 'multi-document-summarization', name: '多文档综合', stage: '材料整合', description: '跨文档合并异同、时间线、冲突和共同结论，避免只读单份材料。', use: '适合合同、通知、沟通记录和案例材料的整体梳理。', checks: ['标出不同文档的冲突', '保留文件名、版本和定位', '区分共同事实与单方陈述'] }];
const skills = ref(featuredSkills);
const caseActions = computed(() => caseOptions.value.map((item) => ({ name: item.name, value: item.id }))); const currentCaseName = computed(() => caseOptions.value.find((item) => item.id === currentCase.value)?.name || '公开资料库'); const selectedSkillName = computed(() => skills.value.filter((item) => selectedSkillIds.value.includes(item.id)).map((item) => item.name).join('、') || '未选择额外技能'); const providerActions = computed(() => providerCatalog.value.map((item) => ({ name: `${item.name} · ${item.model}`, value: item.id }))); const activeProviderName = computed(() => providerCatalog.value.find((item) => item.id === activeProviderId.value)?.name || (activeProviderId.value ? '当前供应商' : '新建供应商配置')); const providerConfigured = computed(() => Boolean(providerCatalog.value.find((item) => item.id === activeProviderId.value)?.configured));
const wechatVisibilityActions = computed(() => [{ name: '公开资料库', value: 'public' }, { name: `${currentCaseName.value}（私人）`, value: 'private', disabled: !currentCase.value }]);
const formalImportVisibilityActions = computed(() => [{ name: '公开资料库', value: 'public' }, { name: `${currentCaseName.value}（私人）`, value: 'private', disabled: !currentCase.value }]);

async function api(path, options = {}) { const response = await fetch(backend + path, { cache: 'no-store', ...options }); const type = response.headers.get('content-type') || ''; const body = type.includes('json') ? await response.json() : await response.arrayBuffer(); if (!response.ok || (body && body.ok === false)) throw new Error(body?.error || `HTTP ${response.status}`); return body; }
async function loadProviders() { const result = await api('/api/providers'); providerCatalog.value = result.providers || []; activeProviderId.value = result.active_provider_id || ''; const active = providerCatalog.value.find((item) => item.id === activeProviderId.value); if (active) { providerName.value = active.name || ''; providerProtocol.value = active.protocol || 'openai_compatible'; providerUrl.value = active.base_url || ''; providerModel.value = active.model || ''; } }
async function loadSkills() { if (demoMode.value) { skills.value = featuredSkills; return; } skillsLoading.value = true; try { const result = await api('/api/legal-skills'); const catalog = new Map((result.skills || []).map((item) => [item.id, item])); skills.value = featuredSkills.map((item) => ({ ...item, sourceDescription: catalog.get(item.id)?.description || '' })); } catch (_error) { skills.value = featuredSkills; } finally { skillsLoading.value = false; } }
function toggleSkill(skillId) { selectedSkillIds.value = selectedSkillIds.value.includes(skillId) ? selectedSkillIds.value.filter((id) => id !== skillId) : [...selectedSkillIds.value, skillId]; }
function openSkill(skill) { activeSkill.value = skill; skillDetailVisible.value = true; }
async function saveAndTestProvider() { if (!providerUrl.value.trim() || !providerModel.value.trim()) return showToast('请填写 API 地址和模型名'); providerTesting.value = true; providerStatus.value = '正在保存并测试…'; try { const result = await api('/api/provider', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider_id: activeProviderId.value || null, name: providerName.value, protocol: providerProtocol.value, base_url: providerUrl.value, model: providerModel.value, api_key: providerKey.value }) }); activeProviderId.value = result.provider_id || activeProviderId.value; await api('/api/provider/test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); providerStatus.value = '连接测试成功'; providerKey.value = ''; await loadProviders(); await loadLive(); } catch (error) { providerStatus.value = `连接失败：${error.message}`; } finally { providerTesting.value = false; } }
async function clearProviderKey() { if (!activeProviderId.value) return showToast('请先选择已保存供应商'); providerStatus.value = '正在清除密钥…'; try { await api('/api/provider/clear-key', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider_id: activeProviderId.value }) }); providerKey.value = ''; providerStatus.value = '密钥已清除，重新测试前需要输入'; await loadProviders(); await loadLive(); } catch (error) { providerStatus.value = `清除失败：${error.message}`; } }
async function selectProvider(action) { activeProviderId.value = action.value; providerPickerVisible.value = false; providerStatus.value = ''; const active = providerCatalog.value.find((item) => item.id === activeProviderId.value); if (active) { providerName.value = active.name || ''; providerProtocol.value = active.protocol || 'openai_compatible'; providerUrl.value = active.base_url || ''; providerModel.value = active.model || ''; providerKey.value = ''; } try { await api('/api/providers/switch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ provider_id: activeProviderId.value }) }); await loadProviders(); await loadLive(); } catch (error) { providerStatus.value = `切换失败：${error.message}`; } }
function resetDemo() { documents.value = [...mockDocuments]; searchHits.value = []; externalManifest.value = []; researchPlan.value = []; researchResult.value = null; auditEvents.value = []; importedExtra.value = false; formalImportResult.value = ''; wechatMockImported.value = false; wechatResult.value = null; skills.value = featuredSkills; statusText.value = '演示模式'; }
async function loadLive() { statusText.value = '连接中…'; try { const documentsPath = `/api/documents${currentCase.value ? `?case_id=${encodeURIComponent(currentCase.value)}` : ''}`; const auditPath = `/api/audit${currentCase.value ? `?case_id=${encodeURIComponent(currentCase.value)}` : ''}`; const [health, cases, docs, audit] = await Promise.all([api('/api/health'), api('/api/cases'), api(documentsPath), api(auditPath)]); statusText.value = health.provider?.configured ? `后端已连接 · ${health.provider.model}` : '后端已连接 · 外部模型未配置'; caseOptions.value = [{ id: '', name: '公开资料库' }, ...(cases.cases || [])]; documents.value = docs.documents || []; auditEvents.value = (audit.events || []).map((event) => ({ title: event.event_type?.includes('web_search') ? '网页检索' : '外部模型调用', meta: `${event.created_at} · ${event.provider || '未命名供应商'} · ${event.model || '未注明模型'}`, detail: `${event.status} · ${event.material_count || 0} 条材料` })); await loadProviders(); await loadSkills(); } catch (error) { statusText.value = `正式模式暂不可用 · ${error.message}`; } }
function updateModeUrl(enabled) { const url = new URL(window.location.href); if (enabled) url.searchParams.set('demo', '1'); else url.searchParams.delete('demo'); window.history.replaceState({}, '', url); }
watch(demoMode, async (enabled) => { updateModeUrl(enabled); if (enabled) resetDemo(); else await loadLive(); });
async function selectCase(action) { currentCase.value = action.value || ''; casePickerVisible.value = false; if (!demoMode.value) await loadLive(); }
function importMockDocument() { if (!demoMode.value) return loadLive(); if (!importedExtra.value) { documents.value.push({ title: '补充证据清单（模拟）', category: '补充材料', source: '刚刚导入', version: 'v1', text: '新增一份用于观察资料补充的模拟材料。' }); importedExtra.value = true; showToast('模拟导入成功'); } else showToast('资料已经导入'); }
function selectFormalImportVisibility(action) { formalImportVisibility.value = action.value; formalImportVisibilityVisible.value = false; }
function openFormalFilePicker() { if (demoMode.value) return importMockDocument(); formalFileInput.value?.click(); }
function openFormalFolderPicker() { if (demoMode.value) return importMockDocument(); formalFolderInput.value?.click(); }
function splitBase64Batches(files, limit = 24 * 1024 * 1024) { const batches = []; let batch = []; let size = 2; for (const file of files) { const estimate = (file.content_base64 || '').length + (file.filename || '').length + 64; if (batch.length && size + estimate > limit) { batches.push(batch); batch = []; size = 2; } batch.push(file); size += estimate; } if (batch.length) batches.push(batch); return batches; }
async function importFormalFiles(fileList) { const files = Array.from(fileList || []); if (!files.length) return; formalImporting.value = true; formalImportResult.value = ''; try { const prepared = []; for (const file of files) prepared.push(await filePayload(file)); const counts = {}; let importedItems = 0; for (const batch of splitBase64Batches(prepared)) { const result = await api('/api/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ files: batch, case_id: currentCase.value || null, visibility: formalImportVisibility.value }) }); for (const key of ['imported', 'versioned', 'duplicate', 'failed']) counts[key] = (counts[key] || 0) + (result.counts?.[key] || 0); importedItems += (result.items || []).length; } formalImportResult.value = `导入 ${counts.imported || 0} 份，新增版本 ${counts.versioned || 0} 份，重复 ${counts.duplicate || 0} 份，失败 ${counts.failed || 0} 份。`; showToast(`导入完成，共处理 ${importedItems} 份`); await loadLive(); } catch (error) { formalImportResult.value = `导入失败：${error.message}`; showToast(`导入失败：${error.message}`); } finally { formalImporting.value = false; if (formalFileInput.value) formalFileInput.value.value = ''; if (formalFolderInput.value) formalFolderInput.value.value = ''; } }
function onFormalFileSelected(event) { importFormalFiles(event.target.files); }
function onFormalFolderSelected(event) { importFormalFiles(event.target.files); }
function selectWechatVisibility(action) { wechatVisibility.value = action.value; wechatVisibilityVisible.value = false; }
function openWechatZipPicker() { if (demoMode.value) return simulateWechatImport(); wechatZipInput.value?.click(); }
function openWechatFolderPicker() { if (demoMode.value) return simulateWechatImport(); wechatFolderInput.value?.click(); }
function encodeBase64(buffer) { const bytes = new Uint8Array(buffer); let binary = ''; const chunkSize = 0x8000; for (let index = 0; index < bytes.length; index += chunkSize) binary += String.fromCharCode(...bytes.subarray(index, index + chunkSize)); return btoa(binary); }
async function filePayload(file) { return { filename: file.webkitRelativePath || file.name, content_base64: encodeBase64(await file.arrayBuffer()) }; }
async function importWechatFiles(fileList) { const files = Array.from(fileList || []); if (!files.length) return; const totalSize = files.reduce((sum, file) => sum + (file.size || 0), 0); if (totalSize > 25 * 1024 * 1024) return showToast('小程序源码总大小不能超过 25 MB'); wechatImporting.value = true; try { const payload = []; for (const file of files.slice(0, 300)) payload.push(await filePayload(file)); const result = await api('/api/wechat-miniprogram/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ files: payload, case_id: currentCase.value || null, visibility: wechatVisibility.value }) }); wechatResult.value = result; await loadLive(); showToast(`小程序导入完成，新增 ${result.counts?.imported || 0} 份资料`); } catch (error) { showToast(`小程序导入失败：${error.message}`); } finally { wechatImporting.value = false; if (wechatZipInput.value) wechatZipInput.value.value = ''; if (wechatFolderInput.value) wechatFolderInput.value.value = ''; } }
function onWechatZipSelected(event) { importWechatFiles(event.target.files); }
function onWechatFolderSelected(event) { importWechatFiles(event.target.files); }
function simulateWechatImport() { if (wechatMockImported.value) return showToast('小程序演示资料已经导入'); documents.value.push({ title: '微信小程序项目概览 · 劳动争议助手', category: '微信小程序源码', source: '微信小程序导入', version: 'v1', text: '包含 2 个页面、4 个源码文件，图片和 wxapkg 已按安全边界跳过。' }); wechatMockImported.value = true; wechatResult.value = { ok: true, project: { name: '劳动争议助手', appid: 'wx-demo-legal' }, summary: { pages: 2, source_files: 4, skipped_files: 2 }, counts: { imported: 5, versioned: 0 }, skipped: [{ filename: 'assets/logo.png', reason: '图片、字体和其他二进制资源不参与文本导入' }, { filename: 'app.wxapkg', reason: '编译包暂不解析，请提供开发者工具导出的源码项目' }] }; showToast('已导入模拟小程序项目'); }
async function search() { const text = searchQuery.value.trim(); if (!text) return; if (demoMode.value) { searchHits.value = mockSearchHits.filter((hit) => `${hit.title}${hit.text}`.includes(text)); return; } try { const result = await api('/api/search', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q: text, case_id: currentCase.value || null }) }); searchHits.value = result.hits || []; } catch (error) { showToast(`检索失败：${error.message}`); } }
function selectedMaterials() { const items = [...searchHits.value]; if (webSearch.value) items.push(...webHits.value); return items.map((item, index) => ({ ...item, passage_id: item.passage_id || `vant_${index + 1}` })); }
async function previewExternal() { if (!externalConfirmed.value) return showToast('请先确认外发范围'); if (demoMode.value) { externalManifest.value = selectedMaterials(); return showToast(`已生成 ${externalManifest.value.length} 条模拟材料`); } try { const result = await api('/api/research/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: question.value, case_id: currentCase.value || null, external_allowed: true, external_confirmed: true, web_search: webSearch.value, skill_ids: selectedSkillIds.value }) }); externalManifest.value = result.materials || []; } catch (error) { showToast(`预览失败：${error.message}`); } }
function generatePlan() { const skillSteps = skills.value.filter((skill) => selectedSkillIds.value.includes(skill.id)).map((skill, index) => ({ id: `K${String(index + 1).padStart(2, '0')}`, name: skill.name, note: skill.use })); researchPlan.value = [{ id: 'S00', name: '固定案件边界', note: `当前案件 · ${currentCaseName.value}` }, { id: 'S01', name: '核对法源和版本', note: '等待查看当前版本和网页提示' }, { id: 'S02', name: '整理事实与证据', note: `使用 ${documents.value.length} 份本地资料` }, { id: 'S05', name: '争点和反方审查', note: '检查解除理由、送达和证据留痕' }, ...skillSteps, { id: 'S08', name: '引用和质量复核', note: '输出待核清单和回查位置' }]; }
async function startResearch() { if (externalAllowed.value && !externalConfirmed.value) return showToast('请先确认外发范围'); if (externalAllowed.value && !externalManifest.value.length) { await previewExternal(); return showToast('请先核对拟外发材料，再次点击开始研究'); } researching.value = true; generatePlan(); try { if (demoMode.value) { await new Promise((resolve) => setTimeout(resolve, 500)); researchResult.value = { answer: `研究意见（模拟）\n\n一、程序和证据\n解除通知已经说明解除理由，但当前模拟材料没有显示送达回执。绩效沟通记录可以支持曾有改进要求，但仍需核对原始记录和签收情况。\n\n二、风险提示\n建议补充送达凭证、绩效目标确认记录和员工回复原文。网页摘要只提供检索方向，不能替代有效法源。\n\n三、复核结论\n当前结论仅供用户或律师复核。${webSearch.value ? '网页检索已开启，2 条网页摘要已标记为待核实。' : '本次未启用网页检索。'}\n使用的技能：${selectedSkillName.value}`, citations: [...mockSearchHits, ...(webSearch.value ? webHits.value : [])] }; auditEvents.value = [{ title: '外部模型调用 · 成功（模拟）', meta: '刚刚 · Vant Demo · demo-model', detail: `${externalManifest.value.length || 2} 条材料 · 1,280 ms` }, ...(webSearch.value ? [{ title: '网页检索 · 成功（模拟）', meta: '刚刚 · DuckDuckGo · 模拟网页检索', detail: '2 条材料 · 420 ms' }] : [])]; return; } const result = await api('/api/research', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: question.value, case_id: currentCase.value || null, external_allowed: externalAllowed.value, external_confirmed: externalConfirmed.value, web_search: webSearch.value, skill_ids: selectedSkillIds.value, external_material_ids: externalManifest.value.map((item) => item.passage_id).filter(Boolean) }) }); researchResult.value = { answer: result.task?.answer || '', citations: result.task?.citations || [] }; await loadLive(); } catch (error) { showToast(`研究失败：${error.message}`); } finally { researching.value = false; } }
function exportDraft() { showToast('Demo：这里会生成 Word 草稿'); }
function goClassic() { const url = new URL('../classic.html', window.location.href); if (query.get('backend')) url.searchParams.set('backend', query.get('backend')); window.location.assign(url.toString()); }
onMounted(() => { if (demoMode.value) resetDemo(); else loadLive(); });
</script>
