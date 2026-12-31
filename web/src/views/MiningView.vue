<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { apiClient, isRequestCanceled, normalizeApiFailure } from '../api/client'
import type { MiningIdentity, MiningResponse } from '../api/types'

const result = ref<MiningResponse | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)
const selectedSeries = ref('')
const correlationPage = ref(1)
const pageSize = 30
const periods = [{ key: 'discovery', label: '发现期' }, { key: 'later', label: '后续期' }] as const
let controller: AbortController | null = null
let request = 0
const analysis = computed(() => result.value?.status === 'ready' ? result.value.analysis : null)
const included = computed(() => analysis.value?.coverage.filter(item => item.included) ?? [])
const exclusions = computed(() => analysis.value?.coverage.filter(item => !item.included) ?? [])
const identityMap = computed(() => new Map(analysis.value?.coverage.map(item => [item.series_id, item])))
const rules = computed(() => (analysis.value?.rules ?? []).filter(rule => !selectedSeries.value
  || rule.antecedent.series_id === selectedSeries.value || rule.consequent.series_id === selectedSeries.value))
const correlations = computed(() => (analysis.value?.correlations ?? []).filter(pair => !selectedSeries.value
  || pair.left_series_id === selectedSeries.value || pair.right_series_id === selectedSeries.value)
  .slice().sort((left, right) => (right.discovery_r === null ? -1 : Math.abs(right.discovery_r))
    - (left.discovery_r === null ? -1 : Math.abs(left.discovery_r))))
const correlationPages = computed(() => Math.max(1, Math.ceil(correlations.value.length / pageSize)))
const visibleCorrelations = computed(() => correlations.value.slice((correlationPage.value - 1) * pageSize, correlationPage.value * pageSize))
watch(selectedSeries, () => { correlationPage.value = 1 })

function numeric(value: number | null | undefined, digits = 3): string {
  return value === null || value === undefined ? '不可计算' : value.toFixed(digits)
}
function percent(value: number | null | undefined, fraction = false): string {
  return value === null || value === undefined ? '不可计算' : `${(value * (fraction ? 100 : 1)).toFixed(1)}%`
}
function historyLink(identity: MiningIdentity): string {
  return `/prices?herb=${identity.herb_id}&series=${identity.api_series_id}`
}
function seriesLink(id: string): string {
  const identity = identityMap.value.get(id)
  return identity ? historyLink(identity) : '/prices'
}
function identityText(identity: MiningIdentity): string {
  return `${identity.source} · ${identity.market} · ${identity.origin} · ${identity.specification}`
}
function seriesText(id: string): string {
  const identity = identityMap.value.get(id)
  return identity ? identityText(identity) : id
}
function seriesName(id: string): string {
  return identityMap.value.get(id)?.herb ?? id
}
async function load(): Promise<void> {
  const current = ++request
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  result.value = null
  error.value = null
  selectedSeries.value = ''
  correlationPage.value = 1
  try {
    const response = await apiClient.get<MiningResponse>('/mining', { signal: controller.signal })
    if (current === request) result.value = response.data
  } catch (failure: unknown) {
    if (current === request && !isRequestCanceled(failure)) error.value = normalizeApiFailure(failure).message
  } finally {
    if (current === request) loading.value = false
  }
}
onMounted(() => { void load() })
onBeforeUnmount(() => { request += 1; controller?.abort() })
</script>

