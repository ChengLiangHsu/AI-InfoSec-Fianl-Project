<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ClipboardCopy, ChevronDown, ScanSearch, ArrowRight, FileText } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { ReviewState } from '@/lib/patrol'
import type { PlotItem } from '@/lib/usePlots'
import type { PlotsStatisticsBatch } from '@/lib/usePlotsStatistics'
import { usePatrolReview } from '@/lib/usePatrolReview'
import PatrolCard from './PatrolCard.vue'
import PatrolReportDialog from './PatrolReportDialog.vue'

const props = defineProps<{
  task: string
  title: string
  batch: PlotsStatisticsBatch
  formulas: string[]
  plots?: PlotItem[]
  orthophotoUrl?: string
}>()
const emit = defineEmits<{ locate: [number: number]; unsaved: [value: boolean] }>()
const {
  items, limits, active, states, results, errors, pending, visits, busy, text, manualCopy, unsaved,
  stateOf, mark, review, copyVisits,
} = usePatrolReview(props)
const expanded = defineModel<boolean>('expanded', { required: true })
const reportOpen = ref(false)
const list = ref<HTMLElement>()
const total = computed(() => items.value.reduce((sum, item) => sum + item.alerts.length, 0))
const reviewed = computed(() => items.value.length - pending.value.length)

watch(unsaved, value => emit('unsaved', value), { immediate: true })

function focusCard(number?: number) {
  if (number == null) return
  active.value = number
  emit('locate', number)
  nextTick(() => {
    const card = list.value?.querySelector<HTMLElement>(`[data-plot="${number}"]`)
    if (card && list.value) list.value.scrollTop += card.getBoundingClientRect().top - list.value.getBoundingClientRect().top
  })
}

function updateState(number: number, state: ReviewState) {
  focusCard(mark(number, state))
}
</script>

<template>
  <section class="flex flex-col min-h-0 border rounded-2xl bg-card overflow-hidden shadow-xs"
    :class="expanded ? 'flex-1' : 'shrink-0'" aria-label="巡田摘要">
    <button type="button" class="flex shrink-0 gap-2.5 items-center p-3 text-left hover:bg-muted/30 cursor-pointer"
      :aria-expanded="expanded" @click="expanded = !expanded">
      <ScanSearch class="size-5 text-teal-700 dark:text-teal-300 shrink-0" />
      <span class="flex-1">
        <span class="text-sm font-semibold">AI 巡田摘要</span>
        <span class="block text-xs text-muted-foreground mt-0.5">全田 {{ batch.plots.length }} 區 · {{ total }} 筆警示 · {{ pending.length }} 區待查看</span>
      </span>
      <ChevronDown class="size-4 shrink-0" :class="expanded && 'rotate-180'" />
    </button>
    <template v-if="expanded">
      <div class="shrink-0 border-t px-3 py-2 space-y-2">
        <div class="text-xs flex items-center justify-between">
          <span>複查進度　{{ reviewed }} / {{ items.length }}</span>
          <Button v-if="pending[0]" size="sm" variant="ghost" class="text-xs h-7 text-teal-700 dark:text-teal-300"
            @click="focusCard(pending[0].number)">{{ reviewed ? '繼續複查' : '開始複查' }}<ArrowRight /></Button>
        </div>
        <div class="bg-muted rounded-full h-1.5 overflow-hidden">
          <div class="bg-teal-600 h-full transition-all" :style="{ width: (items.length ? 100 * reviewed / items.length : 0) + '%' }" />
        </div>
      </div>
      <div ref="list" class="flex-1 min-h-0 overflow-y-auto p-2.5 space-y-2 bg-muted/25">
        <p class="text-[11px] text-muted-foreground">{{ formulas.join(' · ') }} ｜ 依警示項數排序，未評定嚴重度。</p>
        <p v-for="msg in limits" :key="msg" class="text-xs text-amber-700 dark:text-amber-400">{{ msg }}</p>
        <p v-if="!items.length" class="text-sm py-5 text-center">目前規則未觸發警示</p>
        <PatrolCard v-for="item in items" :key="item.number" :data-plot="item.number"
          :item="item" :state="stateOf(item.number)" :open="active === item.number"
          :busy="busy" :error="errors[item.number]" :result="results[item.number]"
          @toggle="active = active === item.number ? undefined : item.number"
          @locate="focusCard(item.number)" @review="review(item)" @mark="updateState(item.number, $event)" />
      </div>
      <footer class="p-3 border-t shrink-0 space-y-1.5">
        <Button class="w-full text-xs bg-teal-700 text-white hover:bg-teal-800 cursor-pointer" size="sm"
          :disabled="!items.length" @click="reportOpen = true">
          <FileText />產生探勘報告（PDF）
        </Button>
        <Button class="w-full text-xs cursor-pointer" variant="outline" size="sm" :disabled="!visits.length" @click="copyVisits">
          <ClipboardCopy />{{ visits.length && !unsaved ? '已複製' : '複製現勘清單' }}（{{ visits.length }}）
        </Button>
        <textarea v-if="manualCopy && text" :value="text" readonly aria-label="手動複製現勘清單"
          class="w-full border rounded text-xs p-1" @focus="($event.target as HTMLTextAreaElement).select()" />
        <p class="text-[11px] text-muted-foreground">{{ manualCopy ? '請選取文字手動複製。' : '複查進度僅保留於本次工作區。' }}</p>
      </footer>
    </template>
    <PatrolReportDialog
      v-model:open="reportOpen"
      :task-id="task"
      :project-title="title"
      :revision="batch.patrol_revision"
      :formulas="formulas"
      :limits="limits"
      :total-plots="batch.plots.length"
      :items="items"
      :states="states"
      :results="results"
      :plots="plots"
      :orthophoto-url="orthophotoUrl"
    />
  </section>
</template>
