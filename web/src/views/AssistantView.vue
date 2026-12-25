<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { apiClient, ApiFailure } from '../api/client'
import type { Answer, Coverage } from '../api/assistant'
import AnswerChart from '../components/AnswerChart.vue'
import { formatPrice } from '../lib/format-price'

const examples = [
  { label: '涨跌排行', text: '最近一个月哪些中药材跌幅最大？', icon: 'M4 5h16M4 12h11M4 19h6' },
  { label: '走势对比', text: '川芎和白术最近三个月的价格走势有什么不同？', icon: 'M3 17l6-8 5 4 7-9M3 8l6 6 5-1 7 6' },
  { label: '市场比价', text: '四个市场中，哪个市场的麦冬价格最低？', icon: 'M4 11v9h16v-9M3 10l2-6h14l2 6a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0M10 20v-5h4v5' },
  { label: '异动检测', text: '哪些药材近期出现了异常波动？', icon: 'M2 12h5l3-9 4 18 3-9h5' },
]
const titles = { up: '涨幅排行', down: '跌幅排行', market: '市场比价', anomaly: '异动检测', trend: '价格走势', help: '换个问法' }
const coverage = ref<Coverage>()
const input = ref<HTMLTextAreaElement>()
const question = ref('')
const submitted = ref('')
const answer = ref<Answer>()
const error = ref('')
const pending = ref(false)
const showHerbs = ref(false)
const history = ref<string[]>([])
const overview = new AbortController()
let controller: AbortController | undefined

onMounted(async () => {
  try {
    const { data } = await apiClient.get<Coverage>('/assistant', { signal: overview.signal })
    if (data.herbs) coverage.value = data
  } catch {
    if (!overview.signal.aborted) error.value = '暂时无法读取行情目录，请确认已启动本地毕业设计版。'
  }
})
onBeforeUnmount(() => { overview.abort(); controller?.abort() })

function reset() {
  controller?.abort()
  pending.value = showHerbs.value = false
  question.value = submitted.value = error.value = ''
  answer.value = undefined
  void nextTick(() => input.value?.focus())
}
async function ask(text: string) {
  const value = text.trim()
  if (!value || pending.value) return
  controller = new AbortController()
  const { signal } = controller
  pending.value = true
  showHerbs.value = false
  answer.value = undefined
  question.value = submitted.value = value
  error.value = ''
  window.scrollTo?.({ top: 0, behavior: 'instant' })
  try {
    const { data } = await apiClient.post<Answer>('/assistant', { question: value }, {
      signal, headers: { 'X-Herb-Client': 'web' }, timeout: 35000,
    })
    if (signal.aborted) return
    answer.value = data
    if (coverage.value && data.as_of) coverage.value.as_of = data.as_of
    if (data.intent !== 'help') history.value = [value, ...history.value.filter(q => q !== value)].slice(0, 6)
  } catch (e) {
    if (!signal.aborted) error.value = e instanceof ApiFailure ? e.message : '问答服务暂不可用，请重新提问。'
  } finally {
    if (!signal.aborted) pending.value = false
  }
}
function handleEnter(event: KeyboardEvent) {
  if (!event.isComposing && !event.shiftKey) {
    event.preventDefault()
    void ask(question.value)
  }
}
function insertHerb(name: string) {
  const field = input.value!
  field.setRangeText(name, field.selectionStart, field.selectionEnd, 'end')
  question.value = field.value.slice(0, 200)
  field.focus()
}
const percent = (n?: number | null) => n == null ? '缺报' : (n > 0 ? '+' : '') + n.toFixed(2) + '%'
</script>

