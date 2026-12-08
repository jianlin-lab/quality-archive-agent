# 质量档案数字化分析查询智能体


Windows本机质量档案客户端，使用RapidOCR解析扫描件，调用真实的Ollama Qwen3.5 9B大模型提取带行号证据的结构化字段，经人工复核后写入SQLite。签名和印章按模板切片，支持逐页手动补框；原始文件、页面、独立切片、复核历史和查询审计持久保存。

## 准备模型

安装 [Ollama](https://ollama.com/download/windows)，保持本机服务运行，再执行
`ollama pull qwen3.5:9b`。模型由 Ollama 管理，首次下载需要联网。建议使用 64 位 Windows、
Python 3.12 和至少 16 GB 内存。仅试跑合成样例时，可先执行 `ollama pull qwen3.5:2b`，再用 `python app.py --model qwen3.5:2b` 启动。

## 源码运行

推荐Python 3.12 x64，创建独立环境：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

可通过 `python app.py --port 18882 --data-dir .\runtime-data --model qwen3.5:9b --no-browser` 指定端口、数据目录、模型并关闭自动窗口。端口冲突时选择空闲端口，实际地址显示在控制台。仅监听127.0.0.1；模型地址也限制为本机。没有云模型API密钥，没有上传到外部服务的调用。

## 试用合成扫描件

1. 打开控制台打印的工作台地址。等右上角显示“大模型就绪”，再点“导入模拟扫描件”。
2. 等首份样例进入待复核，打开档案，核对批次号、结论和原文行号。三份报告的期望字段见
   [样例答案](samples/expected.json)。
3. 核对签名、印章切片并保存归档，随后从档案内导出 JSON 或 ZIP。
4. 下方测试命令覆盖存储、复核、查询和导出契约，可在没有 Ollama 的环境运行。

样例是合成数据。要为演示单独保存数据，可从仓库根目录加参数 `--data-dir ./.demo-data`。

## 操作手册

1. 扫描仪选“扫描到文件”，输出PDF、TIFF或图片后批量上传。每批最多30份，单份25MB，每份最多30页。每份文件应对应一份报告。没有直接集成TWAIN/WIA或厂商高速扫描仪SDK。
2. 后台顺序执行：扫描页渲染 → OCR → 模板切片 → 大模型提取 → 字段与原文证据校验 → 保存待复核草稿。失败时显示原因，模型服务恢复后点击重新解析；不会以规则结果代替大模型成功。
3. 打开档案，在左侧切换原始页，在右侧核对6个字段和对应OCR行号。低置信度OCR需人工核对。默认切片模板仅适配内置示例。
4. 未知版式或存在遗漏时，在原图上拖框选择区域，选“签名切片”或“印章切片”，点击保存。可保留同页多个签名和印章。错误关联可移除，原文件和物理切片继续保留审计证据。
5. 点击保存复核修改记录原值和新值。归档前必须补齐有效批次、检验员、日期和结论，存在切片，并勾选已逐页核对全部签名印章。这里是人工完整性确认，不是系统对任意版式零遗漏的保证。
6. 在智能查询输入“查询不合格的批次”“统计所有质量档案的合格率”“查询2026年4月28日张三的报告”。大模型生成白名单工具参数，程序用参数化SQL读取档案。结果显示实际过滤条件、工具轨迹和原档案链接。
7. 支持批次、检验员关键词、结论、日期范围和状态。暂不支持缺陷率数值条件、产品型号、跨批次推理或开放域问答；复杂条件会尽量提示未支持，使用前核对界面显示的过滤参数。统计包含已归档与待复核档案，状态可在问题中明确指定。列表最多100条，统计覆盖所有匹配结果。
8. 分析汇总可导出Word、CSV；单档案可导出JSON及完整ZIP包，内含原件、页面、切片、结构化JSON、审计轨迹和Word汇总。档案合格率的分母为已判定合格与不合格的报告份数，不代表产品件数合格率。

## 结构与数据库

- `app.py`：本机HTTP客户端服务、持久队列恢复、导入和导出API。
- `agent.py`：真实Ollama结构化JSON调用，固定工具Schema和调用元数据。
- `core.py`：OCR、页渲染、切片、字段原文检查、复核事务和参数化查询。
- `schema.sql`：5张关系表及索引。文档、页、切片以document_id关联；源文件SHA-256唯一，重复导入返回原档案。
- `prompts/extract.txt` 与 `prompts/query.txt`：系统提示词，明确输入是数据、缺证据不补值、仅可调用允许工具。
- `reports.py`：Word、CSV、JSON和含原件的档案ZIP生成。
- `web/index.html`：中文工作台、复核界面、原页拖框、档案查询、模板配置。
- `samples/`：3份明确标记的合成报告与字段期望结果。
- `tests/`：数据库事务、切片关联、参数化查询和错误输入测试。

完整Schema说明见 `docs/数据库与Agent工作流.md`。本版本是本机单人原型，没有账户权限、多人审签或联网移动端部署。响应式界面可在窄窗口使用，但不申报移动端已上线加分。

## 验证和打包

```powershell
python -m unittest discover -s tests -v
python -m pip install pyinstaller
powershell -NoProfile -ExecutionPolicy Bypass -File build_windows.ps1
```

真实业务报告的识别效果需要用有授权的代表性样本单独验证。签字和印章切片用于原图核对，
系统不鉴定签名或印章的真实性。

官方技术参考：[Ollama chat API](https://docs.ollama.com/api/chat)、[结构化输出](https://docs.ollama.com/capabilities/structured-outputs)、[RapidOCR](https://github.com/RapidAI/RapidOCR)。
