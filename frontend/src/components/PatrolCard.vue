<script setup lang="ts">
import { ChevronDown, LocateFixed, Sparkles, Check, MapPin, Undo2 } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { Interpretation, PatrolItem, ReviewState } from '@/lib/patrol'

defineProps<{
  item: PatrolItem
  state: ReviewState
  open: boolean
  result?: Interpretation
  error?: string
  busy?: number
}>()
defineEmits<{
  toggle: []
  locate: []
  review: []
  mark: [state: ReviewState]
}>()
const labels = { pending: '待查看', viewed: '已查看', visit: '現勘' }
</script>

<template>
  <article class="rounded-xl border bg-card overflow-hidden" :class="open && 'border-teal-600/50'">
    <button type="button" class="flex items-center text-left gap-2 w-full p-3 hover:bg-muted/50 cursor-pointer"
      :aria-expanded="open" @click="$emit('toggle')">
      <span class="shrink-0 font-semibold text-sm tabular-nums">#{{ item.number }}</span>
      <span class="min-w-0 flex-1">
        <span class="block truncate text-xs font-medium">{{ item.group }}</span>
        <span class="text-[11px] text-muted-foreground">{{ item.alerts.length }} 項 · {{ item.alerts.map(a => a.formula_id).join(' ') }}</span>
      </span>
      <span class="text-[11px] shrink-0 font-medium"
        :class="state === 'pending' ? 'text-amber-700 dark:text-amber-400' : 'text-teal-700 dark:text-teal-300'">
        {{ busy === item.number ? '判讀中' : labels[state] }}
      </span>
      <ChevronDown class="size-3.5 shrink-0" :class="open && 'rotate-180'" />
    </button>
    <div v-if="open" class="border-t p-3 space-y-3 text-xs">
      <div class="overflow-x-auto">
        <table class="w-full text-right tabular-nums text-[11px] whitespace-nowrap">
          <thead class="text-muted-foreground">
            <tr><th class="text-left">指標</th><th>小區</th><th>組均值</th><th>中位數</th><th>CV%</th></tr>
          </thead>
          <tbody>
            <tr v-for="a in item.alerts" :key="a.formula_id" class="border-b border-border/50">
              <th class="text-left py-1.5">{{ a.formula_id }}</th>
              <td class="font-semibold">{{ a.value.toFixed(4) }}</td><td>{{ a.group_mean.toFixed(4) }}</td>
              <td>{{ a.group_median.toFixed(4) }}</td><td>{{ a.group_cv_pct?.toFixed(2) ?? '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <details class="text-muted-foreground leading-relaxed">
        <summary class="cursor-pointer">查看警示原因</summary>
        <p v-for="a in item.alerts" :key="a.formula_id" class="mt-1"><b>{{ a.formula_id }}</b> {{ a.reason }}</p>
        <p class="mt-1">均值接近零時 CV 可能偏大，請一併比對原值。</p>
      </details>
      <div class="flex flex-wrap gap-1.5">
        <Button size="sm" variant="outline" class="text-xs" @click="$emit('locate')"><LocateFixed />定位原圖</Button>
        <Button v-if="!result" size="sm" class="text-xs bg-teal-700 text-white hover:bg-teal-800"
          :disabled="busy != null" @click="$emit('review')">
          <Sparkles />{{ busy === item.number ? '判讀中…' : error ? '重試判讀' : 'AI 深入分析' }}
        </Button>
      </div>
      <p v-if="!result" class="text-[11px] text-muted-foreground">點擊分析會將本區裁圖與警示數據送至 AI 模型，使用一次 AI 額度。</p>
      <p v-if="error" role="alert" class="text-destructive">{{ error }}</p>
      <dl v-if="result" class="space-y-1.5 bg-muted/50 rounded-lg p-2.5 leading-relaxed" aria-live="polite">
        <dt class="font-semibold">原圖觀察</dt><dd>{{ result.observation }}</dd>
        <dt class="font-semibold">可能原因（待查）</dt><dd>{{ result.hypothesis }}</dd>
        <dt class="font-semibold text-teal-700 dark:text-teal-300">現場查核</dt><dd>{{ result.action }}</dd>
        <dt class="font-semibold">判讀限制</dt><dd>{{ result.limitation }}</dd>
      </dl>
      <div class="flex flex-wrap gap-1.5 border-t pt-2">
        <Button v-if="state !== 'visit'" size="sm" variant="secondary" class="text-xs" @click="$emit('mark', 'visit')"><MapPin />列入現勘</Button>
        <Button v-if="state !== 'viewed'" size="sm" variant="outline" class="text-xs" @click="$emit('mark', 'viewed')"><Check />已查看</Button>
        <Button v-if="state !== 'pending'" size="sm" variant="ghost" class="text-xs" @click="$emit('mark', 'pending')"><Undo2 />撤銷</Button>
      </div>
    </div>
  </article>
</template>
