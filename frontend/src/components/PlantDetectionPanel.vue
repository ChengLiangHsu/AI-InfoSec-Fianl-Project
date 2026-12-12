<script setup lang="ts">
import { ref } from 'vue'
import { ScanLine, ChevronRight, ChevronLeft, RotateCcw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import type { Adjustment } from '@/lib/usePlantDetection'

defineProps<{
  phase: string; error: string; total: number; pending: number; included: number
}>()
defineEmits<{ confirm: []; cancel: []; retry: [] }>()
const adjustment = defineModel<Adjustment>({ required: true })
const collapsed = ref(false)
const controls = [
  { key: 'width', name: '框寬', min: 20, max: 200, unit: '%' },
  { key: 'height', name: '框高', min: 20, max: 200, unit: '%' },
  { key: 'angle', name: '旋轉', min: -90, max: 90, unit: '°' },
] as const
</script>

<template>
  <section class="absolute right-4 top-1/2 z-20 max-h-[calc(100%-9rem)] max-w-[calc(100%-2rem)] -translate-y-1/2 overflow-y-auto rounded-2xl border border-white/15 bg-zinc-950/90 p-3 text-xs text-zinc-100 shadow-2xl backdrop-blur-md"
    :class="collapsed ? '' : 'w-72'" aria-label="自動框選小區">
    <header class="flex items-center gap-2">
      <ScanLine v-if="!collapsed" class="size-4 text-emerald-300" />
      <strong v-if="!collapsed" class="mr-auto text-sm">自動框選小區</strong>
      <button v-if="total" class="flex cursor-pointer items-center gap-1 text-zinc-300 hover:text-white"
        :aria-label="collapsed ? '展開預覽設定' : '收合預覽設定'" @click="collapsed = !collapsed">
        <template v-if="collapsed"><ChevronLeft class="size-4" />預覽 {{ included }}</template>
        <ChevronRight v-else class="size-4" />
      </button>
    </header>
    <div v-if="!collapsed" class="mt-3 space-y-3">
      <div aria-live="polite">
        <p v-if="phase === 'loading'" class="flex items-center gap-2"><Spinner />正在掃描整張正射圖…</p>
        <p v-else-if="error" class="text-rose-300">{{ error }}</p>
        <p v-else-if="!total">沒有找到可新增的植株。可改用手動繪製或網格。</p>
        <template v-else>
          <p>找到 {{ total }} 個候選框 <span class="text-zinc-400">· 已略過既有小區</span></p>
          <div class="mt-2 flex justify-between rounded-lg bg-white/5 p-2 tabular-nums">
            <span class="text-emerald-300">加入 {{ included }}</span>
            <span class="text-yellow-300">待確認 {{ pending }}</span>
            <span class="text-zinc-400">排除 {{ total - included - pending }}</span>
          </div>
        </template>
      </div>
      <template v-if="total">
        <p class="leading-5 text-zinc-300">點框切換加入或排除，拖曳可移動單株。僅綠色實線框會新增為對照組（CK）。</p>
        <label v-for="control in controls" :key="control.key" class="flex items-center gap-2">
          {{ control.name }}
          <input type="range" :aria-label="control.name" :min="control.min" :max="control.max"
            class="min-w-0 flex-1 accent-emerald-400" :value="adjustment[control.key]"
            @input="adjustment = { ...adjustment, [control.key]: ($event.target as HTMLInputElement).valueAsNumber }" />
          <span class="w-10 text-right tabular-nums">{{ adjustment[control.key] }}{{ control.unit }}</span>
        </label>
        <button class="flex cursor-pointer items-center gap-1 text-zinc-300 hover:text-white"
          @click="adjustment = { width: 100, height: 100, angle: 0 }"><RotateCcw class="size-3" />重設尺寸與角度</button>
      </template>
      <footer class="flex justify-end gap-2 border-t border-white/10 pt-3">
        <Button size="sm" variant="ghost" @click="$emit('cancel')">取消</Button>
        <Button v-if="error" size="sm" @click="$emit('retry')">重新掃描</Button>
        <Button v-if="total" size="sm" class="bg-emerald-600 text-white hover:bg-emerald-500" :disabled="!included"
          @click="$emit('confirm')">確認新增 {{ included }} 區</Button>
      </footer>
    </div>
  </section>
</template>
