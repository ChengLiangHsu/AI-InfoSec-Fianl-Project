<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  UploadCloud,
  Sparkles,
  Bot,
  ImageIcon,
  CheckCircle2,
  AlertTriangle,
  X,
  XCircle,
  Trash2,
  Camera,
  Layers,
  MapPin,
  Compass,
} from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import exifr from 'exifr'
import { getUploadError, splitUploadBatches, uploadLimits } from '@/lib/visitorSession'

interface Project {
  id: string
  name: string
  images?: number
  progress?: number
  fileNames?: string[]
}

interface UploadFileItem {
  file: File
  name: string
  sizeStr: string
  latitude?: number
  longitude?: number
  hasGps: boolean
}

const emit = defineEmits<{
  (e: 'projectCreated', project: Project): void
}>()

const isDragging = ref(false)
const isParsingExif = ref(false)
const isUploading = ref(false)
const uploadStage = ref<'idle' | 'init' | 'uploading' | 'committing'>('idle')
const uploadedCount = ref(0)
const uploadTotal = ref(0)
const abortController = ref<AbortController | null>(null)
const selectedFiles = ref<UploadFileItem[]>([])
const projectName = ref('')
const fileInputRef = ref<HTMLInputElement | null>(null)

const totalFileSizeStr = computed(() => {
  const bytes = selectedFiles.value.reduce((acc, f) => acc + f.file.size, 0)
  const mb = bytes / 1024 / 1024
  if (mb >= 1024) {
    return (mb / 1024).toFixed(2) + ' GB'
  }
  return mb.toFixed(2) + ' MB'
})

const uploadProgressPct = computed(() => {
  if (uploadTotal.value <= 0) return 0
  return Math.min(100, Math.round((uploadedCount.value / uploadTotal.value) * 100))
})

const uploadStatusText = computed(() => {
  if (uploadStage.value === 'init') return '正在建立上傳工作階段...'
  if (uploadStage.value === 'committing') return '正在啟動拼接任務...'
  if (uploadStage.value === 'uploading') {
    return `正在上傳照片 (${uploadedCount.value} / ${uploadTotal.value} 張，${uploadProgressPct.value}%)...`
  }
  return '開始航拍正射拼接'
})

const gpsValidCount = computed(() => {
  return selectedFiles.value.filter((f) => f.hasGps).length
})

const allHaveGps = computed(() => {
  return (
    selectedFiles.value.length > 0 &&
    gpsValidCount.value === selectedFiles.value.length
  )
})

function triggerFileInput() {
  fileInputRef.value?.click()
}

function generateDefaultProjectName(): string {
  const now = new Date()
  const mm = String(now.getMonth() + 1).padStart(2, '0')
  const dd = String(now.getDate()).padStart(2, '0')
  const hh = String(now.getHours()).padStart(2, '0')
  const min = String(now.getMinutes()).padStart(2, '0')
  return `田間航拍_${mm}${dd}_${hh}${min}`
}

async function processIncomingFiles(files: File[]) {
  if (files.length === 0) return

  isParsingExif.value = true
  try {
    const parsedItems: UploadFileItem[] = []
    const chunkSize = 16
    for (let i = 0; i < files.length; i += chunkSize) {
      const slice = files.slice(i, i + chunkSize)
      const chunkResults = await Promise.all(
        slice.map(async (file): Promise<UploadFileItem> => {
          let lat: number | undefined
          let lng: number | undefined
          let hasGps = false

          try {
            const gps = await exifr.gps(file)
            if (gps && typeof gps.latitude === 'number' && typeof gps.longitude === 'number') {
              lat = Number(gps.latitude.toFixed(6))
              lng = Number(gps.longitude.toFixed(6))
              hasGps = true
            }
          } catch (err) {
            console.warn('GPS extraction failed for', file.name, err)
          }

          return {
            file,
            name: file.name,
            sizeStr: (file.size / 1024 / 1024).toFixed(2) + ' MB',
            latitude: lat,
            longitude: lng,
            hasGps,
          }
        }),
      )
      parsedItems.push(...chunkResults)
    }

    selectedFiles.value = [...selectedFiles.value, ...parsedItems]

    if (!projectName.value) {
      projectName.value = generateDefaultProjectName()
    }
  } finally {
    isParsingExif.value = false
  }
}

function onFilesSelected(event: Event) {
  const input = event.target as HTMLInputElement
  if (!input.files || input.files.length === 0) return
  processIncomingFiles(Array.from(input.files))
  input.value = ''
}

