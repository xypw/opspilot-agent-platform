# 售后知识路由与回归验证

最新混合检索数据见[咨询属性优化与逐题对照](attribute-retrieval.md)。下方的纯词片实验与旧版重排消融保留原有口径。

## 接入方式

发布政策时给资料标题加上【订单】【物流】【退款】【退货】【发票】之一，例如「【退款】原路退回时效」。老资料和无前缀资料仍是共享资料。路由按业务域、用户意图选择逻辑库，作用于已发布候选，不能替代用户授权。明显歧义先澄清，多域联合查询和未识别问题保留跨库检索。

在 PostgreSQL 路径中，关键词 GIN 和 pgvector 两路在 LIMIT 之前应用同一范围，词片扩展仅影响关键词搜索。新版本还对部分短问句单独补充向量检索属性词。RRF 融合后使用已配置的 Reranker，未配置、服务不可用或分数无效时保留融合顺序。引用与业务证据继续接受独立检查。输入预算先扣除本轮问题、工具、图片和输出预留，有定向旧记录时为近期历史保留剩余预算的 60%，空余可以共享。抽取摘要需核对来源和原文。超窗和权限拒绝直接停止，暂时性网络异常及指定状态码受重试次数限制。

## 本地复现

在项目根目录激活虚拟环境，仅使用虚构数据。以下命令不调用真实模型。保留轨迹时选一个新目录，工具快照和日志包含问题、工具参数与返回内容。

```powershell
python -X utf8 -m scripts.verify_routing --keep-traces output/evaluation/new-run
python -X utf8 -m trace_evaluation replay output/evaluation/new-run/tools.snapshot.tmp.json output/evaluation/new-run/second.tmp.ndjson --target order-and-refund-policy
```

[机器可读报告](../reports/routing-and-replay.json) 保存数据集 SHA-256、分组结果和逐题命中情况。版本标识按 UTF-8 文本统一换行后计算。更改评测输入需重新录制，原始基线文件保持不变。

| 同集对照（120 条） | 首条选错库 | 无候选 | 前三条未命中目标片段 |
|---|---:|---:|---:|
| 不路由 | 20 | 4 | 25 |
| 仅加路由 | 0 | 4 | 18 |
| 路由和词片扩展 | 0 | 0 | 0 |

固定 30 个文档，每个 4 条合成问法，沿用相同关键词打分。首条选错库不含空结果，三列分母均为 120。该开发集参与了路由与扩词调试，不能据此推断线上效果或重排收益。

- 证据门禁直接回放冻结的问题和候选正文。目标组 30 条、存量组 99 条须全部符合标签，失败按意图、方向和原因归组。存量前两组共 47 条，用旧版与现行规则复核误放行。统计按数据集记录行计数，跨组相同文本并未合并。
- 另有 8 个隔离 Agent 任务。capture 录制决策、工具输入与结果，replay 核对消息指纹、调用顺序和参数后返回快照，重新执行图和本地草稿逻辑。NDJSON 按 trace_id 与 seq 还原路由、工具、评审及终态。断言覆盖工具顺序、引用、工单写入尝试和非预期退货申请。失败允许多个标签，同类标签合并用例 ID。修改后的目标任务与其他任务均须通过。
- 若另行开启 `--allow-model-judge`，配置的模型会收到虚构问题、工具轨迹和答复，按正确性、证据充分性、引用质量分别输出布尔值。无效结果或否决均阻止通过。已录制的评审结果随快照保存。回放会核对评审输入指纹并沿用原判，只有显式开启该参数才重新评审。
- 真实数据库测试在本机和 CI 的 pgvector 服务上运行，使用独立随机 schema 和固定向量。只在本地专用测试库设置 RUN_POSTGRES_INTEGRATION=true 后运行 `python -m unittest tests.test_postgres_hybrid_integration`。

## 本机推理与重排对照

本地模式读取 LOCAL_RERANKER_PATH 目录中的 tokenizer.json 和 flashrank-MultiBERT-L12_Q.onnx，默认目录为 .models/flashrank/ms-marco-MultiBERT-L-12。Docker Compose 将本机模型目录以只读方式挂入服务。向量检索复用 MEMORY_EMBEDDING_PATH 下的 BGE 权重。缺少重排资源时保留融合排名，不切换到云端。

