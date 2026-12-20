import { describe, it, expect } from 'vitest'
import {
  CONTROL_COLOR,
  createManualDefaultScenario,
  deriveCategorySummary,
  hasConfiguredScenario,
  isUtf8ByteLengthWithin,
  normalizeScenario,
  type ScenarioData,
} from '@/lib/scenarioSchema'
import { usePlots } from '@/lib/usePlots'

describe('scenarioSchema', () => {
  it('detects whether a project has a configured scenario', () => {
    expect(hasConfiguredScenario(null)).toBe(false)
    expect(hasConfiguredScenario(undefined)).toBe(false)
    expect(hasConfiguredScenario({} as ScenarioData)).toBe(false)
    expect(hasConfiguredScenario(createManualDefaultScenario())).toBe(true)
  })

  it('normalizes legacy v1 pesticide scenario into v2 with locked CK at index 0', () => {
    const legacy = {
      type: 'pesticide',
      title: '舊版農藥試驗',
      target: '快得寧',
      categories: [
        { name: '快得寧 500x', treatment: '快得寧', dose: '500x', color: '#10b981', is_control: false },
        { name: '未施藥對照 (CK)', treatment: '', dose: '', color: '#ff0000', is_control: true },
      ],
    }

    const normalized = normalizeScenario(legacy)
    expect(normalized.version).toBe(2)
    expect(normalized.group_fields?.length).toBe(2)
    expect(normalized.categories[0].is_control).toBe(true)
    expect(normalized.categories[0].color).toBe(CONTROL_COLOR)
    expect(normalized.categories[1].is_control).toBe(false)
    expect(normalized.categories[1].treatment).toBe('快得寧')
    expect(normalized.categories[1].dose).toBe('500x')
    expect(normalized.categories[1].values).toEqual({ treatment: '快得寧', dose: '500x' })
  })

  it('derives summary without dose for non-pesticide multi-type scenarios', () => {
    const groupFields = [
      { key: 'variety', label: '品種名稱', type: 'text' as const, required: true },
      { key: 'method', label: '栽培方式', type: 'select' as const, options: ['慣行', '有機'] },
      { key: 'mulch', label: '覆膜', type: 'boolean' as const },
    ]

    const summary = deriveCategorySummary(
      {
        id: 'grp-1',
        name: '',
        color: '#10b981',
        is_control: false,
        values: { variety: '台農71號', method: '有機', mulch: true },
      },
      groupFields
    )

    expect(summary.label).toBe('台農71號')
    expect(summary.treatment).toBe('台農71號')
    expect(summary.dose).toBe('')
    expect(summary.details).toEqual([
      { key: 'variety', label: '品種名稱', value: '台農71號' },
      { key: 'method', label: '栽培方式', value: '有機' },
      { key: 'mulch', label: '覆膜', value: '是' },
    ])
  })

  it('integrates v2 dynamic scenario with usePlots existingTreatments and plot colors', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'pesticide',
      title: '殺菌劑試驗',
      group_fields: [
        { key: 'treatment', label: '藥劑名稱', type: 'text', required: true },
        { key: 'dose', label: '稀釋倍數', type: 'number', unit: '倍', required: true },
        { key: 'method', label: '噴施方式', type: 'select', options: ['葉面噴灑', '無人機'] },
      ],
      categories: [
        { id: 'ck', name: '未施藥對照 (CK)', color: CONTROL_COLOR, is_control: true, values: {} },
        {
          id: 'grp-1',
          name: '快得寧 500倍',
          color: '#8b5cf6',
          is_control: false,
          values: { treatment: '快得寧', dose: 500, method: '無人機' },
        },
      ],
    }

    const { setScenario, existingTreatments, getPlotColor } = usePlots()
    setScenario(scenario)

    expect(existingTreatments.value).toHaveLength(2)
    expect(existingTreatments.value[0].isControl).toBe(true)
    expect(existingTreatments.value[1].label).toBe('快得寧 500倍')
    expect(existingTreatments.value[1].treatment).toBe('快得寧')
    expect(existingTreatments.value[1].dose).toBe('500倍')
    expect(existingTreatments.value[1].details).toEqual([
      { key: 'treatment', label: '藥劑名稱', value: '快得寧' },
      { key: 'dose', label: '稀釋倍數', value: '500倍' },
      { key: 'method', label: '噴施方式', value: '無人機' },
    ])

    const color = getPlotColor({
      plot_number: 1,
      coords: '[[0,0],[1,0],[1,1]]',
      is_control: false,
      treatment: '快得寧',
      dose: '500倍',
    })
    expect(color).toBe('#8b5cf6')
  })

  it('does not append duplicate or extra options from plots when scenario categories are defined', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'variety',
      title: '水稻品種比較試驗',
      group_fields: [
        { key: 'variety', label: '品種名稱', type: 'text', required: true },
        { key: 'method', label: '栽培方式', type: 'select', options: ['慣行', '有機'] },
      ],
      categories: [
        { id: 'ck', name: '對照組 (CK)', color: CONTROL_COLOR, is_control: true, values: {} },
        {
          id: 'grp-1',
          name: '台農71號',
          color: '#10b981',
          is_control: false,
          values: { variety: '台農71號', method: '慣行' },
        },
        {
          id: 'grp-2',
          name: '高雄147號',
          color: '#f59e0b',
          is_control: false,
          values: { variety: '高雄147號', method: '慣行' },
        },
      ],
    }

    const { setScenario, plots, existingTreatments } = usePlots()
    setScenario(scenario)
    plots.value = [
      {
        plot_number: 1,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: '台農71號',
        dose: '',
      },
      {
        plot_number: 2,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: '高雄147號',
        dose: '',
      },
      {
        plot_number: 3,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: '舊資料處理組',
        dose: '500x',
      },
    ]

    expect(existingTreatments.value).toHaveLength(3)
    expect(existingTreatments.value.map((t) => t.label)).toEqual([
      '對照組 (CK)',
      '台農71號',
      '高雄147號',
    ])
  })

  it('distinguishes groups with same primary name and dose when another field differs (e.g. 施用方式)', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'custom',
      title: '生物刺激素施用方式比較',
      group_fields: [
        { key: 'item', label: '品項名稱', type: 'text', required: true },
        { key: 'method', label: '施用方式', type: 'select', options: ['葉面噴施', '土壤灌根'] },
        { key: 'dose', label: '稀釋倍數', type: 'number', unit: '倍' },
        { key: 'date', label: '處理日期', type: 'date' },
      ],
      categories: [
        { id: 'ck', name: '空白對照 (CK)', color: CONTROL_COLOR, is_control: true, values: {} },
        {
          id: 'grp-1',
          name: '生物刺激素(試) 800倍',
          color: '#10b981',
          is_control: false,
          values: { item: '生物刺激素(試)', method: '葉面噴施', dose: 800, date: '' },
        },
        {
          id: 'grp-2',
          name: '生物刺激素(試) 800倍',
          color: '#8b5cf6',
          is_control: false,
          values: { item: '生物刺激素(試)', method: '土壤灌根', dose: 800, date: '' },
        },
        {
          id: 'grp-3',
          name: '常規對照藥劑 1000倍',
          color: '#f59e0b',
          is_control: false,
          values: { item: '常規對照藥劑', method: '葉面噴施', dose: 1000, date: '' },
        },
      ],
    }

    const normalized = normalizeScenario(scenario)
    expect(normalized.categories).toHaveLength(4)
    expect(normalized.categories[1].treatment).toContain('葉面噴施')
    expect(normalized.categories[2].treatment).toContain('土壤灌根')
    expect(normalized.categories[1].treatment).not.toBe(normalized.categories[2].treatment)
    expect(normalized.categories[3].treatment).toBe('常規對照藥劑')

    // Normalization must be idempotent (never double-append suffixes)
    const normalizedTwice = normalizeScenario(normalized)
    expect(normalizedTwice.categories[1].treatment).toBe(normalized.categories[1].treatment)
    expect(normalizedTwice.categories[2].treatment).toBe(normalized.categories[2].treatment)

    const { setScenario, existingTreatments, getPlotColor } = usePlots()
    setScenario(scenario)

    expect(existingTreatments.value).toHaveLength(4)
    const foliar = existingTreatments.value[1]
    const drench = existingTreatments.value[2]
    const standard = existingTreatments.value[3]

    expect(foliar.label).toContain('葉面噴施')
    expect(drench.label).toContain('土壤灌根')
    expect(foliar.treatment).not.toBe(drench.treatment)
    expect(standard.treatment).toBe('常規對照藥劑')

    expect(
      getPlotColor({
        plot_number: 1,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: foliar.treatment,
        dose: foliar.dose,
      })
    ).toBe('#10b981')
    expect(
      getPlotColor({
        plot_number: 2,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: drench.treatment,
        dose: drench.dose,
      })
    ).toBe('#8b5cf6')
    expect(
      getPlotColor({
        plot_number: 3,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: standard.treatment,
        dose: standard.dose,
      })
    ).toBe('#f59e0b')
  })

  it('distinguishes 3-way collisions across multiple extra fields and identical blank rows', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'custom',
      title: '多欄位區分測試',
      group_fields: [
        { key: 'item', label: '品項名稱', type: 'text' },
        { key: 'method', label: '施用方式', type: 'select', options: ['葉面噴施', '土壤灌根'] },
        { key: 'dose', label: '稀釋倍數', type: 'number', unit: '倍' },
        { key: 'date', label: '處理日期', type: 'date' },
      ],
      categories: [
        { id: 'ck', name: 'CK', color: CONTROL_COLOR, is_control: true, values: {} },
        { id: 'g1', name: '', color: '#10b981', is_control: false, values: { item: 'A', method: '葉面噴施', dose: 800, date: '2026-12-01' } },
        { id: 'g2', name: '', color: '#8b5cf6', is_control: false, values: { item: 'A', method: '葉面噴施', dose: 800, date: '2026-12-08' } },
        { id: 'g3', name: '', color: '#f59e0b', is_control: false, values: { item: 'A', method: '土壤灌根', dose: 800, date: '2026-12-01' } },
        { id: 'g4', name: '', color: '#0ea5e9', is_control: false, values: { item: 'A', method: '土壤灌根', dose: 800, date: '2026-12-01' } },
      ],
    }

    const { setScenario, existingTreatments } = usePlots()
    setScenario(scenario)
    expect(existingTreatments.value).toHaveLength(5)
    const keys = existingTreatments.value.map((t) => `${t.isControl}|${t.treatment}|${t.dose}`)
    expect(new Set(keys).size).toBe(5)
  })

  it('resolves second-order collisions globally and stays idempotent', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'custom',
      title: '二階碰撞測試',
      group_fields: [
        { key: 'item', label: '品項名稱', type: 'text' },
        { key: 'method', label: '施用方式', type: 'select', options: ['葉面噴施', '土壤灌根', '滴灌'] },
        { key: 'dose', label: '稀釋倍數', type: 'number', unit: '倍' },
      ],
      categories: [
        { id: 'ck', name: 'CK', color: CONTROL_COLOR, is_control: true, values: {} },
        { id: 'g1', name: '', color: '#10b981', is_control: false, values: { item: 'A', method: '葉面噴施', dose: 800 } },
        { id: 'g2', name: '', color: '#8b5cf6', is_control: false, values: { item: 'A', method: '土壤灌根', dose: 800 } },
        { id: 'g3', name: '', color: '#f59e0b', is_control: false, values: { item: 'A · 葉面噴施', method: '滴灌', dose: 800 } },
      ],
    }

    const normalized = normalizeScenario(scenario)
    expect(normalized.categories).toHaveLength(4)
    const keys = normalized.categories.slice(1).map((c) => `${c.treatment}::${c.dose}`)
    expect(new Set(keys).size).toBe(3)
    expect(normalized.categories[3].treatment).toContain('滴灌')

    // Idempotent
    const normalizedTwice = normalizeScenario(normalized)
    expect(normalizedTwice.categories.map((c) => `${c.treatment}::${c.dose}`)).toEqual(
      normalized.categories.map((c) => `${c.treatment}::${c.dose}`)
    )

    // Colors stay distinct
    const { setScenario, existingTreatments, getPlotColor } = usePlots()
    setScenario(normalized)
    expect(existingTreatments.value).toHaveLength(4)
    const colors = existingTreatments.value.slice(1).map((t) =>
      getPlotColor({
        plot_number: 1,
        coords: '[[0,0],[1,0],[1,1]]',
        is_control: false,
        treatment: t.treatment,
        dose: t.dose,
      })
    )
    expect(colors).toEqual(['#10b981', '#8b5cf6', '#f59e0b'])
  })

  it('keeps id-less identical rows, delimiter-containing values, and unlisted extra keys distinct', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'custom',
      title: '邊界去重測試',
      group_fields: [
        { key: 'a', label: 'A', type: 'text' },
        { key: 'b', label: 'B', type: 'text' },
      ],
      categories: [
        { id: 'ck', name: 'CK', color: CONTROL_COLOR, is_control: true, values: {} },
        { name: '', color: '#10b981', is_control: false, values: { a: '', b: '' } },
        { name: '', color: '#10b981', is_control: false, values: { a: '', b: '' } },
        { name: '', color: '#8b5cf6', is_control: false, values: { a: '1|b=2', b: '' } },
        { name: '', color: '#f59e0b', is_control: false, values: { a: '1', b: '2|b=' } },
        { id: 'extra-1', name: '', color: '#0ea5e9', is_control: false, values: { a: 'X', b: 'Y', extra: 'M1' } },
        { id: 'extra-2', name: '', color: '#ec4899', is_control: false, values: { a: 'X', b: 'Y', extra: 'M2' } },
      ],
    }

    const { setScenario, existingTreatments } = usePlots()
    setScenario(scenario)
    expect(existingTreatments.value).toHaveLength(7)
    const keys = existingTreatments.value.map((t) => `${t.isControl}|${t.treatment}|${t.dose}`)
    expect(new Set(keys).size).toBe(7)
  })

  it('does not reuse stale treatment when primary field is empty and method changes', () => {
    const scenario: ScenarioData = {
      version: 2,
      type: 'custom',
      title: '空品項名稱測試',
      group_fields: [
        { key: 'item', label: '品項名稱', type: 'text' },
        { key: 'method', label: '施用方式', type: 'text' },
        { key: 'dose', label: '稀釋倍數', type: 'number', unit: '倍' },
      ],
      categories: [
        { id: 'ck', name: 'CK', color: CONTROL_COLOR, is_control: true, values: {} },
        {
          id: 'g1',
          name: '800倍 · 葉面噴施 800倍',
          treatment: '800倍 · 葉面噴施',
          dose: '800倍',
          color: '#10b981',
          is_control: false,
          values: { item: '', method: '滴灌', dose: 800 },
        },
        {
          id: 'g2',
          name: '800倍 · 土壤灌根 800倍',
          treatment: '800倍 · 土壤灌根',
          dose: '800倍',
          color: '#8b5cf6',
          is_control: false,
          values: { item: '', method: '土壤灌根', dose: 800 },
        },
      ],
    }

    const normalized = normalizeScenario(scenario)
    expect(normalized.categories[1].treatment).toContain('滴灌')
    expect(normalized.categories[1].treatment).not.toContain('葉面噴施')
    expect(normalized.categories[2].treatment).toContain('土壤灌根')
  })

  it('checks UTF-8 byte length for CJK payloads before enabling keepalive', () => {
    const cjk = '生'.repeat(25_000) // 25,000 UTF-16 code units, 75,000 UTF-8 bytes
    expect(cjk.length).toBeLessThan(60_000)
    expect(isUtf8ByteLengthWithin(cjk, 60_000)).toBe(false)
    expect(isUtf8ByteLengthWithin('abc'.repeat(100), 60_000)).toBe(true)
  })
})