<template>
  <section class="mining-page">
    <header class="page-heading">
      <p class="eyebrow">月度价格研究</p>
      <h1>关联分析</h1>
      <p>查看固定品规的波动分组，以及药材在同月涨跌中的共现关系。</p>
      <a href="/research?tab=classic">查看月度模型对比与多维异常筛查 →</a>
    </header>

    <p v-if="loading" class="panel status-panel" role="status">正在加载关联分析结果…</p>
    <div v-else-if="error" class="panel status-panel" role="alert">
      <p>{{ error }}</p><button data-retry type="button" @click="load">重新加载</button>
    </div>
    <div v-else-if="result && result.status !== 'ready'" class="panel status-panel" role="status">
      <h2>{{ result.status === 'preparing' ? '分析结果正在准备中' : '分析结果暂时不可用' }}</h2>
      <p>{{ result.message }}</p><button data-retry type="button" @click="load">重新加载</button>
    </div>

    <template v-else-if="analysis">
      <section class="panel snapshot" aria-label="快照与分析范围">
        <div class="section-heading"><h2>同一快照，两段观察</h2><span class="tag">探索性描述</span></div>
        <p class="muted">快照日期 {{ analysis.as_of }} · 数据截至 {{ analysis.data_as_of ?? '暂无报价' }}</p>
        <div class="summary-grid">
          <div class="summary-item"><span>发现期</span><strong>{{ analysis.discovery_period.start }} 至 {{ analysis.discovery_period.end ?? '暂无完整月份' }}</strong><small>{{ analysis.discovery_period.common_months.length }} 个共同月份 · 用于选样、分组与规则发现</small></div>
          <div class="summary-item"><span>后续检查期</span><strong>{{ analysis.later_period.start }} 至 {{ analysis.later_period.end ?? '暂无完整月份' }}</strong><small>{{ analysis.later_period.common_months.length }} 个共同月份 · 固定分组中心与原规则复核</small></div>
          <div class="summary-item"><span>研究范围</span><strong>{{ included.length }} 味入选 / {{ analysis.coverage.length }} 味主序列</strong><small>发现期至少 {{ analysis.method.discovery_min_returns }} 个有效月收益</small></div>
        </div>
        <p>月收益来自相邻、每天都有报价的完整日历月。缺月保留缺口，未结束月份不参与；两期各用入选序列共有的有效月份。</p>
        <div v-if="exclusions.length" class="exclusions" data-exclusions>
          <h3>未纳入分析的主序列</h3>
          <p v-for="item in exclusions" :key="item.series_id"><RouterLink :to="historyLink(item)">{{ item.herb }}</RouterLink>：{{ item.reason }}<small>{{ identityText(item) }} · 发现期 {{ item.discovery_n }} 个有效月收益</small></p>
        </div>
        <details><summary>查看共同月份与研究边界</summary>
          <p>发现期月份：{{ analysis.discovery_period.common_months.join('、') || '暂无' }}</p>
          <p>后续期月份：{{ analysis.later_period.common_months.join('、') || '暂无' }}</p>
          <p v-for="notice in analysis.notices" :key="notice">{{ notice }}</p>
          <p class="muted">分析批次 {{ analysis.batch_id }}</p>
        </details>
        <p class="boundary">这是当前修订快照的探索性描述。后续年份此前已查看，不是未接触测试集；同期关系不表示因果关系，也不能用于领先预测。</p>
      </section>

      <section class="panel" data-clusters aria-label="月度波动分组">
        <div class="section-heading"><h2>月度波动分组</h2><span class="tag">KMeans</span></div>
        <p>以发现期的月收益均值、月收益波动率和大幅涨跌占比聚类，先对特征标准化。波动率为月收益的总体标准差；大幅涨跌指绝对月收益达到 {{ analysis.method.association.change_threshold_pct }}%。</p>
        <div v-if="analysis.clusters.status === 'ready'" class="cluster-summary">
          <p><strong>{{ analysis.clusters.selected_k }} 个分组</strong><span>发现期轮廓系数 {{ numeric(analysis.clusters.silhouette) }}</span></p>
          <p><strong>{{ percent(analysis.clusters.stability_fraction, true) }}</strong><span>后续分组变化比例</span></p>
        </div>
        <p v-else class="empty" role="status">当前样本不足以形成合格分组。</p>
        <p class="muted">后续期使用发现期固定的标准化参数与中心重新归组。分组变化比例描述跨时期稳定性，不是预测准确率；后续共同月份少于 {{ analysis.method.later_min_common_months }} 个时不分配后续分组。</p>
        <details class="candidate-details"><summary>候选分组数与轮廓系数</summary>
          <p>在每组至少 {{ analysis.method.kmeans.min_cluster_size }} 味的有效候选中，取轮廓系数最高者，同分取较小分组数。该系数描述组内紧密与组间分离程度，越高通常越清晰。</p>
          <div class="table-scroll"><table><thead><tr><th>候选 k</th><th>轮廓系数</th><th>最小组人数</th><th>是否合格</th></tr></thead><tbody>
            <tr v-for="candidate in analysis.clusters.candidates" :key="candidate.k"><td>{{ candidate.k }}</td><td>{{ numeric(candidate.silhouette) }}</td><td>{{ candidate.min_size }}</td><td>{{ candidate.status === 'valid' ? '合格' : candidate.reason || '不合格' }}</td></tr>
          </tbody></table></div>
        </details>
        <div class="cluster-groups">
          <article v-for="profile in analysis.clusters.profiles" :key="profile.cluster" class="cluster-card">
            <div class="section-heading"><h3>分组 {{ profile.cluster }}</h3><span class="tag">{{ profile.size }} 味药材</span></div>
            <p class="muted">发现期组均值：收益 {{ percent(profile.mean_return_pct) }} · 波动率 {{ percent(profile.volatility_pct) }} · 大幅涨跌占比 {{ percent(profile.large_change_fraction, true) }}</p>
            <div class="table-scroll" tabindex="0" :aria-label="`分组 ${profile.cluster} 成员特征，可横向滚动`"><table class="member-table">
              <thead><tr><th>药材与固定品规</th><th>发现期特征</th><th>后续期特征</th><th>后续分组</th></tr></thead>
              <tbody><tr v-for="member in analysis.clusters.members.filter(item => item.cluster === profile.cluster)" :key="member.series_id" :data-member="member.series_id">
                <td class="identity-cell"><RouterLink :to="historyLink(member)">{{ member.herb }}</RouterLink><small>{{ identityText(member) }}</small><small>{{ member.unit_status === 'unknown' ? '单位未知' : member.unit || '单位未说明' }}</small></td>
                <td><span>月收益均值 {{ percent(member.discovery.mean_return_pct) }}</span><span>波动率 {{ percent(member.discovery.volatility_pct) }}</span><span>大幅涨跌占比 {{ percent(member.discovery.large_change_fraction, true) }}</span><small>{{ member.discovery.n }} 个有效月份</small></td>
                <td v-if="member.later"><span>月收益均值 {{ percent(member.later.mean_return_pct) }}</span><span>波动率 {{ percent(member.later.volatility_pct) }}</span><span>大幅涨跌占比 {{ percent(member.later.large_change_fraction, true) }}</span><small>{{ member.later.n }} 个有效月份</small></td><td v-else>暂无后续特征</td>
                <td><span v-if="member.later_cluster !== null" class="tag" :class="{ changed: member.later_cluster !== member.cluster }">分组 {{ member.later_cluster }}{{ member.later_cluster !== member.cluster ? ' · 已变化' : ' · 保持' }}</span><span v-else>未分配</span></td>
              </tr></tbody>
            </table></div>
          </article>
        </div>
      </section>

      <section class="panel" aria-label="同期关联规则">
        <div class="section-heading"><h2>同月涨跌的关联规则</h2><span class="tag">{{ analysis.method.association.algorithm }}</span></div>
        <p>一笔交易代表一个共同月份。涨幅 ≥ {{ analysis.method.association.change_threshold_pct }}% 记为上涨，跌幅 ≤ −{{ analysis.method.association.change_threshold_pct }}% 记为下跌，空交易月份也计入分母。</p>
        <p class="muted">初始阈值：发现期支持度 ≥ {{ percent(analysis.method.association.min_support, true) }}、置信度 ≥ {{ percent(analysis.method.association.min_confidence, true) }}、提升度 ≥ {{ numeric(analysis.method.association.min_lift, 2) }}。后续期复核原规则，不重新选规则或改阈值。</p>
        <div class="filter-bar"><label for="mining-herb">筛选药材<select id="mining-herb" v-model="selectedSeries" aria-label="筛选药材"><option value="">全部入选药材</option><option v-for="item in included" :key="item.series_id" :value="item.series_id">{{ item.herb }}</option></select></label><p>同时筛选下方规则与相关系数 · {{ rules.length }} 条规则</p></div>
        <p class="explanation">支持度 = 共同发生月数 / 全部共同月份；置信度 = 共同发生月数 / 前件发生月数；提升度 = 置信度 / 后件发生比例。箭头表示条件频率的方向，不表示时间先后或价格传导。</p>
        <p v-if="!analysis.rules.length" class="empty" role="status">未发现达到初始阈值的同期规则。</p>
        <p v-else-if="!rules.length" class="empty" role="status">当前药材没有符合筛选的同期规则。</p>
        <div v-else class="rule-list">
          <article v-for="rule in rules" :key="`${rule.antecedent.series_id}-${rule.antecedent.direction}-${rule.consequent.series_id}-${rule.consequent.direction}`" class="rule-card" data-rule>
            <div class="rule-heading"><h3><RouterLink :to="seriesLink(rule.antecedent.series_id)" :title="seriesText(rule.antecedent.series_id)">{{ rule.antecedent.herb }} {{ rule.antecedent.direction === 'up' ? '上涨' : '下跌' }}</RouterLink><span class="rule-arrow" aria-label="同月条件关联">→</span><RouterLink :to="seriesLink(rule.consequent.series_id)" :title="seriesText(rule.consequent.series_id)">{{ rule.consequent.herb }} {{ rule.consequent.direction === 'up' ? '上涨' : '下跌' }}</RouterLink></h3><span class="tag">后续{{ rule.later_meets_thresholds ? '仍达阈值' : '未达阈值' }}</span></div>
            <div class="table-scroll" tabindex="0" aria-label="发现期与后续期规则指标，可横向滚动"><table class="rule-table"><thead><tr><th>观察期</th><th>支持度</th><th>置信度</th><th>提升度</th><th>共同 / 总月数</th><th>前件月数</th><th>后件月数</th></tr></thead><tbody>
              <tr v-for="period in periods" :key="period.key"><th scope="row">{{ period.label }}</th><td>{{ percent(rule[period.key].support, true) }}</td><td>{{ percent(rule[period.key].confidence, true) }}</td><td>{{ numeric(rule[period.key].lift) }}</td><td>{{ rule[period.key].joint_n }} / {{ rule[period.key].n }}</td><td>{{ rule[period.key].antecedent_n }}</td><td>{{ rule[period.key].consequent_n }}</td></tr>
            </tbody></table></div>
          </article>
        </div>
        <p class="muted">规则顺序沿用发现期结果。分母为零的指标显示“不可计算”；后续未达阈值不等同于证明不存在关系。</p>
      </section>

      <section class="panel" aria-label="同期收益相关系数">
        <div class="section-heading"><h2>同期收益相关系数</h2><span class="tag">Pearson</span></div>
        <p>按发现期相关系数的绝对值由高到低排列，保留正负方向。后续值仅用于对照，常数序列或样本不足时显示“不可计算”。</p>
        <p class="muted">{{ selectedSeries ? `当前药材：${seriesName(selectedSeries)}` : '全部入选药材' }} · {{ correlations.length }} 对序列 · 使用上方药材筛选。点击药材查看同序列历史价格。</p>
        <div v-if="correlations.length" class="table-scroll" tabindex="0" aria-label="相关系数明细，可横向滚动"><table class="correlation-table"><thead><tr><th>药材 A</th><th>药材 B</th><th>发现期 r</th><th>后续期 r</th><th>发现 / 后续月数</th></tr></thead><tbody>
          <tr v-for="pair in visibleCorrelations" :key="`${pair.left_series_id}-${pair.right_series_id}`" data-correlation><td><RouterLink :to="seriesLink(pair.left_series_id)" :title="seriesText(pair.left_series_id)">{{ seriesName(pair.left_series_id) }}</RouterLink><small>{{ seriesText(pair.left_series_id) }}</small></td><td><RouterLink :to="seriesLink(pair.right_series_id)" :title="seriesText(pair.right_series_id)">{{ seriesName(pair.right_series_id) }}</RouterLink><small>{{ seriesText(pair.right_series_id) }}</small></td><td>{{ numeric(pair.discovery_r) }}</td><td>{{ numeric(pair.later_r) }}</td><td>{{ pair.discovery_n }} / {{ pair.later_n }}</td></tr>
        </tbody></table></div>
        <p v-else class="empty" role="status">当前条件没有可展示的相关系数。</p>
        <nav v-if="correlationPages > 1" class="pagination" aria-label="相关系数分页"><button type="button" :disabled="correlationPage === 1" @click="correlationPage -= 1">上一页</button><span>第 {{ correlationPage }} / {{ correlationPages }} 页</span><button type="button" :disabled="correlationPage === correlationPages" @click="correlationPage += 1">下一页</button></nav>
      </section>
    </template>
  </section>