<template>
  <div class="assistant" :class="{ compact: submitted }">
    <header class="intro">
      <span class="spark" aria-hidden="true">
        <svg viewBox="0 0 40 40" fill="none">
          <path d="M17 5Q18 21 32 22Q18 23 17 37Q16 23 2 22Q16 21 17 5Z" fill="currentColor"/>
          <path d="M31 1Q32 9 39 10Q32 11 31 18Q30 11 23 10Q30 9 31 1Z" fill="#c49950"/>
        </svg>
      </span>
      <h1>AI 行情问答助手</h1>
      <button v-if="submitted" class="link" type="button" @click="reset">＋ 新问题</button>
      <p v-else>输入药名和想了解的行情，查看本地报价、图表与计算依据。</p>
    </header>

    <form @submit.prevent="ask(question)">
      <textarea ref="input" v-model="question" rows="2" maxlength="200" aria-label="行情问题"
        placeholder="例如，近 30 天哪些药材涨幅最大？" :disabled="pending" @keydown.enter="handleEnter"></textarea>
      <div class="tools">
        <button v-if="coverage" class="catalog" type="button" :aria-expanded="showHerbs"
          @click="showHerbs = !showHerbs">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5q4-2 8 1 4-3 8-1v14q-4-2-8 1-4-3-8-1zM12 6v14"/></svg>
          {{ coverage.herbs.length }} 味药材<span> · {{ coverage.markets }} 个市场</span> {{ showHerbs ? '⌃' : '⌄' }}
        </button>
        <span v-if="coverage?.as_of" class="as-of">截至 {{ coverage.as_of }}</span>
        <button v-if="pending" type="button" class="send" @click="reset">停止</button>
        <button v-else type="submit" class="send" :disabled="!question.trim()">
          提问<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20V4m-7 7 7-7 7 7"/></svg>
        </button>
      </div>
      <div v-if="showHerbs && coverage" class="herbs">
        <button v-for="name in coverage.herbs" :key="name" type="button" @click="insertHerb(name)">{{ name }}</button>
      </div>
    </form>
    <p v-if="pending" role="status" class="status">正在识别问题并查询公开报价…</p>
    <p v-if="error" role="alert" class="status">{{ error }}</p>

    <section v-if="answer" class="result" aria-live="polite">
      <div class="meta">
        <strong>{{ titles[answer.intent] }}</strong>
        <span v-if="answer.as_of">{{ answer.start !== answer.as_of ? answer.start + ' 至 ' : '' }}{{ answer.as_of }}</span>
        <span v-if="answer.notice">{{ answer.mode === 'local' ? '本机识别 · ' : '' }}{{ answer.notice }}</span>
      </div>
      <h2 v-if="question.trim() !== submitted">上次提问 · {{ submitted }}</h2>
      <p class="summary">{{ answer.answer }}</p>
      <template v-if="answer.rows.length">
        <AnswerChart :answer="answer" />
        <div class="scroll" tabindex="0" role="region" aria-label="报价明细">
          <table>
            <thead><tr>
              <th v-if="answer.intent === 'anomaly'">异动日期</th>
              <th>药材</th><th>市场</th><th>产地 · 规格</th>
              <th v-if="answer.intent !== 'market'" class="num">{{ answer.intent === 'anomaly' ? '前日' : '期初' }}（元）</th>
              <th class="num">{{ answer.intent === 'anomaly' ? '当日' : '最新' }}（元）</th>
              <th v-if="answer.intent !== 'market'" class="num">涨跌幅</th>
              <th v-if="answer.intent === 'anomaly'">命中规则</th>
            </tr></thead>
            <tbody><tr v-for="row in answer.rows" :key="row.series_id + '-' + row.date">
              <td v-if="row.date">{{ row.date }}</td>
              <td><RouterLink :to="{ path: '/prices', query: {
                herb: row.herb_id, series: row.series_id, start_date: answer.start, end_date: answer.as_of,
              } }" title="查看该品规的历史报价">{{ row.herb }}</RouterLink></td>
              <td>{{ row.market }}</td><td>{{ row.origin }} · {{ row.specification }}</td>
              <td v-if="answer.intent !== 'market'" class="num">{{ formatPrice(row.base ?? null) }}</td>
              <td class="num">{{ formatPrice(row.price) }}</td>
              <td v-if="answer.intent !== 'market'" class="num"
                :class="!row.change ? '' : row.change > 0 ? 'is-up' : 'is-down'">{{ percent(row.change) }}</td>
              <td v-if="row.rules">{{ row.rules.join(' · ').replace('3sigma', '3σ').replace('iqr', 'IQR') }}</td>
            </tr></tbody>
          </table>
        </div>
      </template>
      <p v-if="answer.note" class="note">{{ answer.note }} 报价来自本地行情库，重量单位待核实。</p>
    </section>

    <section v-if="!pending" class="examples">
      <h2>{{ answer ? '继续提问' : '试试这些问题' }}</h2>
      <div class="cards">
        <button v-for="item in examples" :key="item.label" data-example @click="ask(item.text)">
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><path :d="item.icon"/></svg>{{ item.label }}</span>
          {{ item.text }}
          <svg class="arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19 19 5M6 5h13v13"/></svg>
        </button>
      </div>
    </section>
    <section v-if="history.length && !pending" class="history">
      <h2>本页提问记录 <button class="link" @click="history = []">清空</button></h2>
      <button v-for="q in history" :key="q" @click="ask(q)">{{ q }}</button>
    </section>
  </div>
</template>

