import type { OutlierAlert, PlotsStatisticsBatch } from './usePlotsStatistics'

export type ReviewState = 'pending' | 'viewed' | 'visit'
export interface PatrolItem {
  number: number
  group: string
  alerts: OutlierAlert[]
}

export interface Interpretation {
  observation: string
  hypothesis: string
  action: string
  limitation: string
}

export function collectPatrolItems(batch: PlotsStatisticsBatch, formulas: string[]): PatrolItem[] {
  const plots = new Map(batch.plots.map(p => [p.plot_number, p]))
  const items = new Map<number, PatrolItem>()
  for (const id of formulas) {
    for (const alert of batch.outliers?.[id] ?? []) {
      const n = alert.plot_number
      if (!plots.has(n) || alert.formula_id !== id) continue
      const item = items.get(n) ?? { number: n, group: alert.group_label, alerts: [] as OutlierAlert[] }
      if (item.alerts.some(a => a.formula_id === id)) continue
      item.alerts.push(alert)
      items.set(n, item)
    }
  }
  return [...items.values()].sort((a, b) => b.alerts.length - a.alerts.length || a.number - b.number)
}

export function patrolLimits(batch: PlotsStatisticsBatch, formulas: string[]) {
  const messages: string[] = []
  if (!batch.control_baseline) messages.push('未設定對照組，無法比較 CK。')
  const invalid = batch.plots.filter(p => !p.pixel_count || p.algorithms.some(
    a => formulas.includes(a.id) && !a.valid_pixel_count,
  ))
  if (invalid.length) messages.push(`${invalid.length} 區有指標缺少有效像素。`)
  const small = batch.treatment_groups.some(g => g.algorithms.some(
    a => formulas.includes(a.id) && (a.replicate_count ?? g.plot_count) < 3,
  ))
  if (small) messages.push('部分指標的組內有效重複不足 3 區，無法篩查離群。')
  return messages
}

export function visitList(project: string, items: PatrolItem[], results: Record<number, Interpretation>) {
  return items.map(item => {
    const labels = item.alerts.map(a => a.formula_id).join('、')
    const analysis = results[item.number]
    const action = analysis ? 'AI 建議（待查）' + analysis.action : '核對小區邊界與田間植被分布'
    return `${project} ｜ #${item.number} ${item.group} ｜ ${labels} ｜ ${action}`
  }).join('\n')
}

function sameEvidence(expected: OutlierAlert[], actual: OutlierAlert[]) {
  return expected.length === actual.length && expected.every((alert, index) => {
    const row = actual[index]
    return row && row.plot_number === alert.plot_number && row.formula_id === alert.formula_id &&
      row.group_key === alert.group_key && row.value === alert.value && row.group_mean === alert.group_mean &&
      row.group_median === alert.group_median && row.group_cv_pct === alert.group_cv_pct
  })
}

export async function requestReview(task: string, item: PatrolItem, revision: string, signal: AbortSignal) {
  const response = await fetch(`/api/task/patrol-review/${encodeURIComponent(task)}`, {
    method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      plot_number: item.number, patrol_revision: revision,
      formulas: item.alerts.map(a => a.formula_id),
    }),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.result) throw new Error(body?.message || '無法取得 AI 判讀，仍可人工複查。')
  const data = body.data
  if (data?.task_id !== task || data.plot_number !== item.number || data.patrol_revision !== revision ||
    !Array.isArray(data.evidence) || !sameEvidence(item.alerts, data.evidence) || !data.analysis) {
    throw new Error('複查證據與目前小區不符，請重新整理。')
  }
  return data.analysis as Interpretation
}
