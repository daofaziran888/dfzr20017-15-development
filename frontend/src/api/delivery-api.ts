/** 合作交割清单接口封装：清单提交、分件发放/复核、展示结束、证据回查与概览。 */
import { request } from './client'
import { listEntries } from './backend-service'
import type { EntryRow } from '@/data/types'

export interface DeliveryDisplayPeriod {
  start?: string
  end?: string
  approved?: string
}

export interface DeliveryRetention {
  party?: string
  basis_ref?: string
  next_session?: string
}

export interface DeliveryIndependentLicense {
  holder?: string
  license_no?: string
  basis?: string
}

export interface DeliveryLine {
  line_id: number
  件号: string
  成果名称: string
  范围: string
  scope: string
  scope_label: string
  已归还: boolean | null
  协议覆盖: boolean
  conclusion: string
  处置结论: string
  reason: string
  原协议引用: string
  agreement_no: string
  release_no?: string
  凭据号?: string
  credential_id?: number
  凭据状态?: string
  review_held?: boolean
  issuance_status?: string | null
  display_period?: DeliveryDisplayPeriod
  retention?: DeliveryRetention
  independent_license?: DeliveryIndependentLicense
  [key: string]: unknown
}

export interface DeliveryCredential {
  credential_id: number
  release_no: string
  凭据号: string
  list_id: number
  list_no: string
  line_id: number
  件号: string
  scope: string
  scope_label: string
  agreement_no: string
  status: string
  凭据状态: string
  holder?: string | null
  independent_license_no?: string | null
  consumed_by_rights_id?: number | null
  consumed_reg_no?: string | null
  consumed_at?: string | null
}

export interface DeliveryIssuance {
  issuance_id: number
  line_id: number
  件号: string
  scope: string
  status: string
  mode: string
  holder?: string
  license_no?: string
  reason?: string
  created_at?: string
  issued_at?: string | null
}

export interface DeliverySummary {
  total_lines: number
  released: number
  reused: number
  photo_retained: number
  protected: number
  disputed: number
  not_returned: number
  not_covered: number
  credentials: number
  buckets?: Record<string, number>
}

export interface DeliveryList {
  id: number
  清单编号: string
  list_no?: string
  协议id: number
  协议编号: string
  合作方: string
  提交人: string
  提交时间: string
  status: string
  清单状态?: string
  pending: boolean
  abnormal: boolean
  exhibition_ended: boolean
  exhibition_ended_at?: string | null
  items: DeliveryLine[]
  credentials: DeliveryCredential[]
  issuances: DeliveryIssuance[]
  consumptions: unknown[]
  summary: DeliverySummary
  备注说明?: string
}

export interface DeliverySubmitResponse {
  ok: boolean
  message: string
  entry: DeliveryList | null
  list?: DeliveryList | null
  idempotent: boolean
  errors: string[]
  restored?: boolean
}

export interface DeliveryActionResponse {
  ok: boolean
  message: string
  entry: DeliveryList | null
}

export interface TraceChainItem {
  line_id: number
  件号: string
  成果名称: string
  依据类型: string
  原协议引用?: string
  agreement_no?: string
  conclusion: string
  核验说明: string
  原批准展示期?: DeliveryDisplayPeriod
  保留安排?: DeliveryRetention
  边界?: string
  归还与覆盖核验?: { 已归还: boolean | null; 协议覆盖: boolean }
  交割凭据?: DeliveryCredential | null
  独立许可?: DeliveryIndependentLicense
  实物使用办理?: DeliveryIssuance | null
  产权登记?: { id: number; 登记号: string; 权利人: string; 权利类型: string; status: string } | null
}

export interface DeliveryTrace {
  list_id: number
  清单编号: string
  协议编号: string
  合作方: string
  exhibition_ended: boolean
  photo_retention: TraceChainItem[]
  product_reregistration: TraceChainItem[]
  principle: string
}

export interface DeliveryOverview {
  list_count: number
  line_count: number
  credential_count: number
  consumed_count: number
  review_held_count: number
  conclusions: Record<string, number>
}

export interface DeliveryLineInput {
  件号: string
  成果名称: string
  范围: string
  已归还: boolean
  协议覆盖: boolean
  争议?: boolean
  争议原因?: string
  在保护期?: boolean
  保护期至?: string
  原因?: string
  原批准展示期?: string
  展示期结束?: string
  保留方?: string
  保留依据?: string
  下一场?: string
  下一期权利人?: string
  独立许可编号?: string
}

export interface DeliverySubmitPayload {
  清单编号?: string
  协议id?: number
  协议编号?: string
  提交人?: string
  备注说明?: string
  items: DeliveryLineInput[]
}

async function jsonOrThrow<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

export async function listDeliveryLists(): Promise<DeliveryList[]> {
  const data = await jsonOrThrow<{ items: DeliveryList[]; total: number }>(
    '/api/delivery-lists?size=200',
  )
  return data.items
}

export async function deliveryOverview(): Promise<DeliveryOverview> {
  return jsonOrThrow<DeliveryOverview>('/api/delivery/overview')
}

export async function submitDeliveryList(
  payload: DeliverySubmitPayload,
): Promise<DeliverySubmitResponse> {
  return jsonOrThrow<DeliverySubmitResponse>('/api/delivery-lists', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function issueDeliveryLine(
  listId: number,
  lineId: number,
  body: Record<string, unknown>,
): Promise<DeliveryActionResponse> {
  return jsonOrThrow<DeliveryActionResponse>(
    `/api/delivery-lists/${listId}/lines/${lineId}/issue`,
    { method: 'POST', body: JSON.stringify(body) },
  )
}

export async function endExhibition(listId: number): Promise<DeliveryActionResponse> {
  return jsonOrThrow<DeliveryActionResponse>(
    `/api/delivery-lists/${listId}/exhibition-end`,
    { method: 'POST', body: JSON.stringify({}) },
  )
}

export async function getDeliveryTrace(listId: number): Promise<DeliveryTrace> {
  return jsonOrThrow<DeliveryTrace>(`/api/delivery-lists/${listId}/trace`)
}

export async function listConfirmedCooperations(): Promise<EntryRow[]> {
  const page = await listEntries('cooperation', { status: '已确认' })
  return page.items.filter((row) => row.status === '已确认')
}
