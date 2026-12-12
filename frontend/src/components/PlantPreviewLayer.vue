<script setup lang="ts">
import type { CanvasViewport } from '@/lib/useCanvasViewport'
import type { NormalizedPoint } from '@/lib/usePlots'
import type { PlantPreview } from '@/lib/usePlantDetection'

const props = defineProps<{ previews: PlantPreview[]; viewport: CanvasViewport }>()
const emit = defineEmits<{
  toggle: [index: number]
  move: [index: number, center: NormalizedPoint]
}>()

const colors = { include: '#34d399', review: '#facc15', exclude: '#a1a1aa' }
let drag: { index: number; pointer: number; origin: NormalizedPoint; start: PointerEvent; moved: boolean } | null = null

function screenPoints(points: NormalizedPoint[]) {
  return points.map(point => {
    const { x, y } = props.viewport.normalizedToScreen(point)
    return `${x},${y}`
  }).join(' ')
}

function start(event: PointerEvent, index: number) {
  if (event.button !== 0 || drag) return
  const element = event.currentTarget as SVGPolygonElement
  element.setPointerCapture(event.pointerId)
  drag = { pointer: event.pointerId, index, start: event, origin: props.previews[index].center, moved: false }
}

function move(event: PointerEvent) {
  if (!drag || drag.pointer !== event.pointerId) return
  const dx = event.clientX - drag.start.clientX, dy = event.clientY - drag.start.clientY
  if (!drag.moved && Math.hypot(dx, dy) < 4) return
  drag.moved = true
  const { x, y } = props.viewport.normalizedToScreen(drag.origin)
  emit('move', drag.index, props.viewport.screenToNormalized(x + dx, y + dy))
}

function finish(event: PointerEvent) {
  if (!drag || drag.pointer !== event.pointerId) return
  if (!drag.moved) emit('toggle', drag.index)
  drag = null
}
</script>

<template>
  <svg class="pointer-events-none absolute inset-0 size-full" aria-label="單株小區預覽">
    <polygon
      v-for="(item, index) in previews" :key="index"
      class="pointer-events-auto cursor-move touch-none hover:stroke-white"
      :points="screenPoints(item.points)" :stroke="colors[item.state]" :fill="colors[item.state]"
      :fill-opacity="item.state === 'exclude' ? .03 : .14" :data-state="item.state"
      :stroke-dasharray="item.state === 'include' ? undefined : '5 3'" stroke-width="2"
      @pointerdown="start($event, index)" @pointermove="move" @pointerup="finish"
      @lostpointercapture="drag = null" @mousedown.left.stop @dblclick.stop
    />
  </svg>
</template>
