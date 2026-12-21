<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Printer, Image as ImageIcon, Loader2 } from '@lucide/vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import type { Interpretation, PatrolItem, ReviewState } from '@/lib/patrol'
import type { PlotItem } from '@/lib/usePlots'
import {
  buildPatrolReport,
  loadOrthophotoImage,
  renderFieldMapDataUrl,
  renderPlotCropDataUrl,
  type ReportScope,
} from '@/lib/patrolReport'

const open = defineModel<boolean>('open', { required: true })

const props = defineProps<{
  taskId: string
  projectTitle: string
  revision?: string
  formulas: string[]
  limits: string[]
  totalPlots: number
  items: PatrolItem[]
  states: Record<number, ReviewState>
  results: Record<number, Interpretation>
  plots?: PlotItem[]
  orthophotoUrl?: string
}>()

const scope = ref<ReportScope>('all')
const includeImages = ref(true)
const loadingImages = ref(false)
const fieldMapUrl = ref<string | null>(null)
const cropUrls = ref<Record<number, string>>({})
const imageError = ref(false)

let cachedUrl = ''
let cachedImg: HTMLImageElement | null = null

const report = computed(() =>
  buildPatrolReport({
    taskId: props.taskId,
    projectTitle: props.projectTitle,
    revision: props.revision,
    formulas: props.formulas,
    scope: scope.value,
    limits: props.limits,
    totalPlots: props.totalPlots,
    items: props.items,
    states: props.states,
    results: props.results,
    plots: props.plots,
  }),
)

const stateLabels: Record<ReviewState, string> = {
  pending: '待查看',
  viewed: '已查看',
  visit: '列入現勘',
}

function stateBadgeClass(state: ReviewState) {
  if (state === 'visit') return 'bg-teal-100 text-teal-800 border-teal-300'
  if (state === 'viewed') return 'bg-slate-100 text-slate-700 border-slate-300'
  return 'bg-amber-100 text-amber-800 border-amber-300'
}

async function generateImages() {
  if (!open.value || !includeImages.value || !props.orthophotoUrl) {
    fieldMapUrl.value = null
    cropUrls.value = {}
    return
  }
  loadingImages.value = true
  imageError.value = false
  try {
    let img = cachedImg
    if (cachedUrl !== props.orthophotoUrl || !img) {
      img = await loadOrthophotoImage(props.orthophotoUrl)
      cachedUrl = props.orthophotoUrl
      cachedImg = img
    }
    if (!img) {
      fieldMapUrl.value = null
      cropUrls.value = {}
      imageError.value = true
      return
    }
    const allPlots = props.plots ?? []
    fieldMapUrl.value = allPlots.length
      ? renderFieldMapDataUrl(img, allPlots, report.value.entries)
      : null

    const nextCrops: Record<number, string> = {}
    for (const entry of report.value.entries) {
      const crop = renderPlotCropDataUrl(img, entry.coords, entry.state)
      if (crop) nextCrops[entry.item.number] = crop
    }
    cropUrls.value = nextCrops
  } finally {
    loadingImages.value = false
  }
}

watch([open, includeImages, scope, () => props.orthophotoUrl, () => props.revision], () => {
  if (open.value) void generateImages()
})

watch(open, (isOpen) => {
  if (isOpen) {
    scope.value = 'all'
    void generateImages()
  }
})

