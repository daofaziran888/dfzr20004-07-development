import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ── 换班可接泊位 ──────────────────────────────────────────────────────

export type BerthCandidate = {
  berth_id: number
  泊位编号: string
  港口名称: string
  泊位长度: string
  预计释放时刻: string | null
  到港时刻: string
  到港是否空闲: boolean
  需港方复核: boolean
  待复核延长申请: { 申请号: string; 申请开始: string; 申请结束: string; 状态: string }[]
  冲突占用: { 占用船舶: string; 占用开始: string; 占用结束: string }[]
}

export type BerthReservation = {
  id: number
  预约号: string
  berth_id: number
  泊位编号: string
  港口名称: string
  船舶名称: string
  船长: number
  到港时刻: string
  请求开始: string
  请求结束: string
  释放时刻快照: string | null
  当前释放时刻: string | null
  状态: string
  待复核: boolean
  冲突占用: { 占用船舶: string; 占用开始: string; 占用结束: string }[]
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return await response.json()
}

export function searchAvailableBerths(payload: {
  port: string
  vessel_length: string | number
  arrival_time: string
}) {
  return postJson<{ ok: boolean; message?: string; 候选泊位?: BerthCandidate[]; 候选数量?: number }>(
    '/api/port-berth/available-search',
    payload,
  )
}

export function createBerthReservation(payload: {
  berth_id: number
  port: string
  vessel_length: string | number
  arrival_time: string
  window_start: string
  window_end: string
  vessel_name?: string
  voyage_id?: number
}) {
  return postJson<{ ok: boolean; message: string; entry?: BerthReservation }>(
    '/api/port-berth/reservations',
    payload,
  )
}

export async function getBerthReservation(reservationNo: string) {
  const response = await request(`/api/port-berth/reservations/${encodeURIComponent(reservationNo)}`)
  return await response.json() as { ok: boolean; message?: string; entry?: BerthReservation }
}

export async function listBerthReservations() {
  const response = await request('/api/port-berth/reservations')
  return await response.json() as { ok: boolean; items: BerthReservation[] }
}

export function reviewBerthExtension(payload: { application_no: string; approve: boolean }) {
  return postJson<{ ok: boolean; message: string; entry?: Record<string, unknown> }>(
    '/api/port-berth/extensions/review',
    payload,
  )
}

export function requestBerthExtension(payload: {
  berth_id: number
  vessel_name: string
  window_start: string
  window_end: string
  reason?: string
}) {
  return postJson<{ ok: boolean; message: string; entry?: Record<string, unknown> }>(
    '/api/port-berth/extensions',
    payload,
  )
}

export async function listBerthExtensions() {
  const response = await request('/api/port-berth/extensions')
  return await response.json() as {
    ok: boolean
    items: { 申请号: string; berth_id: number; 泊位编号: string; 申请开始: string; 申请结束: string; 状态: string; 占用船舶: string }[]
  }
}

export function voyageBerthingCheck(payload: {
  reservation_no: string
  port: string
  actual_start: string
  actual_end: string
}) {
  return postJson<{
    核验通过: boolean
    原因: string
    需港方复核: boolean
    预约号?: string
    泊位编号?: string
    待复核空闲段?: { 开始: string; 结束: string }[]
    冲突占用?: { 占用船舶: string; 占用开始: string; 占用结束: string }[]
  }>('/api/port-berth/voyage-berthing-check', payload)
}