</template>

<style scoped>
.mining-page { display: grid; gap: 24px; min-width: 0; padding-bottom: 32px; }
.page-heading { padding: 8px 0 4px; }
.eyebrow { margin: 0 0 8px; color: var(--color-primary-dark); font-size: 13px; font-weight: 600; letter-spacing: .08em; }
h1 { margin: 0 0 12px; font-size: clamp(28px, 4vw, 38px); letter-spacing: -.04em; }
h2 { margin: 0; font-size: 21px; line-height: 1.5; letter-spacing: -.02em; }
h3 { margin: 0; font-size: 16px; line-height: 1.6; }
p { margin: 10px 0; line-height: 1.85; font-size: 14px; }
.page-heading > p:last-child, .muted, small { color: var(--color-muted-strong); }
.panel { min-width: 0; padding: 26px; border: 1px solid var(--color-line); border-radius: var(--radius-xl); background: var(--color-surface); }
.section-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
.tag { display: inline-block; width: fit-content; padding: 3px 9px; border-radius: var(--radius-sm); color: var(--color-primary-dark); background: var(--color-primary-soft); font-size: 12px; white-space: nowrap; }
.tag.changed { color: #795a21; background: var(--color-gold-soft); }
.summary-grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 16px; margin: 22px 0; }
.summary-item { display: flex; flex-direction: column; gap: 8px; padding: 18px; border-radius: var(--radius-lg); background: var(--color-surface-soft); }
.summary-item > span { color: var(--color-muted-strong); font-size: 13px; }
.summary-item strong { font-size: 17px; line-height: 1.5; font-weight: 600; }
small { display: block; font-size: 12px; line-height: 1.65; }
.exclusions { margin-top: 20px; padding: 16px 18px; border: 1px solid var(--color-line); border-radius: var(--radius-md); }
.exclusions p { margin-bottom: 0; }
a { color: var(--color-primary-dark); text-underline-offset: 3px; }
.boundary { margin: 20px 0 0; padding: 14px 18px; border-left: 3px solid var(--color-primary-light); background: var(--color-primary-soft); color: var(--color-ink-2); }
details { margin-top: 16px; }
details p { overflow-wrap: anywhere; }
summary { width: fit-content; color: var(--color-primary-dark); font-size: 14px; cursor: pointer; line-height: 1.8; }
.cluster-summary { display: flex; flex-wrap: wrap; gap: 24px 48px; margin: 18px 0; }
.cluster-summary p { display: flex; flex-direction: column; margin: 0; }
.cluster-summary strong { font-size: 25px; font-weight: 600; }
.cluster-summary span { font-size: 13px; color: var(--color-muted-strong); }
.cluster-groups { display: grid; gap: 20px; margin-top: 24px; }
.cluster-card, .rule-card { min-width: 0; border: 1px solid var(--color-line); border-radius: var(--radius-lg); padding: 18px; }
.table-scroll { width: 100%; max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
table { border-collapse: collapse; width: 100%; text-align: left; font-size: 13px; font-variant-numeric: tabular-nums; }
th { padding: 12px; color: var(--color-muted-strong); font-weight: 500; background: var(--color-surface-soft); }
td { padding: 14px 12px; border-top: 1px solid var(--color-line); vertical-align: top; line-height: 1.8; }
td > span { display: block; }
.member-table { min-width: 760px; }
.member-table .identity-cell { width: 30%; }
.member-table .identity-cell a { font-weight: 600; font-size: 14px; }
.member-table td:not(:first-child) { white-space: nowrap; }
.candidate-details table { min-width: 460px; }
.filter-bar { display: flex; align-items: end; flex-wrap: wrap; gap: 14px 24px; padding: 18px; margin: 20px 0; background: var(--color-surface-soft); border-radius: var(--radius-md); }
.filter-bar label { display: flex; flex-direction: column; gap: 8px; color: var(--color-muted-strong); font-size: 13px; }
select { width: 200px; padding: 9px 12px; border: 1px solid var(--color-line-strong); border-radius: var(--radius-control); background: var(--color-surface); color: var(--color-ink); font: inherit; }
.filter-bar p { margin: 0; color: var(--color-muted-strong); }
.explanation { margin-bottom: 20px; }
.rule-list { display: grid; gap: 14px; }
.rule-heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
.rule-heading h3 { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.rule-heading a { text-decoration: none; }
.rule-arrow { color: var(--color-muted); }
.rule-table { min-width: 680px; }
.rule-table td, .rule-table th { white-space: nowrap; }
.correlation-table { min-width: 740px; }
.correlation-table td:nth-child(-n+2) { width: 28%; }
.empty { padding: 22px 16px; text-align: center; color: var(--color-muted-strong); background: var(--color-surface-soft); border-radius: var(--radius-md); }
.status-panel { padding: 36px 26px; }
button { border: 1px solid var(--color-line-strong); border-radius: var(--radius-control); padding: 8px 14px; color: var(--color-primary-dark); background: var(--color-surface); font: inherit; font-size: 13px; cursor: pointer; }
button:disabled { cursor: default; color: var(--color-muted); opacity: .6; }
.pagination { display: flex; align-items: center; justify-content: center; gap: 16px; margin-top: 20px; font-size: 13px; }
@media (max-width: 960px) { .summary-grid { grid-template-columns: 1fr 1fr; } .summary-item:last-child { grid-column: 1 / -1; } }
@media (max-width: 600px) {
  .mining-page { gap: 18px; }
  .panel { padding: 18px 14px; }
  .summary-grid { grid-template-columns: 1fr; gap: 10px; }
  .summary-item:last-child { grid-column: auto; }
  .summary-item { padding: 14px; }
  .cluster-card, .rule-card { padding: 14px 10px; }
  .cluster-summary { gap: 20px; }
  .filter-bar { padding: 14px; }
  .filter-bar label, select { width: 100%; }
  .rule-heading h3 { font-size: 14px; gap: 8px; }
  h2 { font-size: 19px; }
}
</style>