- 本机启用真实重排对照时执行 `python -X utf8 -m scripts.compare_local_reranker`。120 条合成问法分别比较相同候选的 RRF 和模型精排，输出命中数、Recall@3、MRR@3 和模型哈希。实验脚本遇到模型错误直接失败。
- 使用本机模型录制前，设置 AFTERSALES_MODEL_PROVIDER=ollama、OLLAMA_BASE_URL=http://127.0.0.1:11434 和 QWEN_TOKENIZER_PATH 指向本机分词器。给 trace_evaluation 的 capture 命令增加 `--capture-local` 才会请求真实决策，另加 `--allow-model-judge` 才会请求模型评审。这两个开关相互独立。离线回放省略两者。快照格式变化后需另选新路径重新录制。
- 捕获时只使用虚构测试用例，不录制用户聊天数据。评测工具运行在隔离图内，不能提交退货。repair_items 按规则把相同环节的失败合并为待排查项。它标明需要复查的环节，根因仍需对照具体轨迹确认。

## 旧版重排对照如何核验

在仓库根目录运行 `python -m scripts.check_retrieval_report`，使用标准库独立读取 [120 个问题和目标文档](../evaluation_data/routing_fixtures.tsv)，核对候选集合、逐行顺序、分差和汇总。每题一个标注目标，Recall@3 等于前三条含该目标的题数除以全部题数，空结果也计入分母。MRR@3 对落在前三位的目标分别计 1、1/2、1/3 分，其余计 0 分后取平均。

| 同一批 120 题 | 首条命中 | 前三命中 | MRR@3 |
|---|---:|---:|---:|
| pgvector 与 GIN 双路召回，RRF 融合 | 95 | 108 | 0.8431 |
| 直接按修正词表后的模型分数排序 | 90 | 106 | 0.8125 |
| 两个最高分差至少 0.50 时才提升首位，其余保留 RRF 顺序 | 97 | 108 | 0.8514 |

[数据库对照](../reports/postgres-rerank-comparison.json) 与 [内存对照](../reports/local-rerank-comparison.json) 的汇总相同。语义门槛为 0.60，只有 114 题取得候选。先按发布状态和库范围筛选，两路排名融合后，固定同一组候选比较不同排序。上面的纯词片路由实验没有这一步语义过滤，不能混用两个实验的数字。

### 失败样本和取舍

最初加载的 tokenizer.json 只有 30,522 个词元，而模型需要 105,879 个。中文“订单怎么取消”全被转成未知词，导致 [初次内存对照](../reports/local-rerank-original.json) 中首条只命中 55 题。现在使用同一模型目录的 vocab.txt 构建词元映射，按 LF 读行，保留 Unicode 分隔符词元。校验词表长度、特殊词元和中文覆盖后才加载。校验或推理失败保留融合排名。

修正词表后，“退款时间怎么算”等问法仍可能被模型改排到错误条款。为减少低分、近分情况下的不必要换位，采用上述分差策略。0.50 是基于本开发集的工程选择，分值未经概率校准。原始重排与调整后的结果一并保存，不按题目单独设置规则。

### 重新运行推理

使用 Python 3.12 或 3.13 和 requirements.txt。BGE 资源按 `.models/memory-bge/manifest.json` 所需文件准备，来源为 Qdrant/bge-small-zh-v1.5。重排资源为 FlashRank 的 ms-marco-MultiBERT-L-12，包含 config.json、tokenizer.json、vocab.txt 及 flashrank-MultiBERT-L12_Q.onnx。权重和分词文件的 SHA-256 见对照报告末尾。对照不自动下载权重。

`python -X utf8 -m scripts.compare_local_reranker --postgres` 使用 DATABASE_URL 指向的本机 PostgreSQL 测试库，数据库名必须以 _test 结尾，要求支持 vector 扩展并允许创建临时 schema。退出时清理本次独立 schema。去掉 --postgres 即可跑内存版本。两种模式都用真实本地向量与重排模型。

## 哪些环节使用了模型

- [初次录制](../reports/local-trace-initial.ndjson) 中的两道单独政策咨询使用本地 qwen3-vl:4b 选工具和评审，订单加退款时效的联合问题在首次决策处输出截断。扩大输出预算后的单次重试仍截断。
- [联合问题复测](../reports/local-trace-plan.ndjson) 中，程序对单个明确订单按预设规则执行只读查询和政策检索。模型只评审最终答复。订单与资料来自隔离评测环境的虚构数据，不提交真实申请。模型自评不代表独立人工评审。
- `python -X utf8 -m scripts.replay_local_cases` 从首次录制中选前两题、从复测中选联合题，逐条验证决策、输入指纹和评审结果。它重建当时的工具交互，不重新请求模型。
- `python -X utf8 -m scripts.replay_evidence` 为每条标签固定一次检索动作和候选，执行真实工作流中的证据过滤与引用拼装。预期为拒答的样本不能带引用，预期可回答的样本必须逐字匹配证据和页码。目标组 30/30、存量组 99/99，详见 [逐条答案](../reports/evidence-graph-replay.json)。这是证据与引用阶段的回归，不代表 129 次开放式模型问答。
