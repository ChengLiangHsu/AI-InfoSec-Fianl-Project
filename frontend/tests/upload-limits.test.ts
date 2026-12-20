import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DroneHomeUpload from '@/components/DroneHomeUpload.vue'
import { getUploadError, splitUploadBatches, uploadLimits } from '@/lib/visitorSession'

vi.mock('exifr', () => ({
  default: {
    gps: vi.fn().mockResolvedValue(null),
  },
}))

function makeFile(name: string, size: number): File {
  const file = new File(['x'], name, { type: 'image/jpeg' })
  Object.defineProperty(file, 'size', { value: size, configurable: true })
  return file
}

describe('upload limits and batched upload', () => {
  beforeEach(() => {
    uploadLimits.images = 700
    uploadLimits.image_bytes = 25 * 1024 * 1024
    uploadLimits.upload_bytes = 9 * 1024 * 1024 * 1024
    vi.stubGlobal('alert', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('defaults to 700 images and 9 GiB total upload size', () => {
    expect(uploadLimits.images).toBe(700)
    expect(uploadLimits.upload_bytes).toBe(9 * 1024 * 1024 * 1024)
  })

  it('accepts 700 valid files and rejects 701 files', () => {
    const files700 = Array.from({ length: 700 }, (_, i) => makeFile(`f_${i}.jpg`, 1024))
    expect(getUploadError(files700)).toBeNull()

    const files701 = Array.from({ length: 701 }, (_, i) => makeFile(`f_${i}.jpg`, 1024))
    expect(getUploadError(files701)).toBe('每個任務最多 700 張照片')
  })

  it('splits 700 small files into 35 batches of 20 and respects 100 MiB cap', () => {
    const files700 = Array.from({ length: 700 }, (_, i) => makeFile(`f_${i}.jpg`, 1024))
    const batches = splitUploadBatches(files700)
    expect(batches).toHaveLength(35)
    expect(batches.every((b) => b.length === 20)).toBe(true)

    const largeFiles = Array.from({ length: 6 }, (_, i) =>
      makeFile(`big_${i}.jpg`, 25 * 1024 * 1024),
    )
    const largeBatches = splitUploadBatches(largeFiles)
    expect(largeBatches.map((b) => b.length)).toEqual([4, 2])
  })

  it('uploads 45 files via init -> 3 batches (20, 20, 5) -> commit and emits projectCreated', async () => {
    const calls: Array<{ url: string; method: string; fileCount?: number }> = []
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method || 'GET'
      if (url === '/api/task/odm-task/init') {
        calls.push({ url, method })
        return new Response(
          JSON.stringify({ result: true, data: { upload_id: 'up-123', name: 'Test' } }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url === '/api/task/odm-task/upload/up-123') {
        const form = init?.body as FormData
        const fileCount = form.getAll('files').length
        calls.push({ url, method, fileCount })
        return new Response(
          JSON.stringify({ result: true, data: { uploaded_images: fileCount, uploaded_bytes: fileCount } }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url === '/api/task/odm-task/commit/up-123') {
        calls.push({ url, method })
        return new Response(
          JSON.stringify({ result: true, data: { id: 'up-123', name: 'Test', images: 45 } }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      throw new Error(`Unexpected fetch: ${method} ${url}`)
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(DroneHomeUpload)
    const files = Array.from({ length: 45 }, (_, i) => makeFile(`DJI_${i}.jpg`, 1024))
    const input = wrapper.find('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: files, configurable: true })
    await input.trigger('change')
    await flushPromises()

    await wrapper.find('#btn-start-odm-task').trigger('click')
    await flushPromises()

    expect(calls).toEqual([
      { url: '/api/task/odm-task/init', method: 'POST' },
      { url: '/api/task/odm-task/upload/up-123', method: 'POST', fileCount: 20 },
      { url: '/api/task/odm-task/upload/up-123', method: 'POST', fileCount: 20 },
      { url: '/api/task/odm-task/upload/up-123', method: 'POST', fileCount: 5 },
      { url: '/api/task/odm-task/commit/up-123', method: 'POST' },
    ])

    const emitted = wrapper.emitted('projectCreated')
    expect(emitted).toHaveLength(1)
    expect(emitted![0][0]).toMatchObject({ id: 'up-123', images: 45, progress: 0 })
  })
})
