<script lang="ts">
export const description = "Collapsible nested sidebars."
export const iframeHeight = "800px"
</script>
<script setup lang="ts">
import {
  FileCodeIcon,
  XIcon,
  Plus,
  Upload,
  ImageIcon,
  Clock,
  Images,
  CheckCircle2,
  Layers,
  Trash2,
  Sparkles,
  ZoomIn,
  ZoomOut,
  Scan,
  RotateCcw,
  RotateCw,
  Compass,
  MousePointer,
  X,
  XCircle,
  Save,
  Pencil,
  AlertCircle,
} from '@lucide/vue'
import { useCanvasViewport, ROTATE_STEP_DEG } from './lib/useCanvasViewport'
import AppSidebar from "@/components/AppSidebar.vue"
import { Badge } from "@/components/ui/badge"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '@/components/ui/form'
import {
  Attachment,
  AttachmentContent,
  AttachmentDescription,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from '@/components/ui/attachment'
import { Separator } from "@/components/ui/separator"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import {
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import FloatingPersona from './components/FloatingPersona.vue'
import DroneHomeUpload from './components/DroneHomeUpload.vue'
import ScenarioWorkspace from './components/ScenarioWorkspace.vue'
import SpectralWorkspace from './components/SpectralWorkspace.vue'
import { hasConfiguredScenario, normalizeRecommendedFormulas, type ScenarioData } from './lib/scenarioSchema'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import PlotToolbar from './components/PlotToolbar.vue'
import PlantDetectionPanel from './components/PlantDetectionPanel.vue'
import { usePlantDetection } from './lib/usePlantDetection'
import PlotCanvasOverlay from './components/PlotCanvasOverlay.vue'
import PlotTreatmentDialog, { type TreatmentData } from './components/PlotTreatmentDialog.vue'
import StepNavigationHUD from './components/StepNavigationHUD.vue'
import ImageDownloadPanel from './components/ImageDownloadPanel.vue'
import { usePlots, type NormalizedPoint, type PlotItem } from './lib/usePlots'
import { useChatAgent } from './lib/useChatAgent'
import { useOdmProgress } from './lib/useOdmProgress'
import exifr from 'exifr'

const { clearChat } = useChatAgent()
const { listenProgress } = useOdmProgress()

const {
  plots,
  activeMode,
  selectedPlotNumber,
  selectedPlotNumbers,
  isDirty,
  isSaving,
  saveState,
  errorMessage,
  gridState,
  existingTreatments,
  getPlotColor,
  loadPlots,
  savePlots,
  flushAutoSave,
  cancelPendingAutoSave,
  addPlotWithTreatment,
  updatePlotTreatment,
  updatePlotTreatments,
  updatePlotPoints,
  deletePlot,
  deletePlots,
  clearAllPlots,
  selectPlots,
  togglePlotSelection,
  clearPlotSelection,
  startGridMode,
  closeGridMode,
  updateGridCorner,
  updateGridCorners,
  moveGrid,
  detectMarkers,
  computeGridPlots,
  confirmBatchGenerate,
  toggleExcludeGridCell,
  clearExcludedGridCells,
  duplicatePlot,
  duplicatePlots,
  pastePlotWithDelta,
  duplicateAllPlots,
  movePlot,
  movePlots,
  copyPlotsToClipboard,
  pastePlotsFromClipboard,
  importPlotsFromExternal,
  setScenario,
} = usePlots()

const detection = usePlantDetection(plots, importPlotsFromExternal)
const { active: scanning, previews, adjustment } = detection
const plotsReady = ref(false)

function scanPlants() {
  if (!selectedProject.value || !plotsReady.value || currentStep.value !== 3) return
  activeMode.value = 'pan'
  isRotateToolActive.value = false
  clearPlotSelection()
  void detection.scan(selectedProject.value.id)
}

function canLeavePreview() {
  return !previews.value.length || window.confirm('尚未確認新增小區，確定捨棄預覽並離開？')
}

const previewGridPlots = computed(() => {
  if (!gridState.value.isActive) return []
  return computeGridPlots()
})

async function handleDetectMarkers() {
  if (!selectedProject.value?.id) return
  await detectMarkers(selectedProject.value.id)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handleConfirmGrid() {
  confirmBatchGenerate('append')
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handleDuplicatePlot(plotNum: number) {
  duplicatePlot(plotNum)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handlePastePlot(payload: { sourcePlot: PlotItem; delta: { dx: number; dy: number } }) {
  pastePlotWithDelta(payload.sourcePlot, payload.delta)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handleClearAllPlots() {
  if (plots.value.length === 0) return
  if (confirm(`確定要清空畫布上的所有 ${plots.value.length} 個小區嗎？`)) {
    clearAllPlots()
    nextTick(() => plotCanvasOverlayRef.value?.redraw())
  }
}

const drawTool = ref<'rect' | 'polygon' | 'eraser'>('rect')

const plotCanvasOverlayRef = ref<InstanceType<typeof PlotCanvasOverlay> | null>(null)
const scenarioWorkspaceRef = ref<InstanceType<typeof ScenarioWorkspace> | null>(null)
const scenarioHasUnsaved = ref(false)
const orthoContainerRef = ref<HTMLDivElement | null>(null)
const viewportRef = ref<HTMLDivElement | null>(null)
const imageRef = ref<HTMLImageElement | null>(null)

const viewport = useCanvasViewport()
const isRotateToolActive = ref(false)

const isDrawing = computed(() => plotCanvasOverlayRef.value?.isDrawing?.() || false)

const treatmentDialogState = ref<{
  open: boolean
  isNewPlot: boolean
  plotNumber: number | null
  plotNumbers: number[]
  points: NormalizedPoint[] | null
  initialTreatment: string
  initialDose: string
  initialIsControl: boolean
  isMixed: boolean
}>({
  open: false,
  isNewPlot: true,
  plotNumber: null,
  plotNumbers: [],
  points: null,
  initialTreatment: '',
  initialDose: '',
  initialIsControl: false,
  isMixed: false,
})

function onFitToScreen() {
  const container = viewportRef.value
  const img = imageRef.value
  if (!container || !img) return
  viewport.fitToViewport(
    container.clientWidth,
    container.clientHeight,
    img.naturalWidth || 1,
    img.naturalHeight || 1,
    24
  )
  nextTick(() => {
    plotCanvasOverlayRef.value?.syncCanvasSize()
  })
}

function handleWindowResize() {
  if (viewportRef.value && imageRef.value && imageRef.value.complete && imageRef.value.naturalWidth > 0) {
    onFitToScreen()
  }
}

function onZoomIn() {
  const w = viewportRef.value?.clientWidth
  const h = viewportRef.value?.clientHeight
  viewport.zoomIn(w, h)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onZoomOut() {
  const w = viewportRef.value?.clientWidth
  const h = viewportRef.value?.clientHeight
  viewport.zoomOut(w, h)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onRotateLeft() {
  const w = viewportRef.value?.clientWidth
  const h = viewportRef.value?.clientHeight
  viewport.rotateBy(-ROTATE_STEP_DEG, w, h)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onRotateRight() {
  const w = viewportRef.value?.clientWidth
  const h = viewportRef.value?.clientHeight
  viewport.rotateBy(ROTATE_STEP_DEG, w, h)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onResetRotation() {
  const w = viewportRef.value?.clientWidth
  const h = viewportRef.value?.clientHeight
  viewport.resetRotation(w, h)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function toggleRotateTool() {
  isRotateToolActive.value = !isRotateToolActive.value
}

watch([activeMode, () => gridState.value.isActive], () => {
  isRotateToolActive.value = false
})

function onImageLoaded() {
  isImageLoading.value = false
  nextTick(() => {
    onFitToScreen()
  })
}

function onPlotDrawn(points: NormalizedPoint[]) {
  addPlotWithTreatment(points, '', '', true)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onEditPlot(plot: PlotItem) {
  if (currentStep.value !== 3) return
  treatmentDialogState.value = {
    open: true,
    isNewPlot: false,
    plotNumber: plot.plot_number,
    plotNumbers: [plot.plot_number],
    points: null,
    initialTreatment: plot.treatment,
    initialDose: plot.dose,
    initialIsControl: plot.is_control,
    isMixed: false,
  }
}

function onEditPlots(selectedPlots: PlotItem[]) {
  if (currentStep.value !== 3 || selectedPlots.length === 0) return
  if (selectedPlots.length === 1) {
    onEditPlot(selectedPlots[0])
    return
  }

  const first = selectedPlots[0]
  const isSame = selectedPlots.every(
    (p) => p.is_control === first.is_control && p.treatment === first.treatment && p.dose === first.dose
  )

  treatmentDialogState.value = {
    open: true,
    isNewPlot: false,
    plotNumber: null,
    plotNumbers: selectedPlots.map((p) => p.plot_number),
    points: null,
    initialTreatment: isSame ? first.treatment : '',
    initialDose: isSame ? first.dose : '',
    initialIsControl: isSame ? first.is_control : false,
    isMixed: !isSame,
  }
}

function onDialogConfirm(data: TreatmentData) {
  if (treatmentDialogState.value.isNewPlot && treatmentDialogState.value.points) {
    addPlotWithTreatment(
      treatmentDialogState.value.points,
      data.treatment,
      data.dose,
      data.isControl
    )
  } else if (!treatmentDialogState.value.isNewPlot) {
    if (treatmentDialogState.value.plotNumbers && treatmentDialogState.value.plotNumbers.length > 0) {
      updatePlotTreatments(
        treatmentDialogState.value.plotNumbers,
        data.treatment,
        data.dose,
        data.isControl
      )
    } else if (treatmentDialogState.value.plotNumber !== null) {
      updatePlotTreatment(
        treatmentDialogState.value.plotNumber,
        data.treatment,
        data.dose,
        data.isControl
      )
    }
  }
  treatmentDialogState.value.open = false
  treatmentDialogState.value.points = null
  treatmentDialogState.value.plotNumbers = []
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onDialogCancel() {
  treatmentDialogState.value.open = false
  treatmentDialogState.value.points = null
  treatmentDialogState.value.plotNumbers = []
}

function onDialogDelete(payload: { plotNumber: number | null; plotNumbers: number[] }) {
  if (payload.plotNumbers && payload.plotNumbers.length > 0) {
    deletePlots(payload.plotNumbers)
  } else if (payload.plotNumber !== null) {
    deletePlot(payload.plotNumber)
  }
  treatmentDialogState.value.open = false
  treatmentDialogState.value.points = null
  treatmentDialogState.value.plotNumbers = []
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function onUpdatePlotPoints(payload: { plotNumber: number; points: NormalizedPoint[] }) {
  updatePlotPoints(payload.plotNumber, payload.points)
}

function onSelectPlot(plotNumber: number | null) {
  // The overlay emits the plural selection first; its null single value must preserve multi-selection.
  if (plotNumber === null) {
    if (selectedPlotNumbers.value.length <= 1) {
      selectedPlotNumbers.value = []
    }
  } else {
    selectedPlotNumbers.value = [plotNumber]
  }
}

function onSelectPlots(plotNumbers: number[]) {
  selectedPlotNumbers.value = plotNumbers
}

function handleCopyToClipboard() {
  copyPlotsToClipboard()
}

function handlePasteFromClipboard() {
  pastePlotsFromClipboard()
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handleDeleteSelectedPlots() {
  if (selectedPlotNumbers.value.length > 0) {
    deletePlots(selectedPlotNumbers.value)
    nextTick(() => plotCanvasOverlayRef.value?.redraw())
  } else if (selectedPlotNumber.value !== null) {
    deletePlot(selectedPlotNumber.value)
    nextTick(() => plotCanvasOverlayRef.value?.redraw())
  }
}

function handleDuplicateSelectedPlots() {
  if (selectedPlotNumbers.value.length > 1) {
    duplicatePlots(selectedPlotNumbers.value)
    nextTick(() => plotCanvasOverlayRef.value?.redraw())
  } else if (selectedPlotNumber.value !== null) {
    duplicatePlot(selectedPlotNumber.value)
    nextTick(() => plotCanvasOverlayRef.value?.redraw())
  }
}

function handleMovePlots(payload: { plotNumbers: number[]; delta: { dx: number; dy: number } }) {
  movePlots(payload.plotNumbers, payload.delta)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handleDeletePlots(plotNumbers: number[]) {
  deletePlots(plotNumbers)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

function handleDuplicatePlots(plotNumbers: number[]) {
  duplicatePlots(plotNumbers)
  nextTick(() => plotCanvasOverlayRef.value?.redraw())
}

async function handleSavePlots() {
  if (!selectedProject.value?.id) return
  await savePlots(selectedProject.value.id)
}

const currentStep = ref<1 | 2 | 3 | 4>(1)

const currentStepTitle = computed(() => {
  switch (currentStep.value) {
    case 1:
      return '步驟 1：航拍正射'
    case 2:
      return '步驟 2：試驗情境'
    case 3:
      return '步驟 3：小區標註'
    case 4:
      return '步驟 4：光譜分析'
    default:
      return ''
  }
})

// 檢查指定步驟是否已達解鎖條件（步驟 3 與 4 需完成正射影像拼接且已建置步驟 2 試驗情境表單）
function isStepUnlocked(stepId: 1 | 2 | 3 | 4): boolean {
  if (stepId === 1 || stepId === 2) return true
  const isOrthoReady = (selectedProject.value?.progress ?? 0) === 100
  const isScenarioReady = hasConfiguredScenario(selectedProject.value?.scenario)
  if (stepId === 3) return isOrthoReady && isScenarioReady
  if (stepId === 4) return isOrthoReady && isScenarioReady && plots.value.length > 0
  return false
}

async function ensurePlotsSavedBeforeLeave(confirmMessage: string): Promise<boolean> {
  if (!selectedProject.value?.id) return true
  if (isDirty.value || isSaving.value) {
    const saved = await flushAutoSave(selectedProject.value.id)
    if (!saved && isDirty.value) {
      return window.confirm(confirmMessage)
    }
  }
  return true
}

async function ensureScenarioSavedBeforeLeave(confirmMessage: string): Promise<boolean> {
  if (!selectedProject.value?.id) return true
  if (currentStep.value === 2 && typeof scenarioWorkspaceRef.value?.flushScenarioSave === 'function') {
    const saved = await scenarioWorkspaceRef.value.flushScenarioSave()
    if (!saved) {
      return window.confirm(confirmMessage)
    }
  }
  return true
}

function resetStepFormula(targetStep: 1 | 2 | 3 | 4) {
  // 僅步驟 4 啟用光譜指標，離開步驟 4 切換至其他步驟時自動重置為原始 RGB
  if (targetStep !== 4) {
    selectedFormula.value = 'rgb'
  }
}

const analysisDialog = ref(false)
const patrolUnsaved = ref(false)
const analysisIds = computed(() => {
  const recommended = normalizeRecommendedFormulas(selectedProject.value?.scenario?.recommended_formulas)
  return recommended.length ? recommended : formulas.value.map(f => f.id)
})

function canLeavePatrol() {
  return !patrolUnsaved.value || window.confirm('現勘清單尚未複製。離開會清除複查進度，確定離開？')
}

let projectSwitchSeq = 0

async function selectProject(project: Project | null) {
  if (project?.id === selectedProject.value?.id || !canLeavePatrol() || !canLeavePreview()) return
  const seq = ++projectSwitchSeq
  const currentId = selectedProject.value?.id
  if (currentId) {
    if (currentStep.value === 2) {
      const canLeaveScenario = await ensureScenarioSavedBeforeLeave(
        '試驗情境表單尚未完成儲存，尚有未儲存的變更，確定要切換專案嗎？'
      )
      if (!canLeaveScenario || seq !== projectSwitchSeq) return
    }
    if (currentStep.value === 3 && (isDirty.value || isSaving.value)) {
      const saved = await flushAutoSave(currentId)
      if (!saved && seq === projectSwitchSeq) {
        const proceed = window.confirm('小區標註自動儲存失敗，尚有未儲存的變更，確定要切換專案嗎？')
        if (!proceed) return
      }
      if (seq !== projectSwitchSeq) return
    }
  }
  selectedProject.value = project
}

function startAnalysis() {
  if (!isStepUnlocked(4)) return
  analysisDialog.value = false
  void handleStepChange(4)
}

async function handleStepChange(targetStep: 1 | 2 | 3 | 4) {
  if (targetStep === currentStep.value) return
  if (!canLeavePreview()) return
  if (currentStep.value === 4 && !canLeavePatrol()) return
  if (!isStepUnlocked(targetStep)) {
    if ((selectedProject.value?.progress ?? 0) < 100) {
      alert(`需待正射影像拼接完成（目前進度 ${selectedProject.value?.progress ?? 0}%）方可進入該步驟`)
    } else if ((targetStep === 3 || targetStep === 4) && !hasConfiguredScenario(selectedProject.value?.scenario)) {
      alert('需先於步驟 2 完成試驗情境表單建置方可進入該步驟')
    } else if (targetStep === 4 && plots.value.length === 0) {
      alert('需先於步驟 3 完成小區網格標註方可進入各小區光譜分析')
    }
    return
  }
  if (targetStep === 4) {
    if (currentStep.value === 2) {
      const canLeaveScenario = await ensureScenarioSavedBeforeLeave(
        '試驗情境表單尚未完成儲存，尚有未儲存的變更，確定要切換步驟嗎？'
      )
      if (!canLeaveScenario) return
      setScenario(selectedProject.value?.scenario || null)
    }
    const projectId = selectedProject.value?.id
    if (!await flushAutoSave(projectId) || isDirty.value) {
      alert('請先儲存小區標註，再開始分析。')
      return
    }
    if (projectId === selectedProject.value?.id) enterStep(4)
    return
  }
  if (currentStep.value === 2) {
    const canLeaveScenario = await ensureScenarioSavedBeforeLeave(
      '試驗情境表單尚未完成儲存，尚有未儲存的變更，確定要切換步驟嗎？'
    )
    if (!canLeaveScenario) return
    setScenario(selectedProject.value?.scenario || null)
  }
  if (currentStep.value === 3) {
    const canLeave = await ensurePlotsSavedBeforeLeave(
      '小區標註自動儲存失敗，尚有未儲存的變更，確定要切換步驟嗎？'
    )
    if (!canLeave) return
  }
  enterStep(targetStep)
}

function enterStep(targetStep: 1 | 2 | 3 | 4) {
  detection.cancel()
  patrolUnsaved.value = false
  currentStep.value = targetStep
  activeMode.value = 'pan'
  isRotateToolActive.value = false
  resetStepFormula(targetStep)
  nextTick(() => {
    if (imageRef.value && imageRef.value.complete && imageRef.value.naturalWidth > 0) {
      onFitToScreen()
    }
    if (plotCanvasOverlayRef.value) {
      plotCanvasOverlayRef.value.syncCanvasSize()
      plotCanvasOverlayRef.value.redraw()
    }
  })
}

async function handleGoHome() {
  if (!canLeavePatrol() || !canLeavePreview()) return
  const canLeaveScenario = await ensureScenarioSavedBeforeLeave(
    '試驗情境表單尚未完成儲存，是否確定返回主畫面？未儲存的變更將會遺失。'
  )
  if (!canLeaveScenario) return
  const canLeave = await ensurePlotsSavedBeforeLeave(
    '小區標註自動儲存失敗，是否確定返回主畫面？未儲存的變更將會遺失。'
  )
  if (!canLeave) return
  selectedProject.value = null
  currentStep.value = 1
  await clearChat('home')
  try {
    const response = await fetch("/api/task/odm-task-list")
    const data = await response.json()
    if (response.ok && data.data) {
      projects.value = data.data
    }
  } catch (err) {
    console.error("無法同步最新專案清單", err)
  }
}


interface Formula {
  id: string
  label?: string
  badge?: string
  expr: string
  help?: string
  limitation?: string
  range?: [number, number]
}

interface UploadItem {
  name: string
  size: string
  state: 'idle' | 'uploading' | 'done' | 'error'
  latitude: number
  longitude: number
}

interface Project {
  id: string
  name: string
  images?: number
  progress?: number
  fileNames?: string[]
  scenario?: any
}

const projects = ref<Project[]>([])
const selectedProject = ref<Project | null>(null)
const processingProject = ref<Project | null>(null)
const uploadList = ref<UploadItem[]>([])
const currentUploadedFileNames = ref<string[]>([])

function syncScenarioToProjects(scenario: ScenarioData) {
  if (!selectedProject.value) return
  selectedProject.value.scenario = scenario
  const target = projects.value.find((p) => p.id === selectedProject.value?.id)
  if (target) {
    target.scenario = scenario
  }
}

function onScenarioUpdated(scenario: ScenarioData) {
  syncScenarioToProjects(scenario)
  setScenario(scenario)
}

function onScenarioSaved(scenario: ScenarioData) {
  syncScenarioToProjects(scenario)
  setScenario(scenario)
}

function onScenarioSaveStateChange(payload: { isDirty: boolean; isSaving: boolean }) {
  scenarioHasUnsaved.value = Boolean(payload.isDirty || payload.isSaving)
}
const isCreatingProject = ref(false)
const formulas = ref<Formula[]>([])
const selectedFormula = ref<string>('rgb')
const isImageLoading = ref(false)

const currentImageUrl = computed(() => {
  if (!selectedProject.value) return ''
  if (selectedFormula.value === 'rgb') {
    return `/api/task/odm-task-orthophoto/${selectedProject.value.id}`
  }
  return `/api/task/odm-task-spectral/${selectedProject.value.id}?formula=${selectedFormula.value}`
})

watch(selectedFormula, () => {
  isImageLoading.value = true
})
async function handleFileUpload(event: Event) {
  uploadList.value = []
  if (event) {
    const fileList = event.target?.files;
    for (const file of fileList) {
      const gps = await exifr.gps(file)
      if (!gps) {
        alert(`${file.name} 沒有GPS資訊`)
        event.target.value = '';
        break;
      }
      uploadList.value.push({
        name: file.name,
        size: (file.size / 1024 / 1024).toFixed(2) + 'MB',
        state: 'idle',
        latitude: gps.latitude,
        longitude: gps.longitude
      })
    }
  }
}
async function onProjectCreated(newProj: Project) {
  isCreatingProject.value = true
  try {
    const listRes = await fetch("/api/task/odm-task-list")
    const listData = await listRes.json()
    if (listRes.ok && listData.data) {
      projects.value = listData.data
    }
  } catch (err) {
    console.error("無法更新專案清單", err)
  }

  const found = projects.value.find((p) => p.id === newProj.id) || newProj
  if (newProj.fileNames && newProj.fileNames.length > 0) {
    currentUploadedFileNames.value = newProj.fileNames
  }
  selectedProject.value = found
  processingProject.value = found

  listenProgress(newProj.id, {
    onUpdate: (updated) => {
      if (selectedProject.value?.id === newProj.id && typeof updated.progress === 'number') {
        selectedProject.value.progress = updated.progress
      }
      if (processingProject.value?.id === newProj.id && typeof updated.progress === 'number') {
        processingProject.value.progress = updated.progress
      }
    },
    onComplete: () => {
      isCreatingProject.value = false
    },
    onError: () => {
      isCreatingProject.value = false
    },
  })
}


async function handleCancelStitching(id: string) {
  if (!confirm("確定要中斷航拍正射影像運算嗎？這將終止 NodeODM 拼圖運算並清理暫存。")) return
  const response = await fetch(`/api/task/odm-task/${id}`, {
    method: "DELETE",
  })
  if (!response.ok) {
    alert("中斷拼接任務失敗，請稍後再試")
    return
  }
  projects.value = projects.value.filter((p) => p.id !== id)
  if (selectedProject.value?.id === id) {
    await handleGoHome()
  }
}

async function handleDeleteProject(id: string) {
  if (!canLeavePatrol()) return
  if (!confirm("確定要刪除此專案嗎？")) return
  const response = await fetch(`/api/task/odm-task/${id}`, {
    method: "DELETE",
  })
  if (!response.ok) {
    alert("刪除專案失敗")
    return
  }
  projects.value = projects.value.filter((p) => p.id !== id)
  if (selectedProject.value?.id === id) {
    patrolUnsaved.value = false
    await handleGoHome()
  }
}

function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (patrolUnsaved.value) {
    event.preventDefault()
    event.returnValue = ''
  }
  if (
    currentStep.value === 2 &&
    (scenarioHasUnsaved.value || scenarioWorkspaceRef.value?.hasUnsavedScenario?.())
  ) {
    void scenarioWorkspaceRef.value?.flushScenarioSave?.({ keepalive: true })
    event.preventDefault()
    event.returnValue = ''
  }
  if (selectedProject.value?.id && (isDirty.value || isSaving.value)) {
    void flushAutoSave(selectedProject.value.id, { keepalive: true })
    event.preventDefault()
    event.returnValue = ''
  }
}

onMounted(async () => {
  window.addEventListener('resize', handleWindowResize)
  window.addEventListener('beforeunload', handleBeforeUnload)
  try {
    const formulasRes = await fetch("/api/task/odm-task-formulas")
    const formulasData = await formulasRes.json()
    if (formulasRes.ok && formulasData.data) {
      formulas.value = formulasData.data
    }
  } catch (err) {
    console.error("無法取得光譜演算法清單", err)
  }

  const response = await fetch("/api/task/odm-task-list")
  const data = await response.json()
  if (!response.ok) {
    return
  }
  projects.value = data.data
  processingProject.value = projects.value.find((p) => p.progress !== 100) || null
  if (processingProject.value) {
    const targetId = processingProject.value.id
    listenProgress(targetId, {
      onUpdate: (updated) => {
        if (processingProject.value?.id === targetId && typeof updated.progress === 'number') {
          processingProject.value.progress = updated.progress
        }
        if (selectedProject.value?.id === targetId && typeof updated.progress === 'number') {
          selectedProject.value.progress = updated.progress
        }
      },
      onComplete: () => {
        isCreatingProject.value = false
      },
    })
  }
})

onUnmounted(() => {
  detection.cancel()
  window.removeEventListener('resize', handleWindowResize)
  window.removeEventListener('beforeunload', handleBeforeUnload)
  cancelPendingAutoSave()
})

watch(selectedProject, async (newProj, oldProj) => {
  detection.cancel()
  plotsReady.value = false
  patrolUnsaved.value = false
  analysisDialog.value = false
  if (oldProj?.id && oldProj.id !== newProj?.id) {
    if (currentStep.value === 2 && typeof scenarioWorkspaceRef.value?.flushScenarioSave === 'function') {
      await scenarioWorkspaceRef.value.flushScenarioSave()
    }
    if (isDirty.value || isSaving.value) {
      await flushAutoSave(oldProj.id)
    }
  }
  scenarioHasUnsaved.value = false
  currentStep.value = 1
  uploadList.value = []
  selectedFormula.value = 'rgb'
  isImageLoading.value = true
  if (newProj?.id) {
    setScenario(newProj.scenario || null)
    await loadPlots(newProj.id)
    if (selectedProject.value?.id === newProj.id) plotsReady.value = !errorMessage.value
  } else {
    setScenario(null)
    await loadPlots('')
  }
})

</script>

<template>
  <SidebarProvider :style="{
    '--sidebar-width': '350px',
  }">
    <AppSidebar v-model:is-creating-project="isCreatingProject" :selected-project="selectedProject" @update:selected-project="selectProject"
      v-model:projects="projects" />
    <SidebarInset>
      <header class="bg-background sticky top-0 z-30 flex h-14 shrink-0 items-center gap-2 border-b px-4">
        <SidebarTrigger class="-ml-1 cursor-pointer" title="切換側邊欄" />
        <Separator orientation="vertical" class="mr-2 data-[orientation=vertical]:h-4" />
        <Breadcrumb class="min-w-0 flex-1">
          <BreadcrumbList class="flex-nowrap">
            <BreadcrumbItem>
              <BreadcrumbLink
                href="#"
                class="cursor-pointer font-medium"
                :class="{ 'text-foreground font-semibold': !selectedProject }"
                @click.prevent="handleGoHome"
              >
                主畫面
              </BreadcrumbLink>
            </BreadcrumbItem>
            <template v-if="selectedProject">
              <BreadcrumbSeparator class="hidden md:block" />
              <BreadcrumbItem class="min-w-0">
                <BreadcrumbLink class="truncate font-semibold text-foreground">
                  {{ selectedProject.name }}
                </BreadcrumbLink>
              </BreadcrumbItem>
            </template>
          </BreadcrumbList>
        </Breadcrumb>
        <div v-if="selectedProject" class="ml-auto flex shrink-0 items-center gap-2">
          <ImageDownloadPanel
            :key="selectedProject.id"
            :project-id="selectedProject.id"
            :project-name="selectedProject.name"
            :progress="selectedProject.progress"
            :formulas="formulas"
            :current-formula="selectedFormula"
          />
          <Button
            variant="destructive"
            size="sm"
            class="cursor-pointer"
            @click="handleDeleteProject(selectedProject.id)"
          >
            刪除專案
          </Button>
        </div>
      </header>
      <!-- 當選定專案時的四步驟工作流 -->
      <div v-if="selectedProject" class="relative flex flex-1 flex-col h-[calc(100vh-3.5rem)] max-h-[calc(100vh-3.5rem)] overflow-hidden">
        <!-- 左上角懸浮專案資訊與步驟膠囊 HUD (步驟 1、3 顯示；步驟 2 與步驟 4 保留專屬多欄工作區版面) -->
        <div
          v-if="currentStep !== 2 && currentStep !== 4"
          data-testid="project-status-hud"
          class="absolute top-4 left-4 z-20 flex flex-wrap items-center gap-3 rounded-2xl border border-white/15 bg-zinc-950/85 px-4 py-2 text-white shadow-2xl backdrop-blur-md"
        >
          <div class="flex flex-col">
            <span class="text-sm font-bold text-zinc-100 tracking-tight leading-tight">{{ selectedProject.name }}</span>
            <span class="font-mono text-[10px] text-zinc-400">ID: {{ selectedProject.id.slice(0, 13) }}...</span>
          </div>
          <div class="h-4 w-px bg-white/15" />
          <Badge variant="outline" class="font-medium text-xs text-purple-300 border-purple-400/40 bg-purple-950/40">
            {{ currentStepTitle }}
          </Badge>
          <div class="flex items-center gap-1.5">
            <Badge :variant="selectedProject.progress === 100 ? 'default' : 'secondary'" class="text-xs">
              <CheckCircle2 v-if="selectedProject.progress === 100" class="size-3.5 mr-1" />
              <Spinner v-else class="size-3.5 mr-1 animate-spin" />
              {{ selectedProject.progress === 100 ? '已完成' : `處理中 (${selectedProject.progress ?? 0}%)` }}
            </Badge>
            <Badge variant="outline" class="text-xs text-zinc-300 border-white/20">
              <Images class="size-3.5 mr-1 text-zinc-400" />
              {{ selectedProject.images ?? 0 }} 張相片
            </Badge>
            <Badge
              v-if="selectedProject.progress === 100 && currentStep === 3 && saveState === 'saving'"
              data-testid="plots-autosave-status"
              variant="outline"
              class="text-xs text-amber-300 border-amber-400/40 bg-amber-950/40"
            >
              <Spinner class="size-3 mr-1 animate-spin" />
              自動儲存中...
            </Badge>
            <Badge
              v-else-if="selectedProject.progress === 100 && currentStep === 3 && saveState === 'pending'"
              data-testid="plots-autosave-status"
              variant="outline"
              class="text-xs text-amber-200 border-amber-400/30 bg-amber-950/30"
            >
              待自動儲存...
            </Badge>
            <button
              v-else-if="selectedProject.progress === 100 && currentStep === 3 && saveState === 'error'"
              type="button"
              data-testid="plots-autosave-status"
              class="inline-flex items-center gap-1 rounded-full border border-destructive/50 bg-destructive/20 px-2.5 py-0.5 text-xs font-medium text-red-200 cursor-pointer hover:bg-destructive/30 transition-colors"
              :title="errorMessage || '自動儲存失敗'"
              @click="handleSavePlots"
            >
              <AlertCircle class="size-3.5" />
              儲存失敗（點擊重試）
            </button>
            <Badge
              v-else-if="scanning && currentStep === 3"
              variant="outline"
              class="border-yellow-400/40 text-xs text-yellow-200"
            >
              預覽中，尚未新增
            </Badge>
            <Badge
              v-else-if="selectedProject.progress === 100 && currentStep === 3 && saveState === 'saved'"
              data-testid="plots-autosave-status"
              variant="outline"
              class="text-xs text-emerald-300 border-emerald-400/40 bg-emerald-950/40"
            >
              <CheckCircle2 class="size-3.5 mr-1" />
              已自動儲存（{{ plots.length }} 區）
            </Badge>
            <Badge
              v-if="selectedProject.progress === 100 && currentStep === 4"
              variant="outline"
              class="font-mono text-xs text-purple-300 border-purple-400/40 bg-purple-950/30"
            >
              {{ selectedFormula === 'rgb' ? '原始 (RGB)' : selectedFormula }}
            </Badge>
          </div>
        </div>

        <!-- 步驟 2：AI 對話式情境引導與多型態動態表單工作區 -->
        <ScenarioWorkspace
          v-if="currentStep === 2"
          ref="scenarioWorkspaceRef"
          :project-id="selectedProject.id"
          :project-name="selectedProject.name"
          :initial-scenario="selectedProject.scenario"
          :file-names="currentUploadedFileNames"
          :project-progress="selectedProject.progress"
          @update:scenario="onScenarioUpdated"
          @saved="onScenarioSaved"
          @save-state-change="onScenarioSaveStateChange"
        />

        <!-- 步驟 4：三欄可拖曳光譜分析工作區（左數值｜中代理人｜右光譜正射圖） -->
        <SpectralWorkspace
          v-else-if="currentStep === 4"
          @patrol-unsaved="patrolUnsaved = $event"
          :project-id="selectedProject.id"
          :project-name="selectedProject.name"
          :project-progress="selectedProject.progress"
          :scenario="selectedProject.scenario"
          :plots="plots"
          :formulas="formulas"
          :selected-formula="selectedFormula"
          :selected-plot-numbers="selectedPlotNumbers"
          :get-plot-color="getPlotColor"
          @update:selected-formula="selectedFormula = $event"
          @select-plots="onSelectPlots"
        />

        <!-- 步驟 1 與步驟 3：Google 地圖式滿版暗場工作區 (Zero-Scroll 滿版黑底視圖) -->
        <div
          v-else-if="currentStep === 1 || currentStep === 3"
          class="relative flex-1 min-h-0 w-full h-full bg-black overflow-hidden select-none"
        >
          <!-- 步驟 1 拼接運算中（進度未達 100%）：畫面中央毛玻璃進度對話卡 -->
          <div
            v-if="selectedProject.progress !== 100"
            class="absolute inset-0 z-30 flex items-center justify-center p-4 bg-black/60 backdrop-blur-xs"
          >
            <div class="w-full max-w-md rounded-2xl border border-white/15 bg-zinc-950/90 p-6 text-zinc-100 shadow-2xl backdrop-blur-md space-y-4">
              <div class="flex items-center justify-between text-sm">
                <span class="flex items-center gap-2 font-medium text-zinc-200">
                  <Spinner class="size-4 animate-spin text-purple-400" />
                  正射影像拼接運算中...
                </span>
                <span class="font-mono font-bold text-purple-400">{{ selectedProject.progress ?? 0 }}%</span>
              </div>
              <Progress :model-value="selectedProject.progress ?? 0" class="h-2 bg-white/10" />
              <p class="text-xs text-zinc-400 leading-relaxed">
                正在進行航拍特徵匹配與高解析度正射拼圖，完成後將在此直接顯示成果。您可先點擊下方切換按鈕前往「步驟 2：設定試驗情境」。
              </p>
              <div class="flex items-center justify-end gap-2 pt-1">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  class="h-8 gap-1.5 px-3 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive border-destructive/30 cursor-pointer"
                  @click="handleCancelStitching(selectedProject.id)"
                >
                  <XCircle class="size-3.5" />
                  <span>中斷拼接</span>
                </Button>
              </div>
            </div>
          </div>

          <!-- 左下角懸浮縮放 HUD 控制器 (Floating Zoom HUD) -->
          <div
            v-if="selectedProject.progress === 100"
            class="absolute bottom-4 left-4 z-20 flex items-center gap-1 rounded-xl border border-white/15 bg-zinc-950/85 p-1 text-zinc-200 shadow-2xl backdrop-blur-md"
          >
            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="size-7 p-0 cursor-pointer text-zinc-400 hover:text-white hover:bg-white/10"
                    @click="onZoomOut"
                  >
                    <ZoomOut class="size-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">縮小視角</TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <span class="w-12 text-center font-mono text-xs font-semibold text-zinc-100 select-none">
              {{ viewport.zoomPercentage }}%
            </span>

            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="size-7 p-0 cursor-pointer text-zinc-400 hover:text-white hover:bg-white/10"
                    @click="onZoomIn"
                  >
                    <ZoomIn class="size-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">放大視角</TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <div class="my-1 h-3.5 w-px bg-white/20" />

            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="size-7 p-0 cursor-pointer text-zinc-400 hover:text-white hover:bg-white/10"
                    @click="onRotateLeft"
                  >
                    <RotateCcw class="size-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">逆時針旋轉 15°</TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="h-7 min-w-11 px-1.5 font-mono text-xs font-semibold cursor-pointer"
                    :class="viewport.rotationDegrees.value !== 0 ? 'text-purple-300 hover:text-purple-200 hover:bg-purple-500/20' : 'text-zinc-300 hover:text-white hover:bg-white/10'"
                    @click="onResetRotation"
                  >
                    {{ viewport.rotationDegrees }}°
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">
                  點擊重設旋轉角度為 0°（滑鼠右鍵拖曳 / 中鍵拖曳 / Alt+滾輪皆可旋轉視角）
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="size-7 p-0 cursor-pointer text-zinc-400 hover:text-white hover:bg-white/10"
                    @click="onRotateRight"
                  >
                    <RotateCw class="size-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">順時針旋轉 15°</TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="size-7 p-0 cursor-pointer transition-colors"
                    :class="isRotateToolActive ? 'bg-purple-600 text-white hover:bg-purple-500 ring-1 ring-purple-400/60' : 'text-zinc-400 hover:text-white hover:bg-white/10'"
                    :aria-pressed="isRotateToolActive"
                    data-testid="toggle-rotate-tool"
                    @click="toggleRotateTool"
                  >
                    <Compass class="size-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">
                  {{ isRotateToolActive ? '關閉滑鼠左鍵旋轉模式' : '啟用滑鼠左鍵拖曳旋轉視角（隨時也可直接用右鍵、中鍵或 Alt+滾輪旋轉）' }}
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>

            <div class="my-1 h-3.5 w-px bg-white/20" />

            <TooltipProvider :delay-duration="150">
              <Tooltip>
                <TooltipTrigger as-child>
                  <Button
                    size="sm"
                    variant="ghost"
                    class="h-7 gap-1 px-2 text-xs font-medium cursor-pointer text-zinc-300 hover:text-white hover:bg-white/10"
                    @click="onFitToScreen"
                  >
                    <Scan class="size-3.5" />
                    <span class="hidden sm:inline">最適大小</span>
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="top" class="text-xs">重設為最適畫面尺寸與 0° 視角 (Fit)</TooltipContent>
              </Tooltip>
            </TooltipProvider>
          </div>

          <!-- 右側垂直小畫家工具列 (僅步驟 3 顯示) -->
          <PlantDetectionPanel v-if="scanning && currentStep === 3"
            v-model="adjustment" :phase="detection.phase.value" :error="detection.error.value"
            :total="previews.length" :pending="detection.pending.value" :included="detection.included.value.length"
            @confirm="detection.confirm" @cancel="detection.cancel" @retry="scanPlants" />
          <PlotToolbar
            v-else-if="selectedProject.progress === 100 && currentStep === 3"
            :scan-disabled="!plotsReady"
            @detect-plants="scanPlants"
            v-model:active-mode="activeMode"
            v-model:draw-tool="drawTool"
            :plots="plots"
            :selected-plot-number="selectedPlotNumber"
            :selected-plot-numbers="selectedPlotNumbers"
            :is-dirty="isDirty"
            :is-saving="isSaving"
            :save-state="saveState"
            :error-message="errorMessage"
            :is-drawing="isDrawing"
            :grid-state="gridState"
            class="absolute top-1/2 -translate-y-1/2 right-4 z-20"
            @save="handleSavePlots"
            @undo-point="plotCanvasOverlayRef?.undoLastPoint()"
            @cancel-drawing="plotCanvasOverlayRef?.cancelDrawing()"
            @delete-selected="handleDeleteSelectedPlots"
            @duplicate-selected="handleDuplicateSelectedPlots"
            @duplicate-all="handleDuplicateAll"
            @copy-to-clipboard="handleCopyToClipboard"
            @paste-from-clipboard="handlePasteFromClipboard"
            @open-copy-from-project="copyDialogOpen = true"
            @clear-all="handleClearAllPlots"
            @start-grid="startGridMode"
            @close-grid="closeGridMode"
            @confirm-grid="handleConfirmGrid"
            @clear-excluded-cells="clearExcludedGridCells"
            @update:grid-rows="gridState.rows = $event"
            @update:grid-cols="gridState.cols = $event"
            @update:grid-margin="gridState.marginRatio = $event; gridState.scaleX = Math.max(0.05, 1 - 2 * $event); gridState.scaleY = Math.max(0.05, 1 - 2 * $event)"
            @update:grid-scale-x="gridState.scaleX = $event; gridState.marginRatio = Number(((1 - $event) / 2).toFixed(3))"
            @update:grid-scale-y="gridState.scaleY = $event"
          />

          <!-- 影像載入中遮罩 -->
          <div
            v-if="isImageLoading && selectedProject.progress === 100"
            class="absolute inset-0 z-25 flex flex-col items-center justify-center bg-black/60 backdrop-blur-xs"
          >
            <Spinner class="size-8 animate-spin text-purple-400" />
            <span class="mt-2 text-xs font-medium text-zinc-300">正射影像載入中...</span>
          </div>

          <!-- 正射影像與小區多邊形滿版黑底視角容器 -->
          <div
            ref="viewportRef"
            class="relative w-full h-full overflow-hidden select-none bg-black"
          >
            <img
              v-if="selectedProject.progress === 100"
              ref="imageRef"
              class="absolute top-0 left-0 max-w-none max-h-none pointer-events-none select-none transition-opacity duration-150"
              :class="{ 'opacity-40': isImageLoading }"
              :style="{
                width: `${viewport.baseWidth.value}px`,
                height: `${viewport.baseHeight.value}px`,
                transform: `translate3d(${viewport.panX.value}px, ${viewport.panY.value}px, 0) rotate(${viewport.rotation.value}deg) scale(${viewport.scale.value})`,
                transformOrigin: '0 0',
                imageRendering: 'auto',
              }"
              :src="currentImageUrl"
              :alt="selectedProject.name"
              @load="onImageLoaded"
              @error="isImageLoading = false"
            />
            <PlotCanvasOverlay
              v-if="selectedProject.progress === 100"
              ref="plotCanvasOverlayRef"
              :plots="currentStep === 3 || currentStep === 4 ? plots : []"
              :active-mode="currentStep === 3 ? activeMode : currentStep === 4 ? (activeMode === 'select' ? 'select' : 'pan') : 'pan'"
              :draw-tool="currentStep === 3 ? drawTool : 'rect'"
              :can-edit="currentStep === 3 && !scanning"
              :plant-previews="scanning ? previews : undefined"
              @toggle-plant="detection.toggle"
              @move-plant="detection.move"
              @cancel-scan="detection.cancel"
              :selected-plot-number="currentStep === 3 || currentStep === 4 ? selectedPlotNumber : null"
              :selected-plot-numbers="currentStep === 3 || currentStep === 4 ? selectedPlotNumbers : []"
              :get-plot-color="getPlotColor"
              :viewport="viewport"
              :is-rotate-tool-active="isRotateToolActive"
              :grid-state="currentStep === 3 ? gridState : { isActive: false, corners: [], rows: 3, cols: 3, marginRatio: 0.1, scaleX: 0.8, scaleY: 0.8, paddingRatio: 0, offsetX: 0, offsetY: 0, excludedIndices: [] }"
              :preview-plots="currentStep === 3 ? previewGridPlots : []"
              @plot-drawn="onPlotDrawn"
              @edit-plot="onEditPlot"
              @edit-plots="onEditPlots"
              @update-plot-points="onUpdatePlotPoints"
              @select-plot="onSelectPlot"
              @select-plots="onSelectPlots"
              @update-grid-corner="updateGridCorner($event.index, $event.point)"
              @update-grid-corners="updateGridCorners"
              @move-grid="moveGrid($event.delta)"
              @delete-plot="deletePlot"
              @delete-plots="handleDeletePlots"
              @duplicate-plot="handleDuplicatePlot"
              @duplicate-plots="handleDuplicatePlots"
              @move-plot="movePlot($event.plotNumber, $event.delta)"
              @move-plots="handleMovePlots"
              @toggle-exclude-grid-cell="toggleExcludeGridCell"
            />
          </div>

          <PlotTreatmentDialog
            v-if="currentStep === 3"
            v-model:open="treatmentDialogState.open"
            :plot-number="treatmentDialogState.plotNumber"
            :plot-numbers="treatmentDialogState.plotNumbers"
            :is-new-plot="treatmentDialogState.isNewPlot"
            :initial-treatment="treatmentDialogState.initialTreatment"
            :initial-dose="treatmentDialogState.initialDose"
            :initial-is-control="treatmentDialogState.initialIsControl"
            :is-mixed="treatmentDialogState.isMixed"
            :existing-treatments="existingTreatments"
            @confirm="onDialogConfirm"
            @cancel="onDialogCancel"
            @delete="onDialogDelete"
          />

          <CopyPlotsDialog
            v-if="currentStep === 3"
            v-model:open="copyDialogOpen"
            :projects="projects"
            :current-project-id="selectedProject?.id"
            @confirm="handleConfirmCopyFromProject"
          />
        </div>

        <!-- 全步驟共用置底懸浮步驟切換膠囊 (Floating Step Navigation HUD) -->
        <div class="absolute bottom-4 left-1/2 -translate-x-1/2 z-30 pointer-events-auto">
          <StepNavigationHUD
            :current-step="currentStep"
            :project-progress="selectedProject.progress"
            :has-scenario="hasConfiguredScenario(selectedProject.scenario)"
            :has-plots="plots.length > 0"
            @request-analysis="analysisDialog = true"
            @change-step="handleStepChange"
          />
        </div>
      </div>
      <div v-if="!selectedProject" class="h-[calc(100vh-3.5rem)] w-full overflow-hidden">
        <DroneHomeUpload @project-created="onProjectCreated" />
      </div>
    </SidebarInset>
  </SidebarProvider>
  <Dialog v-model:open="analysisDialog">
    <DialogContent class="sm:max-w-md">
      <DialogHeader>
        <DialogTitle>確認全田分析範圍</DialogTitle>
        <DialogDescription>將依試驗情境比較 {{ plots.length }} 個小區，並整理巡田警示。只有選擇 AI 深入分析時，才會將該區裁圖送至模型。</DialogDescription>
      </DialogHeader>
      <div class="flex flex-wrap gap-2">
        <Badge v-for="id in analysisIds" :key="id" variant="secondary">{{ id }}</Badge>
        <p v-if="!analysisIds.length" class="text-sm text-destructive">指標尚未載入，請重新整理。</p>
      </div>
      <div class="flex justify-end gap-2">
        <Button variant="outline" @click="analysisDialog = false">返回</Button>
        <Button :disabled="!analysisIds.length || isSaving" @click="startAnalysis">確認指標並分析</Button>
      </div>
    </DialogContent>
  </Dialog>
  <!-- 懸浮 Persona AI 代理人組件 (手動全流程測試暫時停用) -->
  <!--
  <FloatingPersona
    :project-id="selectedProject?.id"
    :project-name="selectedProject?.name"
    :selected-formula="selectedFormula"
    :project-progress="selectedProject?.progress"
    :has-plots="plots.length > 0"
    :is-home="!selectedProject"
    :current-step="currentStep"
  />
  -->
</template>