function onDragOver() {
  isDragging.value = true
}

function onDragLeave(event: DragEvent) {
  // Prevent flickering when hovering over child elements
  const currentTarget = event.currentTarget as HTMLElement
  const relatedTarget = event.relatedTarget as Node | null
  if (!currentTarget.contains(relatedTarget)) {
    isDragging.value = false
  }
}

function onDrop(event: DragEvent) {
  isDragging.value = false
  if (!event.dataTransfer?.files || event.dataTransfer.files.length === 0) return

  const files = Array.from(event.dataTransfer.files).filter((file) => {
    const ext = file.name.toLowerCase()
    return ext.endsWith('.jpg') || ext.endsWith('.jpeg') || ext.endsWith('.png')
  })

  if (files.length === 0) {
    alert('請上傳 JPG 或 PNG 格式之無人機空拍照片')
    return
  }

  processIncomingFiles(files)
}

function removeFile(index: number) {
  selectedFiles.value.splice(index, 1)
  if (selectedFiles.value.length === 0) {
    projectName.value = ''
  }
}

function clearFiles() {
  selectedFiles.value = []
  projectName.value = ''
}

function handleCancelUpload() {
  if (abortController.value) {
    abortController.value.abort()
    abortController.value = null
  }
  isUploading.value = false
}

async function cleanupUploadSession(uploadId: string | null) {
  if (!uploadId) return
  try {
    await fetch(`/api/task/odm-task/upload/${encodeURIComponent(uploadId)}`, {
      method: 'DELETE',
    })
  } catch (cleanupErr) {
    console.warn('Failed to clean up upload session:', cleanupErr)
  }
}

async function handleStartOdmTask() {
  if (selectedFiles.value.length === 0) {
    alert('請先拖入或選取空拍照片')
    return
  }

  const filesToUpload = selectedFiles.value.map((item) => item.file)
  const uploadError = getUploadError(filesToUpload)
  if (uploadError) {
    alert(uploadError)
    return
  }

  isUploading.value = true
  uploadStage.value = 'init'
  uploadedCount.value = 0
  uploadTotal.value = filesToUpload.length
  abortController.value = new AbortController()
  const signal = abortController.value.signal
  const currentName = projectName.value.trim() || generateDefaultProjectName()
  const totalBytes = filesToUpload.reduce((sum, f) => sum + f.size, 0)
  let uploadId: string | null = null

  try {
    const initRes = await fetch('/api/task/odm-task/init', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: currentName,
        total_images: filesToUpload.length,
        total_bytes: totalBytes,
      }),
      signal,
    })
    const initData = await initRes.json().catch(() => null)
    if (!initRes.ok || !initData?.result || !initData?.data?.upload_id) {
      const errMsg = initData?.message || '建立正射拼接任務失敗，請檢查 NodeODM 伺服器狀態'
      alert(errMsg)
      return
    }
    uploadId = String(initData.data.upload_id)

    uploadStage.value = 'uploading'
    const batches = splitUploadBatches(filesToUpload)
    for (const batch of batches) {
      const formData = new FormData()
      for (const f of batch) {
        formData.append('files', f)
      }
      const uploadRes = await fetch(
        `/api/task/odm-task/upload/${encodeURIComponent(uploadId)}`,
        {
          method: 'POST',
          body: formData,
          signal,
        },
      )
      const uploadData = await uploadRes.json().catch(() => null)
      if (!uploadRes.ok || !uploadData?.result) {
        await cleanupUploadSession(uploadId)
        uploadId = null
        const errMsg = uploadData?.message || '上傳照片批次失敗，請稍後重試'
        alert(errMsg)
        return
      }
      uploadedCount.value += batch.length
    }

    uploadStage.value = 'committing'
    const commitRes = await fetch(
      `/api/task/odm-task/commit/${encodeURIComponent(uploadId)}`,
      {
        method: 'POST',
        signal,
      },
    )
    const commitData = await commitRes.json().catch(() => null)
    if (commitRes.ok && commitData?.result) {
      const newProj: Project = {
        id: commitData.data.id,
        name: currentName,
        images: filesToUpload.length,
        progress: 0,
        fileNames: filesToUpload.map((f) => f.name),
      }
      uploadId = null
      clearFiles()
      emit('projectCreated', newProj)
    } else {
      await cleanupUploadSession(uploadId)
      uploadId = null
      const errMsg = commitData?.message || '建立正射拼接任務失敗，請檢查 NodeODM 伺服器狀態'
      alert(errMsg)
    }
  } catch (err: any) {
    await cleanupUploadSession(uploadId)
    if (err?.name === 'AbortError') {
      console.log('Upload aborted by user')
      return
    }
    console.error('Failed to submit ODM task:', err)
    alert('上傳連線失敗，請確認後端與 NodeODM 服務狀態')
  } finally {
    isUploading.value = false
    uploadStage.value = 'idle'
    uploadedCount.value = 0
    uploadTotal.value = 0
    abortController.value = null
  }
}
</script>

