import { computed, ref, type Ref } from 'vue'
import { parseCoords, serializePoints, type NormalizedPoint, type PlotItem } from './usePlots'

interface ScanResult {
  image_size: [number, number]
  template: [number, number, number] | null
  candidates: { center: [number, number]; confidence: 'high' | 'review' }[]
}

interface Candidate {
  center: NormalizedPoint
  state: 'include' | 'review' | 'exclude'
}

export interface PlantPreview extends Candidate {
  points: NormalizedPoint[]
}

const defaults = () => ({ width: 100, height: 100, angle: 0 })
export type Adjustment = ReturnType<typeof defaults>

function offsets(result: ScanResult, adjustment: Adjustment): NormalizedPoint[] {
  if (!result.template) return []
  const [w, h, angle] = result.template
  const [imageWidth, imageHeight] = result.image_size
  const radians = (angle + adjustment.angle) * Math.PI / 180
  const cos = Math.cos(radians), sin = Math.sin(radians)
  const x = w * adjustment.width / 200, y = h * adjustment.height / 200
  return [[-x, -y], [x, -y], [x, y], [-x, y]].map(([dx, dy]) => ({
    x: (dx * cos - dy * sin) / imageWidth,
    y: (dx * sin + dy * cos) / imageHeight,
  }))
}

function rectangle(center: NormalizedPoint, corners: NormalizedPoint[]) {
  // Fit the whole rotated rectangle at image edges, preserving its aspect ratio.
  const extentX = Math.max(...corners.map(p => Math.abs(p.x)))
  const extentY = Math.max(...corners.map(p => Math.abs(p.y)))
  const scale = Math.min(1, .5 / extentX, .5 / extentY)
  const x = Math.max(extentX * scale, Math.min(1 - extentX * scale, center.x))
  const y = Math.max(extentY * scale, Math.min(1 - extentY * scale, center.y))
  return corners.map(p => ({ x: x + p.x * scale, y: y + p.y * scale }))
}

function contains(points: NormalizedPoint[], p: NormalizedPoint) {
  let inside = false
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const a = points[i], b = points[j]
    if ((a.y > p.y) !== (b.y > p.y) &&
      p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x) inside = !inside
  }
  return inside
}

async function requestScan(task: string, existing: NormalizedPoint[][], signal: AbortSignal): Promise<ScanResult> {
  const response = await fetch(`/api/task/detect-plots/${task}`, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ existing: existing.map(poly => poly.map(p => [p.x, p.y])) }),
  })
  const { data, result, message } = await response.json()
  if (!response.ok || !result || !Array.isArray(data?.candidates) || (data.candidates.length && !data.template)) {
    throw new Error(message || '無法取得辨識結果')
  }
  return data
}

export function usePlantDetection(plots: Ref<PlotItem[]>, append: (items: PlotItem[]) => number) {
  const phase = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const active = computed(() => phase.value !== 'idle')
  const error = ref('')
  const adjustment = ref(defaults())
  const result = ref<ScanResult | null>(null)
  const candidates = ref<Candidate[]>([])
  let request: AbortController | undefined
  const existing = computed(() => plots.value.map(p => parseCoords(p.coords)).filter(p => p.length >= 3))
  const corners = computed(() => result.value ? offsets(result.value, adjustment.value) : [])
  const previews = computed<PlantPreview[]>(() => candidates.value.map(c => ({
    ...c, points: rectangle(c.center, corners.value),
  })))
  const included = computed(() => previews.value.filter(p => p.state === 'include'))
  const pending = computed(() => candidates.value.filter(p => p.state === 'review').length)

  function cancel() {
    request?.abort()
    result.value = null
    candidates.value = []
    adjustment.value = defaults()
    phase.value = 'idle'
    error.value = ''
  }

  async function scan(task: string) {
    cancel()
    request = new AbortController()
    const { signal } = request
    phase.value = 'loading'
    try {
      const data = await requestScan(task, existing.value, signal)
      if (signal.aborted) return
      result.value = data
      candidates.value = data.candidates.map(({ center: [x, y], confidence }) => ({
        center: { x, y }, state: confidence === 'high' ? 'include' : 'review',
      }))
      phase.value = 'ready'
    } catch (e) {
      if (signal.aborted) return
      error.value = e instanceof Error ? e.message : '掃描失敗'
      phase.value = 'error'
    }
  }

  function toggle(index: number) {
    const candidate = candidates.value[index]
    candidate.state = candidate.state === 'include' ? 'exclude' : 'include'
  }

  function move(index: number, center: NormalizedPoint) {
    if (existing.value.some(poly => contains(poly, center))) return
    candidates.value[index].center = center
  }

  function confirm() {
    if (!included.value.length) return
    append(included.value.map(({ points }) => ({
      plot_number: 0, coords: serializePoints(points), treatment: '', dose: '', is_control: true,
    })))
    cancel()
  }

  return { active, phase, error, adjustment, previews, included, pending, scan, cancel, confirm, move, toggle }
}
