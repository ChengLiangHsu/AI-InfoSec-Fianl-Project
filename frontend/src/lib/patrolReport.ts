import type { Interpretation, PatrolItem, ReviewState } from './patrol'
import { parseCoords, type NormalizedPoint, type PlotItem } from './usePlots'

export type ReportScope = 'all' | 'visit'

export interface PatrolReportEntry {
  item: PatrolItem
  state: ReviewState
  analysis?: Interpretation
  coords?: string
}

export interface PatrolReportModel {
  projectTitle: string
  taskId: string
  generatedAt: string
  revisionShort: string
  formulas: string[]
  scope: ReportScope
  limits: string[]
  totalPlots: number
  alertPlotCount: number
  totalAlerts: number
  reviewedCount: number
  visitCount: number
  entries: PatrolReportEntry[]
}

export interface BuildReportParams {
  taskId: string
  projectTitle: string
  revision?: string
  formulas: string[]
  scope: ReportScope
  limits: string[]
  totalPlots: number
  items: PatrolItem[]
  states: Record<number, ReviewState>
  results: Record<number, Interpretation>
  plots?: PlotItem[]
}

export function formatReportTimestamp(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function buildPatrolReport(params: BuildReportParams): PatrolReportModel {
  const coordsByPlot = new Map((params.plots ?? []).map(p => [p.plot_number, p.coords]))
  const stateOf = (n: number): ReviewState => params.states[n] ?? 'pending'
  const filtered = params.scope === 'visit'
    ? params.items.filter(item => stateOf(item.number) === 'visit')
    : params.items
  const reviewedCount = params.items.filter(item => stateOf(item.number) !== 'pending').length
  const visitCount = params.items.filter(item => stateOf(item.number) === 'visit').length
  const totalAlerts = params.items.reduce((sum, item) => sum + item.alerts.length, 0)

  return {
    projectTitle: params.projectTitle,
    taskId: params.taskId,
    generatedAt: formatReportTimestamp(),
    revisionShort: params.revision ? params.revision.slice(0, 8) : '未提供',
    formulas: [...params.formulas],
    scope: params.scope,
    limits: [...params.limits],
    totalPlots: params.totalPlots,
    alertPlotCount: params.items.length,
    totalAlerts,
    reviewedCount,
    visitCount,
    entries: filtered.map(item => ({
      item,
      state: stateOf(item.number),
      analysis: params.results[item.number],
      coords: coordsByPlot.get(item.number),
    })),
  }
}

export function loadOrthophotoImage(url: string): Promise<HTMLImageElement | null> {
  return new Promise((resolve) => {
    const img = new Image()
    img.crossOrigin = 'anonymous'
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = url
  })
}

function drawPolygonPath(
  ctx: CanvasRenderingContext2D,
  points: NormalizedPoint[],
  srcW: number,
  srcH: number,
  sx: number,
  sy: number,
  scale: number,
) {
  if (points.length < 3) return
  ctx.beginPath()
  ctx.moveTo((points[0].x * srcW - sx) * scale, (points[0].y * srcH - sy) * scale)
  for (let i = 1; i < points.length; i++) {
    ctx.lineTo((points[i].x * srcW - sx) * scale, (points[i].y * srcH - sy) * scale)
  }
  ctx.closePath()
}

function polygonCenter(points: NormalizedPoint[]) {
  const sum = points.reduce((acc, p) => ({ x: acc.x + p.x, y: acc.y + p.y }), { x: 0, y: 0 })
  return { x: sum.x / points.length, y: sum.y / points.length }
}

interface LabelRect {
  x: number
  y: number
  w: number
  h: number
}

function rectsOverlap(a: LabelRect, b: LabelRect, gap = 3): boolean {
  return !(
    a.x + a.w + gap <= b.x
    || b.x + b.w + gap <= a.x
    || a.y + a.h + gap <= b.y
    || b.y + b.h + gap <= a.y
  )
}

function findNonOverlappingRect(
  cx: number,
  cy: number,
  w: number,
  h: number,
  canvasW: number,
  canvasH: number,
  placed: LabelRect[],
): LabelRect {
  const pad = 4
  const clamp = (x: number, y: number): LabelRect => ({
    x: Math.min(Math.max(pad, x), Math.max(pad, canvasW - w - pad)),
    y: Math.min(Math.max(pad, y), Math.max(pad, canvasH - h - pad)),
    w,
    h,
  })

  const base = clamp(cx - w / 2, cy - h / 2)
  if (!placed.some(r => rectsOverlap(base, r))) return base

  const maxRings = 10
  const stepX = w * 0.72
  const stepY = h * 1.15
  for (let ring = 1; ring <= maxRings; ring++) {
    const candidates: Array<[number, number]> = []
    for (let dx = -ring; dx <= ring; dx++) {
      candidates.push([dx, -ring], [dx, ring])
    }
    for (let dy = -ring + 1; dy <= ring - 1; dy++) {
      candidates.push([-ring, dy], [ring, dy])
    }
    for (const [dx, dy] of candidates) {
      const candidate = clamp(cx + dx * stepX - w / 2, cy + dy * stepY - h / 2)
      if (!placed.some(r => rectsOverlap(candidate, r))) return candidate
    }
  }
  return base
}

export function renderFieldMapDataUrl(
  img: HTMLImageElement,
  plots: PlotItem[],
  entries: PatrolReportEntry[],
  maxWidth = 1400,
): string | null {
  try {
    const srcW = img.naturalWidth || img.width
    const srcH = img.naturalHeight || img.height
    if (!srcW || !srcH) return null

    const parsed = plots
      .map(plot => ({ plot, points: parseCoords(plot.coords) }))
      .filter(p => p.points.length >= 3)
    if (!parsed.length) return null

    // Crop viewport around all plots to avoid huge empty/black borders.
    let minX = srcW
    let maxX = 0
    let minY = srcH
    let maxY = 0
    for (const { points } of parsed) {
      for (const pt of points) {
        const px = pt.x * srcW
        const py = pt.y * srcH
        if (px < minX) minX = px
        if (px > maxX) maxX = px
        if (py < minY) minY = py
        if (py > maxY) maxY = py
      }
    }
    const spanW = Math.max(1, maxX - minX)
    const spanH = Math.max(1, maxY - minY)
    const padX = Math.max(spanW * 0.18, Math.min(srcW, srcH) * 0.05)
    const padY = Math.max(spanH * 0.18, Math.min(srcW, srcH) * 0.05)
    const sx = Math.max(0, Math.floor(minX - padX))
    const sy = Math.max(0, Math.floor(minY - padY))
    const ex = Math.min(srcW, Math.ceil(maxX + padX))
    const ey = Math.min(srcH, Math.ceil(maxY + padY))
    const sw = Math.max(1, ex - sx)
    const sh = Math.max(1, ey - sy)

    const scale = Math.min(1, maxWidth / sw)
    const width = Math.max(1, Math.round(sw * scale))
    const height = Math.max(1, Math.round(sh * scale))
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const ctx = canvas.getContext('2d')
    if (!ctx) return null

    ctx.drawImage(img, sx, sy, sw, sh, 0, 0, width, height)

    const entryMap = new Map(entries.map(e => [e.item.number, e]))
    const normalPlots = parsed.filter(p => !entryMap.has(p.plot.plot_number))
    const alertPlots = parsed.filter(p => {
      const e = entryMap.get(p.plot.plot_number)
      return e && e.state !== 'visit'
    })
    const visitPlots = parsed.filter(p => entryMap.get(p.plot.plot_number)?.state === 'visit')

    for (const { points } of normalPlots) {
      drawPolygonPath(ctx, points, srcW, srcH, sx, sy, scale)
      ctx.fillStyle = 'rgba(15, 23, 42, 0.08)'
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.55)'
      ctx.lineWidth = Math.max(1, width * 0.0012)
      ctx.fill()
      ctx.stroke()
    }

    for (const { points } of alertPlots) {
      drawPolygonPath(ctx, points, srcW, srcH, sx, sy, scale)
      ctx.fillStyle = 'rgba(217, 119, 6, 0.28)'
      ctx.strokeStyle = '#d97706'
      ctx.lineWidth = Math.max(2, width * 0.0026)
      ctx.fill()
      ctx.stroke()
    }

    for (const { points } of visitPlots) {
      drawPolygonPath(ctx, points, srcW, srcH, sx, sy, scale)
      ctx.fillStyle = 'rgba(15, 118, 110, 0.34)'
      ctx.strokeStyle = '#0f766e'
      ctx.lineWidth = Math.max(2.5, width * 0.0032)
      ctx.fill()
      ctx.stroke()
    }

    // Label only report entries (visit first so they keep prime positions) with collision avoidance.
    const fontSize = Math.min(16, Math.max(11, Math.round(Math.min(width, height) * 0.02)))
    ctx.font = `700 ${fontSize}px system-ui, -apple-system, sans-serif`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'

    const placed: LabelRect[] = []
    const labelTargets = [...visitPlots, ...alertPlots]
    const placements: Array<{
      label: string
      cx: number
      cy: number
      rect: LabelRect
      rx: number
      ry: number
      dist: number
      color: string
    }> = []

    for (const { plot, points } of labelTargets) {
      const entry = entryMap.get(plot.plot_number)!
      const center = polygonCenter(points)
      const cx = (center.x * srcW - sx) * scale
      const cy = (center.y * srcH - sy) * scale
      const label = `#${plot.plot_number}`
      const padLabelX = fontSize * 0.42
      const pillW = ctx.measureText(label).width + padLabelX * 2
      const pillH = fontSize * 1.38
      const rect = findNonOverlappingRect(cx, cy, pillW, pillH, width, height, placed)
      placed.push(rect)

      const rx = rect.x + rect.w / 2
      const ry = rect.y + rect.h / 2
      const dist = Math.hypot(rx - cx, ry - cy)
      const color = entry.state === 'visit' ? '#0f766e' : '#b45309'
      placements.push({ label, cx, cy, rect, rx, ry, dist, color })
    }

    // Draw leader lines and anchor dots beneath all pills so lines never cut across label text.
    const pillH = fontSize * 1.38
    for (const p of placements) {
      if (p.dist > pillH * 0.75) {
        ctx.strokeStyle = p.color
        ctx.lineWidth = Math.max(1.2, fontSize * 0.1)
        ctx.beginPath()
        ctx.moveTo(p.cx, p.cy)
        ctx.lineTo(p.rx, p.ry)
        ctx.stroke()

        ctx.fillStyle = p.color
        ctx.beginPath()
        ctx.arc(p.cx, p.cy, Math.max(2, fontSize * 0.16), 0, Math.PI * 2)
        ctx.fill()
      }
    }

    for (const p of placements) {
      ctx.fillStyle = p.color
      ctx.beginPath()
      ctx.roundRect(p.rect.x, p.rect.y, p.rect.w, p.rect.h, p.rect.h * 0.3)
      ctx.fill()

      ctx.strokeStyle = 'rgba(255, 255, 255, 0.9)'
      ctx.lineWidth = 1
      ctx.stroke()

      ctx.fillStyle = '#ffffff'
      ctx.fillText(p.label, p.rx, p.ry + 0.5)
    }

    return canvas.toDataURL('image/jpeg', 0.86)
  } catch {
    return null
  }
}

