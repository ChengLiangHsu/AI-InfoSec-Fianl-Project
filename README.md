# 田間無人機影像智慧決策

## 自動框選小區

步驟 3 在右側工具列點選綠色掃描圖示「自動框選小區」。系統掃描整張正射圖，每株建議一個框，略過中心已落在既有小區內的植株。框的尺寸和角度取自已有標註的中位數，沒有標註時依株距估算。使用手動畫框或網格時，請先結束該次繪製。

- 綠色實線會加入，黃色虛線待確認，灰色虛線已排除。點框即可切換，拖曳可移動單框，右側滑桿可統一調整尺寸與角度。
- 按「確認新增」才會接續編號、設為對照組（CK）並自動儲存。按「取消」或 Esc 可捨棄預覽。若標籤太密，放大或選取單區即可檢視。
- [掃描介面](src/controllers/task.py) `POST /api/task/detect-plots/{task_id}` 接收 `existing` 正規化多邊形陣列，回傳分析圖尺寸、框寬高及角度、各株中心與確認狀態。[單株辨識](src/utility/plant_detection.py)採用色度正規化的超綠指數、局部亮度差、[OpenCV 分水嶺](https://docs.opencv.org/4.x/d2/dbd/tutorial_distance_transform.html)與鄰株間距。全程在專案伺服器運算，不呼叫外部模型。
- 適合株間可見裸土的田區。相連樹冠、雜草、周邊林木及低解析度影像可能漏框或誤框。[樣圖](docs/experiments/patrol-field.png)中央六列的[回歸測試](tests/test_plant_detection.py)使用目視估計的 54 個中心，容許 18 像素偏差，每株至多配對一次。該區曾用於調校，結果不能代表全田或其他作物的辨識率。

## AI 主動巡田

[期末簡報](docs/proposal/田間無人機影像智慧決策系統_期末報告_ver6.pptx) · [中文示範影片](docs/proposal/田間無人機影像智慧決策系統_操作示範_ver5.mp4) · [實測與限制](docs/experiments/patrol.md) · [巡田設計](DESIGN.md#patrol)

步驟 3 點選「下一步：光譜分析」，核對試驗情境指定的指標，再按「確認指標並分析」。步驟 4 中欄會把同一小區的警示合併，點選「開始複查」即可定位 RGB 原圖。排序依警示項數，不能用來判定病害嚴重度。

- 展開卡片核對數值與原因。點選「AI 深入分析」才會把該區遮罩裁圖和觸發警示的統計值送至所設定的外部模型，使用一次專案 AI 請求額度。模型判讀仍需人工核對。
- 選「已查看」或「列入現勘」後自動移到下一區。展開已處理的卡片可撤銷。複查狀態只在當次工作區保留，離開或重算前請複製現勘清單。
- 收起摘要即可使用原本的光譜問答。沒有模型金鑰時，仍可使用清單、地圖及手動複查。

### 本機示範

在根目錄執行下列命令，開啟 [AgriVision 示範田](http://127.0.0.1:8765)，從左側專案列表選取示範田。使用內附[正射圖](docs/experiments/patrol-field.png)和[標準網格](docs/experiments/patrol-plots.json)，無須啟動 NodeODM。

```sh
uv sync
npm --prefix frontend ci
npm --prefix frontend run build
uv run python -m scripts.patrol_demo
```

示範程式使用獨立暫存資料庫，停止後清除。執行 `uv run python -m scripts.patrol_demo --vari-only` 可改用單一 VARI 指標。示範的模型連線仍讀取本機設定，會實際使用模型額度。詳見[示範入口](scripts/patrol_demo.py)。

> 🌐 **線上系統體驗入口**：[https://5114050012.duckdns.org](https://5114050012.duckdns.org)  
> 📐 **完整系統設計規格書**：[DESIGN.md](DESIGN.md) ｜ 🧪 **可重現量化實驗報告**：[docs/experiments/README.md](docs/experiments/README.md)

![DEMO 主畫面](docs/assets/demo.png)

![專題總覽圖表](docs/assets/project-overview.png)

## 快速安裝與執行 (Installation & How to Run)

### 系統需求
- Python 3.13+ 與 [uv](https://docs.astral.sh/uv/)
- Node.js 20+ 與 npm
- Docker & Docker Compose（用於啟動本地 NodeODM 拼接服務）

### 本機啟動
```bash
# 1. 設定環境變數（填入 GEMINI_API_KEY）
cp .env.example .env

# 2. 安裝後端套件並啟動 FastAPI (Port 8000)
uv sync
uv run uvicorn src.main:app --reload --port 8000

# 3. 另開終端機啟動 Vue 3 前端 (Vite 自動代理 /api 至 8000)
cd frontend
npm install
npm run dev
```

### 測試與實驗重現
```bash
# 執行後端 68 項單元與資安攻防測試
uv run pytest

# 執行前端單元測試與正式建置
npm --prefix frontend test
npm --prefix frontend run build

# 重現真實空拍資料集量化實驗（輸出 docs/experiments/results.json 與 README.md）
uv run python scripts/run_experiments.py
```

## 核心功能亮點

- **四步驟田間試驗工作流**：① 航拍正射拼接（NodeODM + SSE 即時進度）→ ② AI 逐題訪談情境規劃與純 RGB 指標推薦 → ③ 白牌自動偵測、最高 50×50 雙線性網格與多選批次標註 → ④ 三欄可調整光譜分析（唯讀 AI 顧問＋農業統計圖表＋正射／光譜疊加圖）。
- **完整農業試驗統計與異常小區偵測**：步驟 4 內建處理組均值、標準差（SD）、變異係數（CV%）、單因子 **ANOVA**、**Fisher's Protected LSD 顯著性字母（`a / b / ab`）**，提供長條圖（±SD＋散點）與箱型圖切換及放大彈窗；依重複數自適應偵測離群小區（$n \ge 4$ 採 $1.5 \times \text{IQR}$；$n = 3$ 採 $\text{CV}\% > 15\%$），點擊即可一鍵定位右側地圖排查，絕不自動刪除數據。
- **AI + InfoSec 縱深防護**：整合無狀態 CSRF / Origin 驗證、標準 HTTP 安全標頭、圖片 Magic Bytes＋Pillow 結構防偽與 150MP 解壓炸彈上限、跨平台路徑穿越清理、目錄防逃逸，以及前置 **Prompt Injection 攔截護欄**（實測攻擊攔截率 100%、合法農藝提問誤判率 0%）。

## 影像下載

進入專案後，點選頁首「下載影像」，選擇原始正射圖或 RGB 光譜演算法，以及 TIFF、JPG 或 PDF 格式。下載面板獨立於四步驟導覽，不切換主畫布、不變更小區或情境設定；收起面板後下載繼續，可照常操作步驟條。切換專案或回到首頁會取消尚未完成的下載。拼接完成後即可下載，不要求先建立小區。

- 正射 TIFF 直接下載 NodeODM 原始檔案，保留原始像素與地理資訊；只有 PNG 快取的舊專案會重新取得原始 TIFF，來源無法取得時顯示錯誤，不會將 PNG 假裝為原始 GeoTIFF。
- 光譜圖支援 NDYI、VARI、MPRI、EXG、GLI，與主畫布使用相同著色運算；TIFF 保留透明度並複製來源地理定位標籤，內容為著色影像而非原始浮點指數矩陣。
- JPG／PDF 使用完整尺寸影像，透明區域填白；PDF 為維持長寬比例的單頁影像文件。匯出不含小區邊框、畫布工具或地理定位資訊。格式編碼使用 [Pillow](https://pillow.readthedocs.io/en/stable/handbook/image-file-formats.html)，無新增正式環境套件。
- 下載端點：`GET /api/task/odm-task-export/{task_id}?formula=rgb&format=tiff`；`formula` 可改為支援的演算法，`format` 接受 `tiff`、`jpg`、`pdf`。以 [FastAPI FileResponse](https://fastapi.tiangolo.com/advanced/custom-response/#fileresponse) 傳送具檔名的附件。
- 面板採用 [Reka UI 非模態 Dialog](https://reka-ui.com/docs/components/dialog)，開關與下載狀態獨立於步驟條；影像轉換在背景執行緒進行，同一成果的並行請求共用快取鎖，完成寫入後才公開檔案。

驗證：根目錄執行 `uv run pytest`，前端目錄執行 `npm test` 與 `npm run build`。測試涵蓋全部影像／格式組合、原始 TIFF 位元組與地理標籤、PDF 內容與比例、取消／重試，以及主流程與未儲存小區保護。[pytest](https://docs.pytest.org/)、[Vitest](https://vitest.dev/guide/)、[Vue Test Utils](https://test-utils.vuejs.org/)

## 框選區域數值比較

在步驟 3 或步驟 4 點選已框選的小區，左上角會顯示原始輸入影像的平均 RGB，以及 5 項純 RGB 演算法（NDYI、VARI、MPRI、EXG、GLI）的平均指數與熱圖著色後平均 RGB。點選面板內的演算法名稱即可切換影像；移動小區或調整頂點後自動重新計算，不需要先儲存。面板可收合，多選時可在下拉選單選擇要查看的小區。

- 統計取自完整解析度正射影像，以像素中心是否位於多邊形內判定，排除完全透明像素；不納入框線、標籤或畫面縮放效果。RGB 採各通道算術平均，保留兩位小數，範圍為 0–255。[Pillow 影像裁切](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.Image.crop)、[NumPy 平均值](https://numpy.org/doc/stable/reference/generated/numpy.mean.html)
- **原圖 RGB 與演算法著色 RGB 來源區別**：表格中「原圖 RGB」列為框內原始輸入影像之真實 R/G/B 平均；各演算法列之「著色 R / G / B」則為套用 256 階紅（`[255,0,0]`）→ 黃（`[255,255,0]`）→ 綠（`[0,255,0]`）假色階後之輸出影像 RGB 平均。因該假色階不含藍色，所有演算法列之著色平均 B 通道固定為 `0.00` 屬預期現象，並非輸入影像遺失藍色通道。
- **純 RGB 植生／色彩指標公式與限制**（皆以歸一化至 `0~1` 之純 RGB 三通道計算，不依賴 NIR 或 531nm/570nm 窄波段）：
  - `NDYI`：`(G - B) / (G + B)`（歸一化黃度指數，易受色溫與白平衡影響）
  - `VARI`：`(G - R) / (G + R - B)`（可見光大氣阻抗指數，高覆蓋度易飽和）
  - `MPRI`：`(G - R) / (G + R)`（**RGB 替代公式**，數學上等同 NGRDI，並非 531nm/570nm 窄波段之原始光化學反射指數 PRI）
  - `EXG`：`(2 * G) - (R + B)`（超綠指數，直接以 `0~1` RGB 計算而非色度歸一化 `2g - r - b`）
  - `GLI`：`((G * 2) - R - B) / ((G * 2) + R + B)`（綠葉指數，僅反映可見光綠度比例）
- 平均指數先對每個像素套用純 RGB 公式，再平均有限值，不先平均 RGB，也不截斷指數；無效指數排除，沒有有效值時顯示「無有效值」。[NumPy 有限值判定](https://numpy.org/doc/stable/reference/generated/numpy.isfinite.html)
- `POST /api/task/region-statistics/{task_id}` 接受 `{"points": [[0,0],[1,0],[1,1],[0,1]]}` 格式的正規化座標，回傳有效像素數、原圖平均 RGB 與各演算法統計，不寫入小區資料。[FastAPI 請求內容](https://fastapi.tiangolo.com/tutorial/body/)

## 人工智慧與資訊安全期末專題提案

> **專案期程**：2026 年 9 月 7 日 至 12 月 21 日  
> **核心定位**：以高解析度正射影像（地面取樣距離 [GSD](https://en.wikipedia.org/wiki/Ground_sample_distance) < 1 cm/px）為核心輸入，結合植保領域知識與確定性分析工具，由 AI Agent 評估田間試驗藥效並產出具可追溯證據之報告草稿。

### 章節目錄

| 編號 | 章節名稱 | 內容摘要 |
| :---: | :--- | :--- |
| 01 | [摘要 (Abstract)](docs/proposal/01_abstract.md) | 研究動機、產業痛點、解法架構與預期成效 |
| 02 | [緒論 (Introduction)](docs/proposal/02_introduction.md) | 田間試驗背景、現有限制與五大預期貢獻 |
| 03 | [相關文獻 (Related Work)](docs/proposal/03_related_work.md) | 農業多模態 AI / Agent、植生指標與法規文獻整理 |
| 04 | [深度探討 (Deep Research)](docs/proposal/04_deep_research.md) | 核心思維模式、關鍵爭論與技術 Q&A |
| 05 | [系統設計 (Proposed Scheme)](docs/proposal/05_proposed_scheme.md) | 系統架構圖、ReAct 調度流程與演算法虛擬碼 |
| 06 | [參考文獻 (References)](docs/proposal/06_references.md) | 22 篇論文文獻與 TACTRI / EPPO 法規標準 |

---

## 團隊成員分工

| 角色 | 成員 | 負責面向 |
| :--- | :--- | :--- |
| **Domain Lead（農業/植保）** | [@Kuonaiwei1126](https://github.com/Kuonaiwei1126) | 試驗資料與 Ground Truth、領域知識庫、評估指標設計、結果驗證 |
| **AI/System Lead（資訊/系統）** | [@ChengLiangHsu](https://github.com/ChengLiangHsu) | Agent 架構、影像分析工具、Tool 整合、GitHub、DESIGN.md |