<template>
  <div class="flex h-full w-full flex-col overflow-y-auto bg-background p-6">
    <div class="mx-auto flex w-full max-w-4xl flex-col items-center justify-center gap-6 py-6">



      <!-- 2. 中央上傳拖曳框 (Center Upload Dropzone - 加大字體與焦點感) -->
      <div
        data-tour="upload-dropzone"
        class="group relative flex w-full flex-col items-center justify-center rounded-2xl border-2 border-dashed p-10 sm:p-14 text-center transition-all duration-200 cursor-pointer select-none"
        :class="[
          isDragging
            ? 'border-primary bg-primary/5 scale-[1.01] shadow-lg ring-2 ring-primary/30'
            : 'border-border/80 bg-card/40 hover:border-primary/60 hover:bg-muted/30 hover:shadow-sm',
        ]"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="onDragLeave"
        @drop.prevent="onDrop"
        @click="triggerFileInput"
      >
        <input
          ref="fileInputRef"
          type="file"
          multiple
          accept=".jpg,.jpeg,.png"
          class="hidden"
          @change="onFilesSelected"
        />

        <div class="flex size-20 items-center justify-center rounded-full bg-primary/10 text-primary transition-transform duration-200 group-hover:scale-110 shadow-xs">
          <UploadCloud class="size-10" />
        </div>

        <h3 class="mt-5 text-lg font-bold text-foreground sm:text-2xl">
          拖曳無人機空拍照片至此處，或點擊瀏覽選取
        </h3>
        <p class="mt-2 text-sm text-muted-foreground sm:text-base">
          支援批次拖入多張高解析度航拍影像（.jpg、.jpeg、.png）
        </p>
        <p class="mt-2 text-sm text-muted-foreground">
          每次最多 {{ uploadLimits.images }} 張；任務依序拼接。
          請使用同一個瀏覽器查看歷史任務，清除網站資料後將無法找回。
        </p>

        <div class="mt-6">
          <Button
            type="button"
            variant="default"
            size="lg"
            class="h-11 gap-2.5 rounded-full px-7 text-sm sm:text-base font-semibold shadow-sm pointer-events-none"
          >
            <Camera class="size-4" />
            瀏覽選取檔案
          </Button>
        </div>
      </div>

      <!-- 3. 即時預檢與確認面板 (Pre-check Summary Panel) -->
      <div
        v-if="selectedFiles.length > 0 || isParsingExif"
        class="w-full space-y-4 rounded-2xl border bg-card p-5 sm:p-6 shadow-sm transition-all"
      >
        <!-- 狀態資訊列 -->
        <div class="flex flex-wrap items-center justify-between gap-3 border-b pb-4">
          <div class="flex items-center gap-2 text-sm sm:text-base font-bold text-foreground">
            <ImageIcon class="size-5 text-primary" />
            <span>已載入待處理相片：</span>
            <span class="text-primary font-bold text-base sm:text-lg">{{ selectedFiles.length }} 張</span>
            <span class="text-xs sm:text-sm text-muted-foreground font-normal">（總容量 {{ totalFileSizeStr }}）</span>
          </div>

          <div class="flex items-center gap-2.5">
            <!-- EXIF 解析中指示器 -->
            <span v-if="isParsingExif" class="inline-flex items-center gap-1.5 text-xs sm:text-sm text-muted-foreground">
              <Spinner class="size-4 animate-spin text-primary" />
              <span>解析 GPS 資訊中...</span>
            </span>

            <!-- GPS 狀態徽章 -->
            <Badge
              v-else-if="allHaveGps"
              variant="outline"
              class="border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 gap-1.5 text-xs sm:text-sm px-3 py-1 font-semibold"
            >
              <CheckCircle2 class="size-4" />
              <span>GPS 完整度 100% ({{ gpsValidCount }}/{{ selectedFiles.length }})</span>
            </Badge>

            <Badge
              v-else
              variant="outline"
              class="border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400 gap-1.5 text-xs sm:text-sm px-3 py-1 font-semibold"
            >
              <AlertTriangle class="size-4" />
              <span>有 {{ selectedFiles.length - gpsValidCount }} 張缺少 GPS 座標</span>
            </Badge>

            <Button
              type="button"
              variant="ghost"
              size="sm"
              class="h-8 px-3 text-xs sm:text-sm text-muted-foreground hover:text-destructive font-medium"
              :disabled="isUploading"
              @click="clearFiles"
            >
              <Trash2 class="mr-1.5 size-4" />
              清空
            </Button>
          </div>
        </div>

        <!-- 照片列表橫向滾動縮圖 -->
        <div class="flex gap-3 overflow-x-auto py-2">
          <div
            v-for="(item, idx) in selectedFiles"
            :key="`${item.name}-${idx}`"
            class="relative flex shrink-0 items-center gap-3 rounded-xl border bg-muted/20 px-3.5 py-2.5 text-xs sm:text-sm transition-colors hover:bg-muted/40"
          >
            <div class="flex size-8 shrink-0 items-center justify-center rounded-lg bg-background text-muted-foreground border">
              <ImageIcon class="size-4" />
            </div>

            <div class="flex flex-col min-w-0 max-w-[160px]">
              <span class="truncate font-semibold text-foreground text-xs sm:text-sm" :title="item.name">
                {{ item.name }}
              </span>
              <span class="text-xs text-muted-foreground truncate">
                {{ item.hasGps ? `${item.latitude}, ${item.longitude}` : '無 GPS' }} · {{ item.sizeStr }}
              </span>
            </div>

            <button
              type="button"
              class="ml-1 inline-flex size-6 shrink-0 items-center justify-center rounded-full text-muted-foreground hover:bg-muted hover:text-foreground transition-colors cursor-pointer"
              :disabled="isUploading"
              @click="removeFile(idx)"
              title="移除此照片"
            >
              <X class="size-3.5" />
            </button>
          </div>
        </div>

        <!-- 上傳進度條 -->
        <div
          v-if="isUploading"
          class="space-y-1.5 rounded-xl border border-primary/20 bg-primary/5 px-4 py-3"
          data-testid="upload-progress"
        >
          <div class="flex items-center justify-between text-xs sm:text-sm font-medium text-foreground">
            <span>{{ uploadStatusText }}</span>
            <span class="tabular-nums text-primary font-semibold">{{ uploadProgressPct }}%</span>
          </div>
          <div class="h-2 w-full overflow-hidden rounded-full bg-primary/15">
            <div
              class="h-full rounded-full bg-primary transition-all duration-300"
              :style="{ width: `${uploadStage === 'committing' ? 100 : uploadProgressPct}%` }"
            />
          </div>
        </div>

        <!-- 專案設定與提交列 -->
        <div class="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-4 pt-3 border-t">
          <div class="flex flex-1 items-center gap-3">
            <span class="text-xs sm:text-sm font-semibold text-foreground shrink-0">專案名稱：</span>
            <Input
              v-model="projectName"
              type="text"
              placeholder="輸入專案名稱（例如：田間航拍_水稻試驗）"
              class="h-10 text-xs sm:text-sm"
              :disabled="isUploading"
            />
          </div>

          <div class="flex items-center gap-2">
            <Button
              id="btn-start-odm-task"
              data-tour="start-stitching"
              type="button"
              size="default"
              class="h-10 gap-2 px-7 text-sm font-bold shadow-xs cursor-pointer"
              :disabled="selectedFiles.length === 0 || isUploading || isParsingExif"
              @click="handleStartOdmTask"
            >
              <Spinner v-if="isUploading" class="size-4 animate-spin" />
              <Sparkles v-else class="size-4" />
              <span>{{ isUploading ? uploadStatusText : '開始航拍正射拼接' }}</span>
            </Button>

            <Button
              v-if="isUploading"
              data-tour="cancel-upload"
              type="button"
              variant="destructive"
              size="default"
              class="h-10 gap-1.5 px-4 text-sm font-semibold shadow-xs cursor-pointer animate-in fade-in"
              @click="handleCancelUpload"
            >
              <XCircle class="size-4" />
              <span>取消上傳</span>
            </Button>
          </div>
        </div>
      </div>

    </div>
  </div>
</template>