export function renderPlotCropDataUrl(
  img: HTMLImageElement,
  coords: string | undefined,
  state: ReviewState,
  paddingRatio = 0.28,
  maxSize = 480,
): string | null {
  if (!coords) return null
  try {
    const points = parseCoords(coords)
    if (points.length < 3) return null

    const srcW = img.naturalWidth || img.width
    const srcH = img.naturalHeight || img.height
    if (!srcW || !srcH) return null

    const xs = points.map(p => p.x * srcW)
    const ys = points.map(p => p.y * srcH)
    const minX = Math.min(...xs)
    const maxX = Math.max(...xs)
    const minY = Math.min(...ys)
    const maxY = Math.max(...ys)
    const boxW = Math.max(1, maxX - minX)
    const boxH = Math.max(1, maxY - minY)
    const padX = boxW * paddingRatio
    const padY = boxH * paddingRatio

    const sx = Math.max(0, Math.floor(minX - padX))
    const sy = Math.max(0, Math.floor(minY - padY))
    const ex = Math.min(srcW, Math.ceil(maxX + padX))
    const ey = Math.min(srcH, Math.ceil(maxY + padY))
    const sw = Math.max(1, ex - sx)
    const sh = Math.max(1, ey - sy)

    const scale = Math.min(1, maxSize / Math.max(sw, sh))
    const dw = Math.max(1, Math.round(sw * scale))
    const dh = Math.max(1, Math.round(sh * scale))

    const canvas = document.createElement('canvas')
    canvas.width = dw
    canvas.height = dh
    const ctx = canvas.getContext('2d')
    if (!ctx) return null

    ctx.drawImage(img, sx, sy, sw, sh, 0, 0, dw, dh)

    ctx.beginPath()
    ctx.moveTo((points[0].x * srcW - sx) * scale, (points[0].y * srcH - sy) * scale)
    for (let i = 1; i < points.length; i++) {
      ctx.lineTo((points[i].x * srcW - sx) * scale, (points[i].y * srcH - sy) * scale)
    }
    ctx.closePath()
    ctx.strokeStyle = state === 'visit' ? '#14b8a6' : '#f59e0b'
    ctx.lineWidth = 3
    ctx.stroke()

    return canvas.toDataURL('image/jpeg', 0.85)
  } catch {
    return null
  }
}
