<template>
  <section class="page delivery-page" data-module="delivery">
    <header class="page-head">
      <div>
        <h2>合作交割清单</h2>
        <p class="page-desc">
          合作协议逐份签订、到期逐件交割。法务一次提交清单，逐条区分已归还样品、仍在保护期成果与待处理争议件；
          件乙的照片展示保留期与实物商品使用分开核验，释放凭据与分件绑定、重复提交幂等，产权登记只消费实际释放范围。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="delivery-reload" @click="reload">刷新清单</button>
        <button class="btn primary" type="button" data-testid="delivery-open-create" @click="openCreate">
          提交合作交割清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="card in statCards" :key="card.label" class="stat-card">
        <span class="stat-label">{{ card.label }}</span>
        <strong class="stat-value">{{ card.value }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="error-text delivery-banner" role="alert">{{ errorMessage }}</p>
    <p v-if="notice" class="notice-text delivery-banner" role="status">{{ notice }}</p>

    <div v-if="loading" class="empty-state card">正在读取交割清单…</div>

    <div v-else class="delivery-list">
      <article
        v-for="lst in lists"
        :key="lst.id"
        class="delivery-card"
        :data-testid="`delivery-card-${lst.id}`"
        :data-status="lst.status"
      >
        <header class="delivery-card-head" @click="toggleExpand(lst.id)">
          <div class="delivery-card-title">
            <strong>{{ lst.清单编号 }}</strong>
            <span class="muted">
              {{ lst.协议编号 }} · {{ lst.合作方 || '—' }} · 提交人 {{ lst.提交人 }} · {{ lst.提交时间 }}
            </span>
          </div>
          <div class="delivery-head-right">
            <span class="badge" :class="listBadgeClass(lst)">{{ lst.status }}</span>
            <span v-if="lst.abnormal" class="badge danger">含争议</span>
            <span v-if="lst.exhibition_ended" class="badge ok">原项目展示已结束</span>
            <button class="link" type="button" :data-testid="`delivery-expand-${lst.id}`">
              {{ expanded.has(lst.id) ? '收起分件' : '展开分件' }}
            </button>
          </div>
        </header>

        <div class="bucket-chips">
          <span class="chip">分件 {{ lst.summary?.total_lines ?? lst.items.length }}</span>
          <span class="chip ok">已交割 {{ (lst.summary?.released ?? 0) + (lst.summary?.reused ?? 0) }}</span>
          <span class="chip photo">照片保留 {{ lst.summary?.photo_retained ?? 0 }}</span>
          <span class="chip warn">保护期 {{ lst.summary?.protected ?? 0 }}</span>
          <span class="chip danger">争议 {{ lst.summary?.disputed ?? 0 }}</span>
          <span class="chip">凭据 {{ lst.credentials.length }}</span>
          <span class="chip">已消费 {{ consumedCount(lst) }}</span>
          <span class="chip" v-if="reviewHeld(lst)">待分项复核 {{ reviewHeld(lst) }}</span>
          <span class="chip-spacer" />
          <button class="btn small" type="button" :data-testid="`delivery-trace-${lst.id}`" @click="openTrace(lst.id)">
            证据分别回查
          </button>
          <button
            v-if="!lst.exhibition_ended"
            class="btn small"
            type="button"
            :data-testid="`delivery-end-show-${lst.id}`"
            @click="markExhibitionEnded(lst)"
          >
            登记原项目展示结束
          </button>
        </div>

        <div v-if="expanded.has(lst.id)" class="table-scroll">
          <table class="data-table delivery-lines-table">
            <thead>
              <tr>
                <th>件号</th>
                <th>成果</th>
                <th>范围</th>
                <th>处置结论</th>
                <th>原因与依据（逐条）</th>
                <th>原协议引用</th>
                <th>释放凭据</th>
                <th>实物使用办理</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="line in lst.items"
                :key="line.line_id"
                :data-testid="`delivery-line-${lst.id}-${line.line_id}`"
                :data-conclusion="line.conclusion"
              >
                <td class="nowrap">{{ line.件号 }}</td>
                <td>{{ line.成果名称 }}</td>
                <td><span class="scope-tag" :data-scope="line.scope">{{ line.scope_label }}</span></td>
                <td><span class="badge" :class="conclusionClass(line.conclusion)">{{ line.conclusion }}</span></td>
                <td class="reason-cell">{{ line.reason }}</td>
                <td class="ref-cell">{{ line.原协议引用 }}</td>
                <td>
                  <span v-if="line.release_no" class="cred-no" :data-testid="`cred-${lst.id}-${line.line_id}`">
                    {{ line.release_no }}
                  </span>
                  <span v-else class="muted">—</span>
                  <div v-if="credentialState(lst, line)" class="muted tiny">{{ credentialState(lst, line) }}</div>
                </td>
                <td class="row-actions wrap-actions">
                  <template v-if="line.scope === 'physical_product' && line.release_no">
                    <button
                      class="link"
                      type="button"
                      :data-testid="`issue-${lst.id}-${line.line_id}`"
                      @click="issueLine(lst, line, 'issue')"
                    >
                      办理实物使用
                    </button>
                    <button
                      class="link"
                      type="button"
                      :data-testid="`review-${lst.id}-${line.line_id}`"
                      @click="issueLine(lst, line, 'review')"
                    >
                      留待分项复核
                    </button>
                    <button
                      v-if="issuanceOf(lst, line)?.status === '待分项复核'"
                      class="link"
                      type="button"
                      :data-testid="`release-after-show-${lst.id}-${line.line_id}`"
                      @click="issueLine(lst, line, 'issue')"
                    >
                      展后发放
                    </button>
                    <span v-if="issuanceOf(lst, line)" class="muted tiny">
                      办理状态：{{ issuanceOf(lst, line)?.status }}
                    </span>
                  </template>
                  <span v-else-if="line.scope === 'photo_exhibition'" class="muted tiny">
                    仅保留原批准展期，不办实物许可
                  </span>
                  <span v-else class="muted tiny">未释放凭据</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>

      <div v-if="!lists.length" class="empty-state card">
        暂无合作交割清单。点击右上角「提交合作交割清单」，可在表单中一键载入「件甲 / 件乙」标准场景演练。
      </div>
    </div>

    <!-- 提交清单弹窗 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="delivery-create-modal">
      <form class="modal delivery-modal" @submit.prevent="submitList">
        <h3>提交合作交割清单（法务一次提交）</h3>
        <div class="form-grid">
          <label class="create-field">
            <span>选择已签订协议（逐份签订）</span>
            <select v-model.number="form.agreementId" data-testid="delivery-agreement-select">
              <option :value="0">— 请选择已确认合作协议 —</option>
              <option v-for="agreement in agreements" :key="String(agreement.id)" :value="Number(agreement.id)">
                {{ agreement['登记编号'] }} · {{ agreement['合作方'] }}
              </option>
            </select>
          </label>
          <label class="create-field">
            <span>协议编号（选择后联动，也可手填）</span>
            <input v-model="form.agreementNo" data-testid="delivery-agreement-no" placeholder="COOP-..." />
          </label>
          <label class="create-field">
            <span>清单编号（留空自动生成；同编号重复提交不重复释放）</span>
            <input v-model="form.listNo" data-testid="delivery-list-no" placeholder="DL-2026-EXP-001" />
          </label>
          <label class="create-field">
            <span>提交人（法务）</span>
            <input v-model="form.submitter" data-testid="delivery-submitter" />
          </label>
        </div>

        <div class="lines-editor">
          <div class="lines-editor-head">
            <strong>分件明细（照片展示与实物商品使用必须逐条区分）</strong>
            <div class="line-editor-actions">
              <button class="btn small" type="button" data-testid="delivery-load-scenario" @click="loadScenario">
                载入件甲/件乙标准场景
              </button>
              <button class="btn small" type="button" data-testid="delivery-add-line" @click="addLine">
                添加分件
              </button>
            </div>
          </div>

          <div
            v-for="(line, index) in form.items"
            :key="index"
            class="line-editor"
            :data-testid="`delivery-line-editor-${index}`"
          >
            <div class="line-editor-head">
              <span>分件 {{ index + 1 }}：{{ line.件号 || '未命名件' }} / {{ line.范围 || '未选范围' }}</span>
              <button class="link danger-link" type="button" @click="removeLine(index)">删除该分件</button>
            </div>
            <div class="form-grid">
              <label class="create-field">
                <span>件号 *</span>
                <input v-model="line.件号" data-testid="line-code" placeholder="件甲 / 件乙 / 件丙" />
              </label>
              <label class="create-field">
                <span>成果名称</span>
                <input v-model="line.成果名称" data-testid="line-name" />
              </label>
              <label class="create-field">
                <span>交割范围 *</span>
                <select v-model="line.范围" data-testid="line-scope">
                  <option value="样品归还">样品归还（已归还样品）</option>
                  <option value="成果交割">成果交割</option>
                  <option value="照片展示">照片展示（原批准展期保留）</option>
                  <option value="实物商品使用">实物商品使用（可办实物商品登记）</option>
                </select>
              </label>
              <label class="check-field"><input type="checkbox" v-model="line.已归还" /> 确已归还</label>
              <label class="check-field"><input type="checkbox" v-model="line.协议覆盖" /> 协议覆盖</label>
              <label class="check-field"><input type="checkbox" v-model="line.争议" /> 待处理争议件</label>
              <label class="check-field"><input type="checkbox" v-model="line.在保护期" /> 仍在保护期</label>
            </div>
            <div class="form-grid">
              <label v-if="line.争议" class="create-field">
                <span>争议原因 / 编号</span>
                <input v-model="line.争议原因" placeholder="如：权属份额存在争议（DISP-...）" />
              </label>
              <label v-if="line.在保护期" class="create-field">
                <span>保护期至</span>
                <input v-model="line.保护期至" placeholder="2028-06-30" />
              </label>
              <label class="create-field span-2">
                <span>核验说明 / 原因</span>
                <input v-model="line.原因" />
              </label>
            </div>
            <div v-if="line.范围 === '照片展示'" class="evidence-grid">
              <label class="create-field">
                <span>原协议已批准展示期</span>
                <input v-model="line.原批准展示期" placeholder="2025-03-01 至 2026-08-31" />
              </label>
              <label class="create-field">
                <span>展示期结束日</span>
                <input v-model="line.展示期结束" placeholder="2026-08-31" />
              </label>
              <label class="create-field">
                <span>合法保留方（原合作方）</span>
                <input v-model="line.保留方" placeholder="原合作方名称" />
              </label>
              <label class="create-field">
                <span>照片保留依据（原协议条款）</span>
                <input v-model="line.保留依据" placeholder="原协议第x条：保留下一场照片展出期限" />
              </label>
              <label class="create-field">
                <span>下一场展出</span>
                <input v-model="line.下一场" placeholder="2027春季非遗展" />
              </label>
            </div>
            <div v-if="line.范围 === '实物商品使用'" class="evidence-grid">
              <label class="create-field">
                <span>下一期权利人</span>
                <input v-model="line.下一期权利人" placeholder="下一期权利人名称" />
              </label>
              <label class="create-field">
                <span>独立许可编号（可办实物商品登记）</span>
                <input v-model="line.独立许可编号" placeholder="LIC-NEXT-..." />
              </label>
            </div>
          </div>
        </div>

        <p v-if="formError" class="error-text" data-testid="delivery-form-error">{{ formError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" type="submit" data-testid="delivery-submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '一次提交清单' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 证据回查弹窗 -->
    <div v-if="traceData" class="modal-backdrop" data-testid="delivery-trace-modal" @click.self="traceData = null">
      <div class="modal trace-modal">
        <h3>依据分别回查 · {{ traceData.清单编号 }}</h3>
        <p class="muted trace-principle">{{ traceData.principle }}</p>
        <div class="trace-columns">
          <section class="trace-col photo-col">
            <h4>照片保留依据（原协议批准展示期）</h4>
            <article v-for="item in traceData.photo_retention" :key="`photo-${item.line_id}`" class="trace-item">
              <strong>{{ item.件号 }} · {{ item.成果名称 }}</strong>
              <p>批准展示期：{{ item.原批准展示期?.approved || periodText(item.原批准展示期) || '以原协议记载为准' }}</p>
              <p>合法保留方：{{ item.保留安排?.party || '—' }}</p>
              <p>保留依据：{{ item.保留安排?.basis_ref || '—' }}</p>
              <p>下一场：{{ item.保留安排?.next_session || '—' }}</p>
              <p class="tiny muted">{{ item.边界 }}</p>
            </article>
            <p v-if="!traceData.photo_retention.length" class="muted">本清单无照片保留条线</p>
          </section>
          <section class="trace-col product-col">
            <h4>商品重新登记依据（实物交割 + 独立许可）</h4>
            <article v-for="item in traceData.product_reregistration" :key="`product-${item.line_id}`" class="trace-item">
              <strong>{{ item.件号 }} · {{ item.成果名称 }}</strong>
              <p>交割凭据：<span class="cred-no">{{ item.交割凭据?.release_no || '—' }}</span>
                （{{ item.交割凭据?.status || '无凭据' }}<template v-if="item.交割凭据?.consumed_reg_no">，已登记 {{ item.交割凭据.consumed_reg_no }}</template>）</p>
              <p>独立许可：{{ item.独立许可?.license_no || '—' }} / {{ item.独立许可?.holder || '—' }}</p>
              <p>实物使用办理：{{ item.实物使用办理?.status || '未办理' }}</p>
              <p>产权登记：
                <template v-if="item.产权登记">{{ item.产权登记.登记号 }}（{{ item.产权登记.权利人 }} · {{ item.产权登记.status }}）</template>
                <template v-else>尚未登记消费</template>
              </p>
            </article>
            <p v-if="!traceData.product_reregistration.length" class="muted">本清单无实物商品条线</p>
          </section>
        </div>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="traceData = null">关闭回查</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { createEntry, runAction } from '@/api/backend-service'
import {
  deliveryOverview,
  endExhibition,
  getDeliveryTrace,
  issueDeliveryLine,
  listConfirmedCooperations,
  listDeliveryLists,
  submitDeliveryList,
} from '@/api/delivery-api'
import type {
  DeliveryLine,
  DeliveryList,
  DeliveryOverview,
  DeliveryTrace,
} from '@/api/delivery-api'
import type { ActionResult, EntryRow } from '@/data/types'

interface LineForm {
  件号: string
  成果名称: string
  范围: string
  已归还: boolean
  协议覆盖: boolean
  争议: boolean
  在保护期: boolean
  争议原因: string
  保护期至: string
  原因: string
  原批准展示期: string
  展示期结束: string
  保留方: string
  保留依据: string
  下一场: string
  下一期权利人: string
  独立许可编号: string
}

function emptyLine(): LineForm {
  return {
    件号: '',
    成果名称: '',
    范围: '样品归还',
    已归还: true,
    协议覆盖: true,
    争议: false,
    在保护期: false,
    争议原因: '',
    保护期至: '',
    原因: '',
    原批准展示期: '',
    展示期结束: '',
    保留方: '',
    保留依据: '',
    下一场: '',
    下一期权利人: '',
    独立许可编号: '',
  }
}

const SCENARIO_AGREEMENT_NO = 'COOP-JY-2025-001'
const SCENARIO_PARTNER = '原合作方·姑苏影像工作室'
const SCENARIO_NEXT_HOLDER = '下一期权利人·新文创公司'
const SCENARIO_LICENSE = 'LIC-NEXT-2026-007'

const lists = ref<DeliveryList[]>([])
const overview = ref<DeliveryOverview | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const notice = ref('')
const expanded = ref<Set<number>>(new Set())
const traceData = ref<DeliveryTrace | null>(null)

const showCreate = ref(false)
const submitting = ref(false)
const formError = ref('')
const agreements = ref<EntryRow[]>([])
const form = ref<{
  agreementId: number
  agreementNo: string
  listNo: string
  submitter: string
  items: LineForm[]
}>({
  agreementId: 0,
  agreementNo: '',
  listNo: '',
  submitter: '法务·林某',
  items: [emptyLine()],
})

const statCards = computed(() => [
  { label: '交割清单总数', value: overview.value?.list_count ?? lists.value.length },
  { label: '分件总数', value: overview.value?.line_count ?? lists.value.reduce((n, l) => n + l.items.length, 0) },
  { label: '已释放凭据', value: overview.value?.credential_count ?? lists.value.reduce((n, l) => n + l.credentials.length, 0) },
  { label: '产权已消费', value: overview.value?.consumed_count ?? 0 },
  { label: '待分项复核', value: overview.value?.review_held_count ?? 0 },
])

let requestNumber = 0

async function reload() {
  const current = ++requestNumber
  loading.value = true
  errorMessage.value = ''
  try {
    const [rows, ov] = await Promise.all([listDeliveryLists(), deliveryOverview().catch(() => null)])
    if (current !== requestNumber) return
    lists.value = rows
    overview.value = ov
    // 默认展开最新一张清单，方便法务核对逐条结论
    if (rows.length && expanded.value.size === 0) expanded.value = new Set([rows[0].id])
  } catch (error) {
    if (current === requestNumber) {
      errorMessage.value = error instanceof Error ? error.message : '交割清单读取失败'
    }
  } finally {
    if (current === requestNumber) loading.value = false
  }
}

function toggleExpand(id: number) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}

function conclusionClass(conclusion: string): string {
  if (conclusion.startsWith('已交割')) return 'ok'
  if (conclusion === '照片展示保留') return 'photo'
  if (conclusion === '保护期延期') return 'warn'
  if (conclusion === '争议待处理') return 'danger'
  return 'muted-badge'
}

function listBadgeClass(lst: DeliveryList): string {
  if (lst.abnormal) return 'danger'
  if (lst.status === '已完成') return 'ok'
  return 'info'
}

function issuanceOf(lst: DeliveryList, line: DeliveryLine) {
  return lst.issuances?.find((item) => item.line_id === line.line_id) ?? null
}

function consumedCount(lst: DeliveryList): number {
  return lst.credentials.filter((c) => c.status === '已消费').length
}

function reviewHeld(lst: DeliveryList): number {
  return lst.issuances.filter((i) => i.status === '待分项复核').length
}

function credentialState(lst: DeliveryList, line: DeliveryLine): string {
  const cred = lst.credentials.find((c) => c.release_no === line.release_no)
  if (!cred) return line.凭据状态 ?? ''
  if (cred.status === '已消费') return `已由产权登记 ${cred.consumed_reg_no ?? cred.consumed_by_rights_id} 消费`
  return '已释放，待产权登记消费'
}

function periodText(period?: DeliveryTrace['photo_retention'][number]['原批准展示期']): string {
  if (!period) return ''
  return [period.start, period.end].filter(Boolean).join(' 至 ')
}

async function loadAgreements() {
  try {
    agreements.value = await listConfirmedCooperations()
  } catch {
    agreements.value = []
  }
}

async function openCreate() {
  formError.value = ''
  notice.value = ''
  form.value = {
    agreementId: 0,
    agreementNo: '',
    listNo: '',
    submitter: '法务·林某',
    items: [emptyLine()],
  }
  showCreate.value = true
  await loadAgreements()
}

function addLine() {
  form.value.items.push(emptyLine())
}

function removeLine(index: number) {
  form.value.items.splice(index, 1)
  if (!form.value.items.length) form.value.items.push(emptyLine())
}

function onAgreementChange() {
  const agreement = agreements.value.find((a) => Number(a.id) === form.value.agreementId)
  if (agreement) form.value.agreementNo = String(agreement['登记编号'] ?? '')
}

/** 一键载入题述标准场景；若标准协议尚不存在，则按平台契约先逐份签订。 */
async function loadScenario() {
  formError.value = ''
  try {
    let agreement = agreements.value.find((a) => String(a['登记编号']) === SCENARIO_AGREEMENT_NO)
    if (!agreement) {
      const created = (await createEntry('cooperation', {
        合作方: SCENARIO_PARTNER,
        合作内容: '苏绣合作项目到期交割：件甲样品归还；件乙成果已归还，含照片下一场展出保留与实物商品使用（文创商品登记）范围',
        签署日期: '2025-01-01',
        协议期限: '2025-01-01 至 2026-12-31',
        登记编号: SCENARIO_AGREEMENT_NO,
        负责人: '法务林某',
      })) as ActionResult & { entry?: EntryRow }
      if (!created.ok || !created.entry) throw new Error(created.message || '标准协议创建失败')
      await runAction('cooperation', Number(created.entry.id), '签订协议')
      await loadAgreements()
      agreement = agreements.value.find((a) => String(a['登记编号']) === SCENARIO_AGREEMENT_NO)
    }
    form.value.agreementId = agreement ? Number(agreement.id) : 0
    form.value.agreementNo = SCENARIO_AGREEMENT_NO
    form.value.listNo = 'DL-2026-EXP-001'
    form.value.items = [
      {
        ...emptyLine(),
        件号: '件甲',
        成果名称: '苏绣件甲·归还样品',
        范围: '样品归还',
      },
      {
        ...emptyLine(),
        件号: '件乙',
        成果名称: '苏绣件乙·照片展出范围',
        范围: '照片展示',
        原批准展示期: '2025-03-01 至 2026-08-31',
        展示期结束: '2026-08-31',
        保留方: SCENARIO_PARTNER,
        保留依据: '原协议第7条：原合作方合法保留下一场照片展出期限至2027春季展',
        下一场: '2027春季非遗展',
      },
      {
        ...emptyLine(),
        件号: '件乙',
        成果名称: '苏绣件乙·实物商品',
        范围: '实物商品使用',
        下一期权利人: SCENARIO_NEXT_HOLDER,
        独立许可编号: SCENARIO_LICENSE,
        原因: '下一期权利人持独立许可，可办实物商品登记；与照片展期分别核验',
      },
    ]
  } catch (error) {
    formError.value = error instanceof Error ? error.message : '标准场景载入失败'
  }
}

function toPayloadLine(line: LineForm) {
  return {
    件号: line.件号.trim(),
    成果名称: line.成果名称.trim(),
    范围: line.范围,
    已归还: line.已归还,
    协议覆盖: line.协议覆盖,
    争议: line.争议,
    争议原因: line.争议原因.trim(),
    在保护期: line.在保护期,
    保护期至: line.保护期至.trim(),
    原因: line.原因.trim(),
    原批准展示期: line.原批准展示期.trim(),
    展示期结束: line.展示期结束.trim(),
    保留方: line.保留方.trim(),
    保留依据: line.保留依据.trim(),
    下一场: line.下一场.trim(),
    下一期权利人: line.下一期权利人.trim(),
    独立许可编号: line.独立许可编号.trim(),
  }
}

async function submitList() {
  formError.value = ''
  if (!form.value.agreementNo.trim() && !form.value.agreementId) {
    formError.value = '请选择已签订协议，或填写协议编号/登记编号作为原协议引用'
    return
  }
  if (!form.value.items.length) {
    formError.value = '清单至少包含一条分件'
    return
  }
  for (let index = 0; index < form.value.items.length; index += 1) {
    const line = form.value.items[index]
    if (!line.件号.trim()) {
      formError.value = `第 ${index + 1} 条分件缺少件号`
      return
    }
    if (!line.范围) {
      formError.value = `第 ${index + 1} 条分件缺少交割范围`
      return
    }
  }
  submitting.value = true
  try {
    const result = await submitDeliveryList({
      清单编号: form.value.listNo.trim() || undefined,
      协议编号: form.value.agreementNo.trim() || undefined,
      协议id: form.value.agreementId || undefined,
      提交人: form.value.submitter.trim() || '法务',
      items: form.value.items.map(toPayloadLine),
    })
    if (!result.ok) {
      formError.value = result.errors?.length
        ? `${result.message}（${result.errors.join('；')}）`
        : result.message
      return
    }
    notice.value = result.idempotent
      ? `同一清单重复提交已幂等处理：${result.message}`
      : result.message
    showCreate.value = false
    if (result.entry?.id) expanded.value = new Set([result.entry.id])
    await reload()
  } catch (error) {
    formError.value = error instanceof Error ? error.message : '清单提交失败'
  } finally {
    submitting.value = false
  }
}

async function issueLine(lst: DeliveryList, line: DeliveryLine, mode: 'issue' | 'review') {
  errorMessage.value = ''
  try {
    const result = await issueDeliveryLine(lst.id, line.line_id, {
      mode,
      holder: line.independent_license?.holder ?? '',
      license_ref: line.independent_license?.license_no ?? '',
    })
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    notice.value = result.message
    await reload()
    expanded.value = new Set([...expanded.value, lst.id])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '实物使用办理失败'
  }
}

async function markExhibitionEnded(lst: DeliveryList) {
  errorMessage.value = ''
  try {
    const result = await endExhibition(lst.id)
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    notice.value = result.message
    await reload()
    expanded.value = new Set([...expanded.value, lst.id])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '展示结束登记失败'
  }
}

async function openTrace(listId: number) {
  errorMessage.value = ''
  try {
    traceData.value = await getDeliveryTrace(listId)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '证据回查失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.delivery-banner { margin: 8px 0; }
.notice-text { color: #17633a; background: #ecfdf3; border: 1px solid #abefc6; border-radius: 6px; padding: 8px 12px; font-size: 13px; }
.card { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 16px; }
.delivery-list { display: flex; flex-direction: column; gap: 12px; }
.delivery-card { background: #fff; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.delivery-card-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; padding: 12px 14px; cursor: pointer; flex-wrap: wrap; }
.delivery-card-title { display: flex; flex-direction: column; gap: 4px; font-size: 14px; }
.delivery-head-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.muted { color: var(--muted); font-size: 12px; }
.tiny { font-size: 11px; line-height: 1.5; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; border: 1px solid var(--border); background: #f2f4f7; color: #475467; white-space: nowrap; }
.badge.ok { background: #ecfdf3; border-color: #abefc6; color: #17633a; }
.badge.photo { background: #eef4ff; border-color: #b2ccff; color: #1849a9; }
.badge.warn { background: #fffaeb; border-color: #fedf89; color: #b54708; }
.badge.danger { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.badge.info { background: #eff8ff; border-color: #b2ddff; color: #175cd3; }
.badge.muted-badge { background: #f2f4f7; color: #475467; }
.bucket-chips { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 0 14px 12px; }
.chip { font-size: 12px; border: 1px solid var(--border); border-radius: 999px; padding: 2px 10px; background: #fafbfc; color: #344054; }
.chip.ok { background: #ecfdf3; border-color: #abefc6; color: #17633a; }
.chip.photo { background: #eef4ff; border-color: #b2ccff; color: #1849a9; }
.chip.warn { background: #fffaeb; border-color: #fedf89; color: #b54708; }
.chip.danger { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.chip-spacer { flex: 1; }
.btn.small { padding: 3px 10px; font-size: 12px; }
.delivery-lines-table { min-width: 1100px; }
.nowrap { white-space: nowrap; }
.reason-cell { min-width: 320px; max-width: 460px; line-height: 1.6; color: #344054; }
.ref-cell { min-width: 180px; color: #475467; }
.cred-no { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #175cd3; word-break: break-all; }
.scope-tag { display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 12px; background: #f2f4f7; white-space: nowrap; }
.scope-tag[data-scope='photo_exhibition'] { background: #eef4ff; color: #1849a9; }
.scope-tag[data-scope='physical_product'] { background: #ecfdf3; color: #17633a; }
.scope-tag[data-scope='sample_return'] { background: #f4f3ff; color: #5925dc; }
.wrap-actions { flex-direction: column; align-items: flex-start; gap: 4px; }
.delivery-modal { width: min(920px, 100%); }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px; }
.check-field { display: flex; align-items: center; gap: 6px; font-size: 13px; padding: 8px 0; }
.check-field input { width: auto; }
.span-2 { grid-column: span 2; }
.lines-editor { margin: 14px 0; border-top: 1px solid var(--border); padding-top: 12px; }
.lines-editor-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.line-editor-actions { display: flex; gap: 8px; }
.line-editor { border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 10px; background: #fafbfc; }
.line-editor-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; margin-bottom: 8px; }
.danger-link { color: #b42318; }
.evidence-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px; margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--border); }
.trace-modal { width: min(960px, 100%); }
.trace-principle { font-size: 12px; line-height: 1.7; background: #f9fafb; border-radius: 6px; padding: 8px 10px; }
.trace-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin: 12px 0; }
.trace-col h4 { margin: 0 0 8px; font-size: 14px; }
.trace-col.photo-col h4 { color: #1849a9; }
.trace-col.product-col h4 { color: #17633a; }
.trace-item { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #fff; }
.trace-item p { margin: 4px 0; font-size: 12.5px; line-height: 1.6; }
@media (max-width: 760px) {
  .form-grid, .evidence-grid, .trace-columns { grid-template-columns: 1fr; }
  .span-2 { grid-column: span 1; }
}
</style>
