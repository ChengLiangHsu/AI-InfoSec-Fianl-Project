import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import App from '@/App.vue'
import AppSidebar from '@/components/AppSidebar.vue'
import StepNavigationHUD from '@/components/StepNavigationHUD.vue'
import PlantDetectionPanel from '@/components/PlantDetectionPanel.vue'
import PlantPreviewLayer from '@/components/PlantPreviewLayer.vue'
import { usePlots } from '@/lib/usePlots'
import { useCanvasViewport } from '@/lib/useCanvasViewport'
import { createManualDefaultScenario } from '@/lib/scenarioSchema'
import { usePlantDetection } from '@/lib/usePlantDetection'

const previous = {
  plot_number: 7, is_control: false, treatment: 'A', dose: '10',
  coords: '[[0,0],[0.2,0],[0.2,0.2],[0,0.2]]',
}
const demo = {
  image_size: [1000, 500], template: [100, 50, 0],
  candidates: [
    { center: [.4, .4], confidence: 'high' },
    { center: [.7, .4], confidence: 'review' },
  ],
}
const response = (data: unknown) => new Response(JSON.stringify({ result: true, data }))

function setup() {
  const store = usePlots()
  store.plots.value = [{ ...previous }]
  const detection = usePlantDetection(store.plots, store.importPlotsFromExternal)
  return { store, detection }
}

it('keeps drafts separate, ignores occupied locations and appends only the chosen polygons as CK', async () => {
  const { store, detection } = setup()
  const fetcher = vi.fn().mockResolvedValue(response(demo))
  vi.stubGlobal('fetch', fetcher)
  await detection.scan('field')
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({ existing: [JSON.parse(previous.coords)] })
  expect(detection.included.value).toHaveLength(1)
  expect(detection.pending.value).toBe(1)
  expect(detection.previews.value[0].points[0].x).toBeCloseTo(.35)
  detection.toggle(0)
  detection.toggle(1)
  detection.move(1, { x: .1, y: .1 })
  expect(detection.previews.value[1].center).toEqual({ x: .7, y: .4 })
  detection.move(1, { x: .99, y: .99 })
  detection.adjustment.value = { width: 150, height: 100, angle: 90 }
  const points = detection.previews.value[1].points
  expect(points[0].y).toBeCloseTo(.7)
  expect(points[1].x).toBeCloseTo(1)
  expect(store.isDirty.value).toBe(false)
  detection.confirm()
  detection.confirm()
  expect(store.plots.value).toHaveLength(2)
  expect(store.plots.value[0]).toEqual(previous)
  expect(store.plots.value[1]).toMatchObject({ plot_number: 8, is_control: true, dose: '', treatment: '' })
  expect(store.isDirty.value).toBe(true)
  expect(detection.active.value).toBe(false)
})

it('drops late responses after cancellation and handles errors and empty results', async () => {
  const { store, detection } = setup()
  let resolve!: (res: Response) => void
  vi.stubGlobal('fetch', vi.fn()
    .mockImplementationOnce(() => new Promise<Response>(done => { resolve = done }))
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce(response({ ...demo, candidates: [], template: null })))
  const late = detection.scan('old')
  detection.cancel()
  await detection.scan('new')
  expect(detection.error.value).toBe('offline')
  await detection.scan('new')
  resolve(response(demo))
  await late
  expect(detection.phase.value).toBe('ready')
  expect(detection.previews.value).toEqual([])
  expect(detection.error.value).toBe('')
  detection.confirm()
  expect(store.plots.value).toEqual([previous])
  expect(store.isDirty.value).toBe(false)
})

it('distinguishes click from a drag after zoom and rotation', async () => {
  const viewport = useCanvasViewport()
  viewport.setBaseDimensions(1000, 500)
  viewport.rotation.value = 90
  viewport.scale.value = 2
  viewport.panX.value = 800
  const wrapper = mount(PlantPreviewLayer, { props: {
    viewport, previews: [{ center: { x: .4, y: .4 }, state: 'review', points: [{ x: .35, y: .35 }] }],
  } })
  const box = wrapper.get('polygon')
  Object.assign(box.element, { setPointerCapture: vi.fn() })
  const event = { button: 0, clientX: 400, clientY: 800, pointerId: 1 }
  const pointer = (name: string, clientX = 400) =>
    box.element.dispatchEvent(new PointerEvent(name, { ...event, clientX }))
  pointer('pointerdown')
  pointer('pointerup')
  expect(wrapper.emitted('toggle')).toEqual([[0]])
  pointer('pointerdown')
  pointer('pointermove', 300)
  pointer('pointerup', 300)
  const [idx, center] = wrapper.emitted('move')![0] as [number, { x: number; y: number }]
  expect(idx).toBe(0)
  expect(center.y).toBeCloseTo(.5)
  expect(center.x).toBeCloseTo(.4)
  expect(wrapper.emitted('toggle')).toHaveLength(1)
})

it('launches from step 3, cancels without a write, then saves the confirmed batch once before analysis', async () => {
  const project = { id: 'field', name: 'Field', images: 10, progress: 100, scenario: createManualDefaultScenario() }
  const writes: any[] = []
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/task/detect-plots/field') return response(demo)
    if (url === '/api/task/plots/field' && init?.method === 'PUT') {
      writes.push(JSON.parse(String(init.body)).plots)
      return response(writes[0])
    }
    if (url.endsWith('odm-task-list')) return response([project])
    if (url.endsWith('odm-task-formulas')) return response([{ id: 'VARI' }])
    return response(url.includes('/plots/') ? [previous] : {})
  }))
  const app = mount(App, { attachTo: document.body, global: { stubs: {
    AppSidebar: true, DroneHomeUpload: true, SpectralWorkspace: true,
    PlotTreatmentDialog: true, CopyPlotsDialog: true,
  } } })
  await flushPromises()
  app.getComponent(AppSidebar).vm.$emit('update:selectedProject', project)
  await flushPromises()
  const nav = app.getComponent(StepNavigationHUD)
  const button = 'button[aria-label="自動框選小區"]'
  expect(app.find(button).exists()).toBe(false)
  nav.vm.$emit('changeStep', 3)
  await flushPromises()
  await app.get(button).trigger('click')
  await flushPromises()
  expect(app.findAll('polygon[data-state]')).toHaveLength(2)
  expect(app.getComponent(PlantDetectionPanel).text()).toContain('待確認 1')
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
  expect(app.findComponent(PlantDetectionPanel).exists()).toBe(false)
  expect(writes).toHaveLength(0)
  await app.get(button).trigger('click')
  await flushPromises()
  await app.get('input[aria-label="框寬"]').setValue('150')
  const confirm = app.getComponent(PlantDetectionPanel).findAll('button').find(b => b.text().includes('確認新增'))!
  await confirm.trigger('click')
  nav.vm.$emit('changeStep', 4)
  await flushPromises()
  expect(writes).toHaveLength(1)
  expect(writes[0]).toHaveLength(2)
  expect(writes[0][0]).toMatchObject(previous)
  expect(JSON.parse(writes[0][1].coords)[0][0]).toBeCloseTo(.325)
  expect(nav.props('currentStep')).toBe(4)
})
