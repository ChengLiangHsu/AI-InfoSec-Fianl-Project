import { computed, onScopeDispose, ref, watch } from 'vue'
import { collectPatrolItems, patrolLimits, requestReview, visitList } from './patrol'
import type { Interpretation, PatrolItem, ReviewState } from './patrol'
import type { PlotsStatisticsBatch } from './usePlotsStatistics'

interface PatrolScope {
  task: string
  title: string
  batch: PlotsStatisticsBatch
  formulas: string[]
}

export function usePatrolReview(scope: PatrolScope) {
  const items = computed(() => collectPatrolItems(scope.batch, scope.formulas))
  const limits = computed(() => patrolLimits(scope.batch, scope.formulas))
  const states = ref<Record<number, ReviewState>>({})
  const results = ref<Record<number, Interpretation>>({})
  const errors = ref<Record<number, string>>({})
  const active = ref<number>()
  const busy = ref<number>()
  const copied = ref('')
  const manualCopy = ref(false)
  let controller: AbortController | undefined

  const pending = computed(() => items.value.filter(i => stateOf(i.number) === 'pending'))
  const visits = computed(() => items.value.filter(i => stateOf(i.number) === 'visit'))
  const text = computed(() => visitList(scope.title, visits.value, results.value))
  const unsaved = computed(() => Boolean(text.value && text.value !== copied.value))

  function stateOf(number: number): ReviewState {
    return states.value[number] ?? 'pending'
  }

  function mark(number: number, state: ReviewState) {
    states.value[number] = state
    if (state === 'pending') return
    const start = items.value.findIndex(i => i.number === number)
    const next = items.value.slice(start + 1).find(i => stateOf(i.number) === 'pending') ?? pending.value[0]
    active.value = next?.number
    return next?.number
  }

  async function copyVisits() {
    const snapshot = text.value
    try {
      await navigator.clipboard.writeText(snapshot)
      copied.value = snapshot
      manualCopy.value = false
    } catch {
      manualCopy.value = true
    }
  }

  async function review(item: PatrolItem) {
    if (busy.value != null) return
    const n = item.number
    const revision = scope.batch.patrol_revision
    if (!revision) {
      errors.value[n] = '統計版本尚未載入，請更新統計。'
      return
    }
    const request = new AbortController()
    controller = request
    busy.value = n
    delete errors.value[n]
    try {
      const result = await requestReview(scope.task, item, revision, request.signal)
      if (!request.signal.aborted) results.value[n] = result
    } catch (error) {
      if (!request.signal.aborted) errors.value[n] = error instanceof Error ? error.message : '請稍後重試。'
    } finally {
      if (controller === request) busy.value = undefined
    }
  }

  function reset() {
    controller?.abort()
    busy.value = active.value = undefined
    states.value = {}
    errors.value = {}
    results.value = {}
    copied.value = ''
    manualCopy.value = false
  }

  watch([() => scope.task, () => scope.batch.patrol_revision, () => scope.formulas.join(',')], reset)
  onScopeDispose(() => controller?.abort())
  return {
    items, limits, active, states, results, errors, pending, visits, busy, text, manualCopy, unsaved,
    stateOf, mark, review, copyVisits,
  }
}
