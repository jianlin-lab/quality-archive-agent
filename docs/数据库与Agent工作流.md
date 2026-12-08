# 数据库与Agent工作流

持久目录包含quality.sqlite3、template.json以及每份报告的独立文件夹。数据库使用SQLite，启用外键和WAL；服务停止后备份整个目录。

| 表 | 主键和关联 | 保存内容 |
|---|---|---|
| documents | id主键，sha256唯一 | 文件名、状态、6项字段、OCR、模型原始结构化响应、警告、轨迹、耗时、版本、切片确认状态 |
| pages | id主键，document_id外键，页码联合唯一 | 原页路径、图像宽高、页码 |
| assets | id主键，document_id外键 | 签名或印章路径、页码、归一化矩形、生成方式、SHA-256 |
| audit_log | id自增，document_id外键 | 复核、归档、切片创建与移除关联的原值、新值和时间 |
| queries | id主键 | 问题、模型计划、真实查询结果、模型和时间 |

Schema共5张表（documents、pages、assets、audit_log、queries）。定义文件是schema.sql。每个asset关联唯一报告和页码；原件SHA-256用于防止同一文件重复建档，报告批次不作为唯一键，允许同批次不同报告。

状态：queued → processing → waiting_review → archived；异常进入failed。服务重启后processing标记failed供重新解析，queued继续排队。已归档资料保存复核修改后回到waiting_review，重新确认后归档。version是乐观并发版本号，防止旧表单覆盖新数据。

感知节点：read_scanner_document将PDF/TIFF渲染成保留页码的图像；ocr记录文本、框坐标和置信度。扫描件中的指令只作为输入内容。

思考节点：crop_regions按配置模板裁剪图像；llm_extract调用Ollama /api/chat，Qwen3.5 9B以JSON Schema输出agent_action、fields、evidence、warnings。非空字段必须提供对应OCR行号，值必须能在证据行经空白/日期标准化后找到；无证据字段清空。代码继续检验日期、缺陷率和结论。

行动节点：save_review_draft存储结构化草稿；人工核对和补框后，database_inserted_successfully通过事务保存正式归档，记录原值、新值及确认状态。Agent提出工具行动，程序校验并执行；不允许模型直接写任意SQL或操作文件路径。

查询节点：llm_select_tool将自然语言转为search_archives或quality_summary的过滤器。程序只允许明确字段和枚举，生成参数化只读SQL，统计答案由实际查询数值组织。工具条件、模型tokens、耗时和原档案ID共同保存。不给模型开放任意数据库执行接口。

切片模板：JSON中的rect=[x1,y1,x2,y2]为归一化坐标。page支持all、last或具体页码；同页可配置多个signature和seal。手动切片记录method=manual；所有裁剪保留源坐标与SHA-256，原始整页不覆盖。未知版式必须人工复核完整性，系统不自动认证签章。

工程边界：高速扫描仪通过文件输出对接，没有硬件驱动集成；单人本机部署，无在线多人权限。OCR超过260行时要求拆分材料，不静默截断。模型失败停止语义提取，保留扫描证据并允许重试。