<style scoped>
.assistant { max-width: 860px; margin: clamp(12px, 5vh, 60px) auto 0; color: #1d3028; }
button { padding: 0; border: none; background: none; cursor: pointer; }
svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.intro { display: flex; flex-wrap: wrap; justify-content: center; align-items: center; gap: 10px; margin-bottom: 30px; }
h1, h2, p { margin: 0; }
h1 { font-size: clamp(26px, 3.1vw, 36px); line-height: 1.35; letter-spacing: .025em; }
.spark { display: flex; color: #206449; }
.spark svg { width: 42px; height: 42px; stroke: none; }
.intro p { width: 100%; text-align: center; font-size: 15px; color: #637169; }
.compact { margin-top: 0; }
.compact .intro { justify-content: start; margin-bottom: 18px; }
.compact h1 { font-size: 24px; }
.compact .spark svg { width: 30px; height: 30px; }
.link { color: var(--color-primary); font-size: 14px; margin-left: auto; }
.link:hover { text-decoration: underline; }
form { padding: 20px 22px 16px; border-radius: 20px; border: 1px solid #adc8ba;
  box-shadow: 0 7px 28px #1e523810, 0 1px 4px #1e52380a; }
form:focus-within { border-color: #387555; box-shadow: 0 0 0 3px #edf5ef, 0 7px 28px #1e523810; }
textarea { display: block; width: 100%; padding: 0; border: none; resize: none; outline: none; font-size: 18px; background: transparent; }
textarea::placeholder { color: #818a84; }
.tools, .send, .catalog, .meta, .cards span, .history h2 { display: flex; align-items: center; }
.tools { gap: 16px; font-size: 13px; color: #637169; margin-top: 14px; }
.catalog { gap: 6px; color: #256347; }
.catalog:hover, .history button:hover { color: #0d3926; text-decoration: underline; }
.send { margin-left: auto; gap: 8px; border-radius: 24px; font-size: 15px; padding: 8px 18px; color: white; background: #19563f; }
.send:hover { background: #103c2b; }
.send:disabled { background: #e6eee9; color: #536e5e; cursor: default; }
.herbs { display: flex; flex-wrap: wrap; gap: 8px; padding-top: 14px; }
.herbs button { background: #f1f6f3; border-radius: 6px; padding: 4px 10px; font-size: 14px; }
.herbs button:hover { background: #dfede4; }
.examples, .history { margin-top: 34px; }
h2 { font-size: 15px; font-weight: 550; color: #53635a; margin-bottom: 14px; }
.cards { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.cards button { position: relative; border: 1px solid #e1e8e3; border-radius: 14px; padding: 17px 20px;
  font-size: 15px; text-align: left; color: #36463d; transition: border-color .16s, background .16s; }
.cards button:hover { border-color: #96b6a5; background: #f8fbf9; }
.cards span { gap: 8px; margin-bottom: 9px; font-weight: 600; color: #206449; font-size: 14px; }
.cards button:nth-child(2) span { color: #366493; }
.cards button:nth-child(3) span { color: #926323; }
.cards button:nth-child(4) span { color: #a34d40; }
.arrow { position: absolute; top: 21px; right: 18px; color: #819488; width: 15px; height: 15px; }
.history > button { display: block; text-align: left; padding: 6px 0; font-size: 14px; overflow-wrap: anywhere; }
.status { margin-top: 24px; color: var(--color-primary); }
[role="alert"] { color: #923a23; }
.result { margin-top: 30px; }
.meta { gap: 8px 14px; flex-wrap: wrap; color: #5c6a62; font-size: 13px; margin-bottom: 12px; }
.meta strong { background: #edf5ef; color: #205d42; padding: 3px 10px; border-radius: 6px; }
.meta span + span { margin-left: auto; }
.result h2 { overflow-wrap: anywhere; }
.summary { font-size: 19px; font-weight: 550; line-height: 1.8; }
.scroll { overflow: auto; max-height: 420px; border: 1px solid #e1e8e3; border-radius: 10px; }
table { width: 100%; text-align: left; font-size: 14px; border-spacing: 0; white-space: nowrap; }
td, th { padding: 10px 14px; }
th { background: #f3f7f4; color: #506057; font-weight: 500; position: sticky; top: 0; }
tr + tr td { border-top: 1px solid #edf1ee; }
tr:hover { background: #fafcfb; }
td a { color: #166548; text-underline-offset: 3px; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.note { font-size: 13px; color: #5e6c64; margin-top: 14px; }
@media (max-width: 760px) {
  .assistant { margin-top: 0; }
  .intro { margin-bottom: 20px; gap: 7px; }
  .spark svg { width: 32px; height: 32px; }
  .intro p { font-size: 14px; }
  .compact h1 { font-size: 19px; }
  .compact .spark svg { width: 23px; height: 23px; }
  .link { font-size: 13px; }
  form { padding: 14px; border-radius: 14px; }
  textarea { font-size: 16px; }
  .tools { gap: 8px; flex-wrap: wrap; font-size: 12px; }
  .catalog { gap: 3px; }
  .catalog span { display: none; }
  .send { padding: 7px 12px; gap: 3px; font-size: 14px; }
  .cards { grid-template-columns: 1fr; gap: 10px; }
  .cards button { padding: 12px 14px; font-size: 14px; }
  .cards span { margin-bottom: 4px; }
  .arrow { top: 15px; right: 14px; }
  .meta span + span { margin-left: 0; }
  .summary { font-size: 17px; }
  td, th { padding: 9px; font-size: 13px; }
}
@media (max-width: 375px) {
  .as-of { width: 100%; order: 1; }
  .compact .spark { display: none; }
}
</style>
