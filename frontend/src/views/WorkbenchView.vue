<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showReceipt" class="modal-backdrop" data-testid="receipt-modal">
      <form class="modal" @submit.prevent="submitReceipt">
        <h3>领用双营养盐共超标证据</h3>
        <p class="page-desc">
          上报赤潮必须引用一份「可领用」共超标证据，系统会按证据快照的规则界线复核并校验海域。
        </p>
        <label class="create-field">
          <span>证据回执编号</span>
          <input
            v-model="receiptNo"
            data-testid="receipt-no"
            placeholder="例如 NE-0001"
            required
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showReceipt = false">取消</button>
          <button class="btn primary" data-testid="submit-receipt" type="submit" :disabled="submitting">
            {{ submitting ? '核验中…' : '提交上报' }}
          </button>
        </div>
      </form>
    </div>

    <section v-if="meta.key === 'nutrient_monitor'" class="evidence-panel" data-testid="evidence-panel">
      <header class="panel-head">
        <h3>双营养盐共超标证据与判定规则</h3>
        <button class="btn" type="button" data-testid="refresh-evidence" @click="loadNutrientContext">刷新</button>
      </header>
      <p v-if="currentRule" class="page-desc">
        当前生效规则：{{ currentRule.rule_version }}（硝酸盐界线 {{ currentRule.nitrate_limit_mg_l }}
        {{ currentRule.unit }}、磷酸盐界线 {{ currentRule.phosphate_limit_mg_l }} {{ currentRule.unit }}）
      </p>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>回执编号</th><th>状态</th><th>样品</th><th>所属海域</th>
            <th>采样深度</th><th>判定规则</th><th>硝酸盐界线</th><th>磷酸盐界线</th><th>领用案件</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in evidences" :key="item.receipt_no" :data-testid="`evidence-${item.receipt_no}`">
            <td>{{ item.receipt_no }}</td>
            <td>{{ item.status }}</td>
            <td>#{{ item.sample_id }} {{ item.station }}</td>
            <td>{{ item.sea_area }}</td>
            <td>{{ item.depth }}</td>
            <td>{{ item.rule_version }}</td>
            <td>{{ item.nitrate_limit_mg_l }}</td>
            <td>{{ item.phosphate_limit_mg_l }}</td>
            <td>{{ item.consumed_by_alert_id ?? '—' }}</td>
          </tr>
          <tr v-if="!evidences.length">
            <td colspan="9" class="empty-state">暂无共超标证据，仅双营养盐共同超标的样品可开立</td>
          </tr>
        </tbody>
      </table></div>
    </section>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  listNutrientEvidences,
  listNutrientRules,
  moduleMeta,
  runAction as applyAction,
  type NutrientEvidence,
  type NutrientRule,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 赤潮上报「上报赤潮」需要引用共超标证据回执。
const showReceipt = ref(false)
const submitting = ref(false)
const receiptNo = ref('')
const pendingActionRow = ref<EntryRow | null>(null)

// 营养盐模块的证据与规则上下文。
const evidences = ref<NutrientEvidence[]>([])
const currentRule = ref<NutrientRule | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  // 赤潮上报必须引用共超标证据回执，先弹窗收集，再随动作提交。
  if (meta.key === 'red_tide_alert' && action === '上报赤潮') {
    pendingActionRow.value = row
    receiptNo.value = ''
    showReceipt.value = true
    return
  }
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
    if (meta.key === 'nutrient_monitor') await loadNutrientContext()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function submitReceipt() {
  if (!pendingActionRow.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(pendingActionRow.value.id), '上报赤潮', {
      evidence_receipt_no: receiptNo.value.trim(),
    })
    if (!result.ok) throw new Error(result.message)
    showReceipt.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '上报失败'
  } finally {
    submitting.value = false
  }
}

async function loadNutrientContext() {
  try {
    const [evidenceResult, ruleResult] = await Promise.all([
      listNutrientEvidences(),
      listNutrientRules(),
    ])
    evidences.value = evidenceResult.items
    currentRule.value =
      ruleResult.items.find((rule) => rule.rule_version === ruleResult.current_version) ?? null
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '营养盐上下文读取失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
  if (meta.key === 'nutrient_monitor') void loadNutrientContext()
})
</script>

<style scoped>
.evidence-panel {
  margin-top: 24px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 16px;
  background: #f8fafc;
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.panel-head h3 {
  margin: 0;
}
</style>
