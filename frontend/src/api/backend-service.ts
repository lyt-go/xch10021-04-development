import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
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
  extra: Record<string, string> = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...extra }),
  })
  return await response.json()
}

export type NutrientEvidence = {
  id: number
  receipt_no: string
  status: string
  sample_id: number
  station: string
  sea_area: string
  depth: string
  rule_version: string
  nitrate_limit_mg_l: number
  phosphate_limit_mg_l: number
  consumed_by_alert_id: number | null
}

export async function listNutrientEvidences(
  status?: string,
): Promise<{ items: NutrientEvidence[]; total: number }> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const response = await request(`/api/nutrient/evidences${query}`)
  if (!response.ok) throw new Error('共超标证据读取失败')
  return await response.json()
}

export type NutrientRule = {
  id: number
  rule_version: string
  effective_date: string
  nitrate_limit_mg_l: number
  phosphate_limit_mg_l: number
  unit: string
  note: string
}

export async function listNutrientRules(): Promise<{
  items: NutrientRule[]
  current_version: string
  total: number
}> {
  const response = await request('/api/nutrient/rules')
  if (!response.ok) throw new Error('营养盐判定规则读取失败')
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
