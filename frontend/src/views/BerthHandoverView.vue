<template>
  <section class="page" data-testid="berth-handover">
    <header class="page-head">
      <div>
        <h2>换班可接泊位检索</h2>
        <p class="page-desc">
          按 港口 + 船长 + 到港时间 一起检索可接泊位，提交带具体时段的预约并取得泊位预约号；
          延长占用复核后联动在途预约，航次计划凭预约号校验港口和实际靠泊窗口。
        </p>
      </div>
    </header>

    <!-- 检索条件 -->
    <form class="analysis-form" @submit.prevent="onSearch">
      <label>
        港口
        <input v-model="search.port" data-testid="search-port" placeholder="如：江阴港" required />
      </label>
      <label>
        船长（米）
        <input v-model="search.vesselLength" data-testid="search-length" placeholder="如：95" required />
      </label>
      <label>
        到港时间
        <input v-model="search.arrivalTime" data-testid="search-arrival" type="datetime-local" step="60" required />
      </label>
      <button class="btn primary" data-testid="search-submit" type="submit">检索可接泊位</button>
    </form>

    <p v-if="message" class="page-desc" :class="messageError ? 'error-text' : ''">{{ message }}</p>

    <!-- 候选泊位 -->
    <h3>候选泊位（{{ candidates.length }}）</h3>
    <table class="data-table" data-testid="candidate-table">
      <thead>
        <tr>
          <th>泊位编号</th><th>港口</th><th>泊位长度</th><th>预计释放时刻</th>
          <th>到港是否空闲</th><th>复核提示</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="berth in candidates" :key="berth.berth_id" :data-testid="`candidate-${berth.berth_id}`">
          <td>{{ berth.泊位编号 }}</td>
          <td>{{ berth.港口名称 }}</td>
          <td>{{ berth.泊位长度 }}</td>
          <td>{{ berth.预计释放时刻 ?? '—' }}</td>
          <td>{{ berth.到港是否空闲 ? '空闲' : '占用中' }}</td>
          <td>
            <span v-if="berth.需港方复核" class="warn-text">
              需港方复核
              <template v-if="berth.待复核延长申请.length">
                （延长申请 {{ berth.待复核延长申请.map((e) => `${e.申请开始.slice(11)}~${e.申请结束.slice(11)}`).join('，') }} 待核）
              </template>
            </span>
            <span v-else>正常</span>
          </td>
          <td class="row-actions">
            <button class="link" type="button" data-testid="open-reserve" @click="openReserve(berth)">预约时段</button>
          </td>
        </tr>
        <tr v-if="searched && !candidates.length">
          <td colspan="7" class="empty-state">没有同时满足港口、船长限制和到港时间的可接泊位</td>
        </tr>
      </tbody>
    </table>

    <!-- 预约弹窗 -->
    <div v-if="reserveTarget" class="modal-backdrop" data-testid="reserve-modal">
      <form class="modal" @submit.prevent="onReserve">
        <h3>预约泊位 {{ reserveTarget.泊位编号 }}</h3>
        <p class="page-desc">
          提交后取得泊位预约号，并保存当时看到的释放时刻（{{ reserveTarget.预计释放时刻 ?? '—' }}）与请求时段快照。
        </p>
        <label class="create-field">
          <span>船舶名称</span>
          <input v-model="reserveForm.vesselName" data-testid="reserve-vessel" required />
        </label>
        <label class="create-field">
          <span>船长（米）</span>
          <input v-model="reserveForm.vesselLength" data-testid="reserve-length" required />
        </label>
        <label class="create-field">
          <span>到港时间</span>
          <input v-model="reserveForm.arrivalTime" data-testid="reserve-arrival" type="datetime-local" step="60" required />
        </label>
        <label class="create-field">
          <span>请求开始</span>
          <input v-model="reserveForm.windowStart" data-testid="reserve-start" type="datetime-local" step="60" required />
        </label>
        <label class="create-field">
          <span>请求结束</span>
          <input v-model="reserveForm.windowEnd" data-testid="reserve-end" type="datetime-local" step="60" required />
        </label>
        <p v-if="reserveError" class="error-text">{{ reserveError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="reserveTarget = null">取消</button>
          <button class="btn primary" data-testid="reserve-submit" type="submit">提交预约</button>
        </div>
      </form>
    </div>

    <!-- 已提交预约 -->
    <header class="page-head" style="margin-top: 20px">
      <h3 style="margin: 0">已提交预约（含释放时刻快照）</h3>
      <button class="btn" type="button" data-testid="refresh-reservations" @click="loadReservations">刷新</button>
    </header>
    <table class="data-table" data-testid="reservation-table">
      <thead>
        <tr>
          <th>预约号</th><th>泊位</th><th>港口</th><th>请求时段</th>
          <th>提交时释放时刻</th><th>当前释放时刻</th><th>状态</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in reservations" :key="item.预约号" :data-testid="`reservation-${item.预约号}`">
          <td>{{ item.预约号 }}</td>
          <td>{{ item.泊位编号 }}</td>
          <td>{{ item.港口名称 }}</td>
          <td>{{ item.请求开始.slice(11) }}~{{ item.请求结束.slice(11) }}</td>
          <td>{{ item.释放时刻快照 ?? '—' }}</td>
          <td>{{ item.当前释放时刻 ?? '—' }}</td>
          <td>
            <span :class="item.状态 === '已确认' ? 'ok-text' : item.状态 === '冲突待处理' ? 'warn-text' : ''">
              {{ item.状态 }}
            </span>
          </td>
          <td class="row-actions">
            <button class="link" type="button" data-testid="open-berthing" @click="openBerthing(item)">靠泊核验</button>
          </td>
        </tr>
        <tr v-if="!reservations.length">
          <td colspan="8" class="empty-state">暂无预约，先在候选泊位里提交一段具体时段</td>
        </tr>
      </tbody>
    </table>

    <!-- 靠泊核验弹窗 -->
    <div v-if="berthingTarget" class="modal-backdrop" data-testid="berthing-modal">
      <form class="modal" @submit.prevent="onBerthingCheck">
        <h3>航次靠泊核验 · {{ berthingTarget.预约号 }}</h3>
        <label class="create-field">
          <span>实际靠泊港口</span>
          <input v-model="berthingForm.port" data-testid="berthing-port" required />
        </label>
        <label class="create-field">
          <span>实际靠泊开始</span>
          <input v-model="berthingForm.actualStart" data-testid="berthing-start" type="datetime-local" step="60" required />
        </label>
        <label class="create-field">
          <span>实际靠泊结束</span>
          <input v-model="berthingForm.actualEnd" data-testid="berthing-end" type="datetime-local" step="60" required />
        </label>
        <div v-if="berthingResult" class="berthing-result" data-testid="berthing-result">
          <p :class="berthingResult.核验通过 ? 'ok-text' : 'warn-text'">
            {{ berthingResult.核验通过 ? '核验通过' : '未通过' }}：{{ berthingResult.原因 }}
          </p>
          <template v-if="berthingResult.需港方复核">
            <p class="page-desc">以下空闲段仍需港方复核：</p>
            <ul>
              <li v-for="(gap, idx) in berthingResult.待复核空闲段" :key="idx">
                {{ gap.开始 }} ~ {{ gap.结束 }}
              </li>
            </ul>
          </template>
        </div>
        <div class="page-actions">
          <button class="btn" type="button" @click="berthingTarget = null">关闭</button>
          <button class="btn primary" data-testid="berthing-submit" type="submit">校验港口与窗口</button>
        </div>
      </form>
    </div>

    <!-- 延长占用申请与复核 -->
    <header class="page-head" style="margin-top: 20px">
      <h3 style="margin: 0">延长占用申请（待港方复核）</h3>
      <button class="btn" type="button" data-testid="refresh-extensions" @click="loadExtensions">刷新</button>
    </header>
    <form class="analysis-form" @submit.prevent="onExtension">
      <label>泊位 ID<input v-model="extensionForm.berthId" data-testid="ext-berth" placeholder="如：4" required /></label>
      <label>占用船舶<input v-model="extensionForm.vesselName" data-testid="ext-vessel" required /></label>
      <label>延长开始<input v-model="extensionForm.start" data-testid="ext-start" type="datetime-local" step="60" required /></label>
      <label>延长结束<input v-model="extensionForm.end" data-testid="ext-end" type="datetime-local" step="60" required /></label>
      <button class="btn primary" data-testid="ext-submit" type="submit">提交延长申请</button>
    </form>
    <table class="data-table" data-testid="extension-table">
      <thead>
        <tr><th>申请号</th><th>泊位</th><th>占用船舶</th><th>申请时段</th><th>状态</th><th>港方复核</th></tr>
      </thead>
      <tbody>
        <tr v-for="ext in extensions" :key="ext.申请号" :data-testid="`extension-${ext.申请号}`">
          <td>{{ ext.申请号 }}</td>
          <td>{{ ext.泊位编号 }}</td>
          <td>{{ ext.占用船舶 }}</td>
          <td>{{ ext.申请开始 }}~{{ ext.申请结束.slice(11) }}</td>
          <td>{{ ext.状态 }}</td>
          <td class="row-actions">
            <button
              v-if="ext.状态 === '待复核'"
              class="link"
              type="button"
              data-testid="ext-approve"
              @click="onReview(ext.申请号, true)"
            >通过</button>
            <button
              v-if="ext.状态 === '待复核'"
              class="link"
              type="button"
              @click="onReview(ext.申请号, false)"
            >驳回</button>
          </td>
        </tr>
        <tr v-if="!extensions.length">
          <td colspan="6" class="empty-state">暂无延长占用申请</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import {
  createBerthReservation,
  listBerthExtensions,
  listBerthReservations,
  requestBerthExtension,
  reviewBerthExtension,
  searchAvailableBerths,
  voyageBerthingCheck,
  type BerthCandidate,
  type BerthReservation,
} from '@/api/backend-service'

// datetime-local 用 "YYYY-MM-DDTHH:MM"，后端兼容 T/空格两种写法。
const defaultDateTime = (hour: string) => `2026-11-28T${hour}`

const search = reactive({
  port: '江阴港',
  vesselLength: '95',
  arrivalTime: defaultDateTime('15:00'),
})
const candidates = ref<BerthCandidate[]>([])
const searched = ref(false)
const message = ref('')
const messageError = ref(false)

function setMessage(text: string, isError = false) {
  message.value = text
  messageError.value = isError
}

async function onSearch() {
  setMessage('')
  const result = await searchAvailableBerths({
    port: search.port,
    vessel_length: search.vesselLength,
    arrival_time: search.arrivalTime,
  })
  searched.value = true
  if (!result.ok) {
    candidates.value = []
    setMessage(result.message ?? '检索失败', true)
    return
  }
  candidates.value = result.候选泊位 ?? []
  setMessage(`共 ${result.候选数量 ?? 0} 个候选泊位（须同时满足港口、船长限制和到港时间）`)
}

// ── 预约 ──────────────────────────────────────────────────────────────
const reserveTarget = ref<BerthCandidate | null>(null)
const reserveError = ref('')
const reserveForm = reactive({
  vesselName: '',
  vesselLength: '95',
  arrivalTime: defaultDateTime('15:00'),
  windowStart: defaultDateTime('15:00'),
  windowEnd: defaultDateTime('17:00'),
})

function openReserve(berth: BerthCandidate) {
  reserveTarget.value = berth
  reserveError.value = ''
  reserveForm.vesselLength = String(parseFloat(berth.泊位长度) ? berth.泊位长度.replace(/[^0-9.]/g, '') : '95')
  reserveForm.arrivalTime = search.arrivalTime
  reserveForm.windowStart = search.arrivalTime
}

async function onReserve() {
  if (!reserveTarget.value) return
  reserveError.value = ''
  const result = await createBerthReservation({
    berth_id: reserveTarget.value.berth_id,
    port: reserveTarget.value.港口名称,
    vessel_length: reserveForm.vesselLength,
    arrival_time: reserveForm.arrivalTime,
    window_start: reserveForm.windowStart,
    window_end: reserveForm.windowEnd,
    vessel_name: reserveForm.vesselName,
  })
  if (!result.ok) {
    reserveError.value = result.message
    return
  }
  reserveTarget.value = null
  setMessage(`预约已提交，预约号：${result.entry?.预约号}`)
  await loadReservations()
}

// ── 预约列表 ──────────────────────────────────────────────────────────
const reservations = ref<BerthReservation[]>([])

async function loadReservations() {
  const result = await listBerthReservations()
  if (result.ok) reservations.value = result.items
}

// ── 靠泊核验 ──────────────────────────────────────────────────────────
const berthingTarget = ref<BerthReservation | null>(null)
const berthingForm = reactive({ port: '', actualStart: defaultDateTime('16:00'), actualEnd: defaultDateTime('18:00') })
const berthingResult = ref<Awaited<ReturnType<typeof voyageBerthingCheck>> | null>(null)

function openBerthing(item: BerthReservation) {
  berthingTarget.value = item
  berthingForm.port = item.港口名称
  berthingForm.actualStart = item.请求开始.replace(' ', 'T')
  berthingForm.actualEnd = item.请求结束.replace(' ', 'T')
  berthingResult.value = null
}

async function onBerthingCheck() {
  if (!berthingTarget.value) return
  berthingResult.value = await voyageBerthingCheck({
    reservation_no: berthingTarget.value.预约号,
    port: berthingForm.port,
    actual_start: berthingForm.actualStart,
    actual_end: berthingForm.actualEnd,
  })
  await loadReservations()
}

// ── 延长占用 ──────────────────────────────────────────────────────────
const extensions = ref<{ 申请号: string; berth_id: number; 泊位编号: string; 申请开始: string; 申请结束: string; 状态: string; 占用船舶: string }[]>([])
const extensionForm = reactive({
  berthId: '4',
  vesselName: '皖江货206轮',
  start: defaultDateTime('15:00'),
  end: defaultDateTime('15:40'),
})

async function loadExtensions() {
  const result = await listBerthExtensions()
  if (result.ok) extensions.value = result.items
}

async function onExtension() {
  const result = await requestBerthExtension({
    berth_id: Number(extensionForm.berthId),
    vessel_name: extensionForm.vesselName,
    window_start: extensionForm.start,
    window_end: extensionForm.end,
  })
  setMessage(result.message, !result.ok)
  await loadExtensions()
}

async function onReview(applicationNo: string, approve: boolean) {
  const result = await reviewBerthExtension({ application_no: applicationNo, approve })
  setMessage(result.message, !result.ok)
  await loadExtensions()
  await loadReservations()
  if (searched.value) await onSearch()
}

onMounted(() => {
  void loadReservations()
  void loadExtensions()
})
</script>

<style scoped>
.warn-text { color: #b54708; }
.ok-text { color: #067647; }
.berthing-result { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin: 8px 0; background: #fafbfc; }
.berthing-result ul { margin: 4px 0; padding-left: 18px; }
h3 { font-size: 15px; margin: 16px 0 8px; }
</style>