function printPdf() {
  window.print()
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogContent
      class="sm:max-w-5xl w-[96vw] max-h-[92vh] flex flex-col p-0 gap-0 overflow-hidden print:static print:inset-auto print:translate-x-0 print:translate-y-0 print:max-w-full print:w-full print:max-h-none print:h-auto print:overflow-visible print:border-0 print:rounded-none print:shadow-none print:p-0 print:m-0"
    >
      <DialogHeader class="px-5 py-3.5 border-b shrink-0 no-print print:hidden">
        <div class="flex flex-wrap items-center justify-between gap-3 pr-6">
          <div>
            <DialogTitle class="text-base">現場探勘報告預覽</DialogTitle>
            <DialogDescription class="text-xs mt-0.5">
              可切換範圍與附圖，點擊「列印／另存 PDF」輸出 A4 紙本或電子檔。
            </DialogDescription>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <div class="inline-flex rounded-lg border bg-muted/40 p-0.5 text-xs">
              <button
                type="button"
                class="px-2.5 py-1 rounded-md cursor-pointer transition-colors"
                :class="scope === 'all' ? 'bg-background font-medium shadow-xs' : 'text-muted-foreground hover:text-foreground'"
                @click="scope = 'all'"
              >
                全部警示（{{ report.alertPlotCount }}）
              </button>
              <button
                type="button"
                class="px-2.5 py-1 rounded-md cursor-pointer transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                :class="scope === 'visit' ? 'bg-background font-medium shadow-xs' : 'text-muted-foreground hover:text-foreground'"
                :disabled="report.visitCount === 0"
                @click="scope = 'visit'"
              >
                僅含現勘（{{ report.visitCount }}）
              </button>
            </div>

            <label
              v-if="orthophotoUrl"
              class="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5 rounded-lg border cursor-pointer select-none hover:bg-muted/40"
            >
              <input v-model="includeImages" type="checkbox" class="accent-teal-700" />
              <ImageIcon class="size-3.5" />
              附圖
            </label>

            <Button
              size="sm"
              class="bg-teal-700 text-white hover:bg-teal-800 cursor-pointer gap-1.5"
              :disabled="loadingImages"
              @click="printPdf"
            >
              <Loader2 v-if="loadingImages" class="size-3.5 animate-spin" />
              <Printer v-else class="size-3.5" />
              列印／另存 PDF
            </Button>
          </div>
        </div>
      </DialogHeader>

      <!-- 報告預覽與列印主體（一律白底深字） -->
      <div class="flex-1 min-h-0 overflow-y-auto bg-slate-100 p-4 sm:p-6 print:block print:overflow-visible print:max-h-none print:h-auto print:bg-white print:p-0">
        <article
          class="patrol-print-root mx-auto max-w-[210mm] bg-white text-slate-900 rounded-lg shadow-sm border border-slate-200 p-6 sm:p-8 space-y-6"
        >
          <!-- 標題欄 -->
          <header class="border-b-2 border-slate-800 pb-4 flex flex-wrap justify-between gap-4">
            <div>
              <p class="text-[11px] font-semibold tracking-wider text-teal-700 uppercase">
                AgriVision Field Scouting Report
              </p>
              <h1 class="text-2xl font-bold text-slate-900 mt-0.5">現場探勘報告</h1>
              <p class="text-sm text-slate-700 mt-1">
                專案：<strong>{{ report.projectTitle }}</strong>
              </p>
            </div>
            <div class="text-xs text-slate-600 space-y-1 sm:text-right tabular-nums">
              <p>產出時間：{{ report.generatedAt }}</p>
              <p>統計版本：{{ report.revisionShort }}</p>
              <p>
                報告範圍：{{ report.scope === 'visit' ? '僅含列入現勘' : '全部觸發警示小區' }}
              </p>
              <p>分析指標：{{ report.formulas.join(' · ') }}</p>
            </div>
          </header>

          <!-- 一、摘要總覽 -->
          <section class="space-y-2.5">
            <h2 class="text-sm font-bold text-slate-900 border-l-4 border-teal-700 pl-2">
              一、摘要總覽
            </h2>
            <div class="grid grid-cols-2 sm:grid-cols-5 gap-2.5 text-center">
              <div class="border border-slate-200 rounded-md p-2.5 bg-slate-50">
                <p class="text-[11px] text-slate-500">全田小區</p>
                <p class="text-lg font-bold tabular-nums">{{ report.totalPlots }}</p>
              </div>
              <div class="border border-slate-200 rounded-md p-2.5 bg-slate-50">
                <p class="text-[11px] text-slate-500">觸發警示區</p>
                <p class="text-lg font-bold tabular-nums text-amber-700">{{ report.alertPlotCount }}</p>
              </div>
              <div class="border border-slate-200 rounded-md p-2.5 bg-slate-50">
                <p class="text-[11px] text-slate-500">警示總筆數</p>
                <p class="text-lg font-bold tabular-nums">{{ report.totalAlerts }}</p>
              </div>
              <div class="border border-slate-200 rounded-md p-2.5 bg-slate-50">
                <p class="text-[11px] text-slate-500">複查進度</p>
                <p class="text-lg font-bold tabular-nums">{{ report.reviewedCount }} / {{ report.alertPlotCount }}</p>
              </div>
              <div class="border border-teal-200 rounded-md p-2.5 bg-teal-50 col-span-2 sm:col-span-1">
                <p class="text-[11px] text-teal-700">列入現勘</p>
                <p class="text-lg font-bold tabular-nums text-teal-800">{{ report.visitCount }}</p>
              </div>
            </div>
            <div
              v-if="report.limits.length"
              class="border border-amber-300 bg-amber-50 rounded-md px-3 py-2 text-xs text-amber-900 space-y-0.5"
            >
              <p class="font-semibold">資料限制提醒：</p>
              <p v-for="msg in report.limits" :key="msg">• {{ msg }}</p>
            </div>
          </section>

          <!-- 二、全田標註地圖 -->
          <section v-if="includeImages" class="space-y-2.5 patrol-avoid-break">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h2 class="text-sm font-bold text-slate-900 border-l-4 border-teal-700 pl-2">
                二、全田標註地圖
              </h2>
              <div class="flex items-center gap-3 text-[11px] text-slate-600">
                <span class="inline-flex items-center gap-1">
                  <span class="size-2.5 rounded-sm bg-teal-700 inline-block" />列入現勘
                </span>
                <span class="inline-flex items-center gap-1">
                  <span class="size-2.5 rounded-sm bg-amber-600 inline-block" />警示小區
                </span>
                <span class="inline-flex items-center gap-1">
                  <span class="size-2.5 rounded-sm bg-slate-500/60 inline-block" />其他小區
                </span>
              </div>
            </div>
            <div
              v-if="loadingImages"
              class="border border-dashed border-slate-300 rounded-md py-8 text-center text-xs text-slate-500"
            >
              正在產生標註地圖與小區裁圖…
            </div>
            <div
              v-else-if="fieldMapUrl"
              class="border border-slate-200 rounded-md overflow-hidden bg-slate-50"
            >
              <img :src="fieldMapUrl" alt="全田標註地圖" class="w-full h-auto max-h-[380px] object-contain mx-auto" />
            </div>
            <p v-else-if="imageError" class="text-xs text-amber-800 bg-amber-50 border border-amber-200 rounded-md px-3 py-2">
              正射影像暫時無法載入，以下仍保留完整數據與現場查核清單。
            </p>
          </section>

          <!-- 三、現場查核順序總表 -->
          <section class="space-y-2.5">
            <h2 class="text-sm font-bold text-slate-900 border-l-4 border-teal-700 pl-2">
              三、現場查核順序清單
            </h2>
            <p class="text-[11px] text-slate-500">
              依觸發警示之指標數由多至少排序；筆數僅供閱讀與巡查順序參考，不代表病害或異常嚴重度。
            </p>
            <div v-if="!report.entries.length" class="border border-slate-200 rounded-md py-6 text-center text-sm text-slate-500">
              目前範圍內沒有可列出的小區。
            </div>
            <table v-else class="w-full text-xs border-collapse">
              <thead>
                <tr class="bg-slate-100 text-slate-700 border-y border-slate-300">
                  <th class="text-left py-2 px-2.5">小區</th>
                  <th class="text-left py-2 px-2.5">處理組</th>
                  <th class="text-left py-2 px-2.5">狀態</th>
                  <th class="text-left py-2 px-2.5">觸發指標</th>
                  <th class="text-center py-2 px-2.5 w-20">現場確認</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="entry in report.entries"
                  :key="entry.item.number"
                  class="border-b border-slate-200 patrol-avoid-break"
                >
                  <td class="py-2 px-2.5 font-semibold tabular-nums">#{{ entry.item.number }}</td>
                  <td class="py-2 px-2.5">{{ entry.item.group }}</td>
                  <td class="py-2 px-2.5">
                    <span
                      class="inline-block px-1.5 py-0.5 rounded border text-[11px] font-medium"
                      :class="stateBadgeClass(entry.state)"
                    >
                      {{ stateLabels[entry.state] }}
                    </span>
                  </td>
                  <td class="py-2 px-2.5">
                    {{ entry.item.alerts.length }} 項（{{ entry.item.alerts.map(a => a.formula_id).join('、') }}）
                  </td>
                  <td class="py-2 px-2.5 text-center text-sm text-slate-600">☐</td>
                </tr>
              </tbody>
            </table>
          </section>

          <!-- 四、逐區探勘卡片 -->
          <section v-if="report.entries.length" class="space-y-4">
            <h2 class="text-sm font-bold text-slate-900 border-l-4 border-teal-700 pl-2">
              四、逐區探勘明細
            </h2>

            <div
              v-for="entry in report.entries"
              :key="entry.item.number"
              class="patrol-avoid-break border border-slate-300 rounded-lg overflow-hidden"
            >
              <div class="bg-slate-100 border-b border-slate-300 px-3.5 py-2 flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="font-bold text-sm tabular-nums">#{{ entry.item.number }}</span>
                  <span class="text-sm font-semibold text-slate-800">{{ entry.item.group }}</span>
                  <span class="text-xs text-slate-600">· {{ entry.item.alerts.length }} 項指標提醒</span>
                </div>
                <span
                  class="px-2 py-0.5 rounded border text-[11px] font-medium"
                  :class="stateBadgeClass(entry.state)"
                >
                  {{ stateLabels[entry.state] }}
                </span>
              </div>

              <div class="p-3.5 space-y-3">
                <div class="flex flex-col sm:flex-row gap-3.5 items-start">
                  <div class="flex-1 min-w-0 w-full overflow-x-auto print:overflow-visible">
                    <table class="w-full text-[11px] tabular-nums border-collapse">
                      <thead>
                        <tr class="text-slate-600 border-b border-slate-300 text-right">
                          <th class="text-left py-1.5 pr-2">指標</th>
                          <th class="py-1.5 px-1.5">小區值</th>
                          <th class="py-1.5 px-1.5">組均值</th>
                          <th class="py-1.5 px-1.5">中位數</th>
                          <th class="py-1.5 px-1.5">CV%</th>
                          <th class="text-center py-1.5 pl-1.5">方向</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr
                          v-for="a in entry.item.alerts"
                          :key="a.formula_id"
                          class="border-b border-slate-200 text-right"
                        >
                          <td class="text-left py-1.5 pr-2 font-semibold">{{ a.formula_id }}</td>
                          <td class="py-1.5 px-1.5 font-semibold">{{ a.value.toFixed(4) }}</td>
                          <td class="py-1.5 px-1.5">{{ a.group_mean.toFixed(4) }}</td>
                          <td class="py-1.5 px-1.5">{{ a.group_median.toFixed(4) }}</td>
                          <td class="py-1.5 px-1.5">{{ a.group_cv_pct?.toFixed(2) ?? '—' }}</td>
                          <td class="text-center py-1.5 pl-1.5">
                            {{ a.direction === 'high' ? '偏高' : '偏低' }}
                          </td>
                        </tr>
                      </tbody>
                    </table>
                    <div class="mt-2 space-y-0.5 text-[11px] text-slate-600 leading-relaxed">
                      <p v-for="a in entry.item.alerts" :key="a.formula_id">
                        <strong>{{ a.formula_id }}：</strong>{{ a.reason }}
                      </p>
                    </div>
                  </div>

                  <div
                    v-if="includeImages && cropUrls[entry.item.number]"
                    class="sm:w-40 print:w-36 shrink-0 space-y-1"
                  >
                    <div class="border border-slate-200 rounded overflow-hidden bg-slate-50">
                      <img
                        :src="cropUrls[entry.item.number]"
                        :alt="`小區 #${entry.item.number} RGB 局部圖`"
                        class="w-full h-auto max-h-40 object-contain mx-auto"
                      />
                    </div>
                    <p class="text-[10px] text-center text-slate-500">
                      RGB 局部圖（含周邊環境）
                    </p>
                  </div>
                </div>

                <!-- AI 分析（若有） -->
                <div v-if="entry.analysis" class="bg-teal-50/70 border border-teal-200 rounded-md p-2.5 text-xs space-y-1 leading-relaxed">
                  <p class="font-semibold text-teal-900">AI 深入分析（供現勘參考，待人工確認）</p>
                  <p><strong>原圖觀察：</strong>{{ entry.analysis.observation }}</p>
                  <p><strong>可能原因（待查）：</strong>{{ entry.analysis.hypothesis }}</p>
                  <p><strong>現場查核：</strong>{{ entry.analysis.action }}</p>
                  <p class="text-slate-600"><strong>判讀限制：</strong>{{ entry.analysis.limitation }}</p>
                </div>
                <p v-else class="text-[11px] text-slate-500 bg-slate-50 border border-slate-200 rounded px-2.5 py-1.5">
                  尚未執行 AI 深入分析，請依數值與 RGB 影像進行現場人工核對。
                </p>

                <!-- 現場勾選與手寫備註 -->
                <div class="border-t border-dashed border-slate-300 pt-2.5 space-y-2 text-xs text-slate-700">
                  <p class="flex flex-wrap gap-x-3 gap-y-1">
                    <span class="font-semibold">現場狀況：</span>
                    <span>☐ 灌溉／積水</span>
                    <span>☐ 病蟲害</span>
                    <span>☐ 藥害</span>
                    <span>☐ 雜草／缺株</span>
                    <span>☐ 標註偏差</span>
                    <span>☐ 其他</span>
                  </p>
                  <div class="space-y-2 pt-0.5">
                    <div class="border-b border-slate-300 h-4 text-[11px] text-slate-400">備註：</div>
                    <div class="border-b border-slate-300 h-4" />
                  </div>
                </div>
              </div>
            </div>
          </section>

          <!-- 五、方法與免責說明 -->
          <footer class="border-t border-slate-300 pt-3 text-[11px] text-slate-500 space-y-1 leading-relaxed patrol-avoid-break">
            <p>• 本報告由唯讀統計與單區影像彙整產生，未修改原始小區標註，亦未自動刪除離群值。</p>
            <p>• 指標均值接近零時，變異係數（CV%）對微小變動較為敏感，判讀時請一併對照原值與同組中位數。</p>
            <p>• 本報告僅供田間巡查優先順序參考，不構成法定藥效、病害確診或用藥建議。</p>
          </footer>
        </article>
      </div>
    </DialogContent>
  </Dialog>
</template>
