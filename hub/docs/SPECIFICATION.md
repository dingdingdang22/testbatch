# 本地题库管理规范与契约规范手册 (Specification Manual)

- **版本号**：v1.0.0 (2026-10-16)
- **基准路径**：`D:\zy\test2`

---

## 一、文件与目录命名规范

### 1. 学科标准枚举
系统内所有学科名称必须严格使用以下五大规范汉字（禁止使用拼音或自定义别名）：
- `物理`
- `数学`
- `化学`
- `语文`
- `英语`

### 2. 试卷编号规则
- 物理：`P\d{3,4}`（如 `P001`, `P056`）
- 数学：`M\d{3,4}`（如 `M001`, `M520`）
- 化学：`C\d{3,4}`（如 `C001`, `C064`）
- 语文：`CH\d{3,4}`（如 `CH001`, `CH024`）
- 英语：`E\d{3,4}`（如 `E001`, `E036`）

### 3. 试题 JSONL 文件命名
命名格式为：`<学科><年级>_<试卷ID>.jsonl`  
示例：
- `物理9年级_P056.jsonl`
- `数学9年级_M520.jsonl`
- `化学9年级_C064.jsonl`

### 4. 试卷自包含包目录组织
在 `incoming/<学科>/<试卷ID>/` 下必须保持自闭合结构：
```text
incoming/化学/C065/
├── 化学9年级_C065.jsonl       # 试题JSONL文件
├── media/                    # 题干及选项图片（PNG/JPEG/GIF/SVG/WebP，严禁WMF）
│   ├── image1.png
│   └── ...
└── media_sol/                # 解析图片（可选）
    └── ...
```

---

## 二、试题数据契约 (18 列标准结构)

每条试题在 JSONL 中为单行 JSON 对象，必须包含以下 18 个核心字段（严禁遗漏双树映射字段）：

| 字段名 | 类型 | 说明与规范要求 |
|---|---|---|
| `question_id` | `str` | 确定性 SHA256 哈希值（64位 hex 字符串） |
| `subject` | `str` | 学科标准枚举名（物理/数学/化学/语文/英语） |
| `grade` | `str` | 年级标识（如 `9年级`、`高一`） |
| `domain` | `str` | 知识领域大类（如 `物质的化学变化`、`声和光`） |
| `q_type` | `str` | 题型枚举（`single_choice`, `multiple_choice`, `fill_blank`, `short_answer`, `calculation`, `experiment_essay` 等） |
| `difficulty` | `str` | 5档难度（`易`、`较易`、`中`、`较难`、`难`） |
| `content` | `dict` | 题干内容对象，包含 `stem`, `options`, `svg_diagram`, `tables`, `shared_material` 等 |
| `solution` | `dict` | 答案与解析对象，包含 `answer`, `explanation` |
| `topic_ids` | `list[str]` | 知识点ID数组，**必须至少包含一个以 `C_` 开头的原子概念ID** |
| `topic_names` | `list[str]` | 知识点中文短名数组（如 `["光的折射", "凸透镜成像"]`） |
| `ai_quality_score` | `float` | AI 质量评分（默认 `95.0`） |
| `status` | `str` | 试题发布状态（`published` 或 `draft`） |
| `version` | `int` | 版本号（默认 `1`） |
| `created_by` | `str` | 创建者标识（默认 `plugin`） |
| `textbook_node_id` | `str` | A树教材章节节点ID（如 `WY_ENG_G9_U1`、`RJ_PHY_G9_C14_S2`） |
| `chapter_path` | `str` | 教材章节层级路径，**使用双冒号 `::` 分隔**（严禁包含 `>` 或 `＞` 箭头） |
| `mapping_source` | `str` | 映射来源（如 `dual_mapping`, `rule`, `manual`） |
| `mapping_score` | `float` | 映射置信度评分（`0.0 ~ 1.0`） |

---

## 三、媒体资源与 CDN 直链规范

1. **R2 对象存储 Key 规则**：
   `diagrams/<学科slug>_<试卷编号小写>/<question_id>_<原始文件名>`  
   示例：`diagrams/phy9_p056/a1b2c3d4..._image1.png`
2. **CDN 访问域名**：
   统一使用 Cloudflare 加速域名：`https://test.zyddff.top`
3. **入库文本重写规则**：
   入库 Turso 前，试题 JSONL 中的所有相对路径引用必须全面替换为绝对直链：
   - `src="media/xxx.png"` -> `src="https://test.zyddff.top/diagrams/.../xxx.png"`
   - `src="media_sol/xxx.png"` -> `src="https://test.zyddff.top/diagrams/.../xxx.png"`
4. **WMF/EMF 禁入规则**：
   微软专有矢量图格式 `.wmf`、`.emf` 在现代 Web 浏览器中均不可显示。归集时必须使用 GDI 纯路径或 Pillow 光栅化渲染为高保真 PNG，引用的文件名与扩展名一并更新为 `.png`。

---

## 四、生命周期流转与异常处理

1. **待处理状态 (Incoming)**：
   新生成的试卷包放置于 `incoming/<学科>/<试卷ID>/`。
2. **质检通过并入库 (Repository)**：
   质检门禁 100% 通过且批量推送 Turso 成功的试卷包，自动平滑移动至 `repository/<学科>/papers/<试卷ID>/`，并在 `logs/` 生成审计对账摘要。
3. **质检未通过 (Quarantine)**：
   若试卷出现任何质检违规（如空答案、非C_概念、图文不符或图片文件物理丢失），上传程序立即阻断，将该卷移入 `quarantine/<学科>/<试卷ID>_failed/`，并在包内生成 `failure_report.json` 列举全部违规详情，绝不静默放行。
