---
name: after-sales-regression
description: 为电商售后智能助手的 Python FastAPI、LangGraph、RAG 与 Java Spring 业务服务选择、运行并解释回归检查。适用于本仓库完成功能修改或代码审查之后；不用于判断真实模型效果或外部服务可用性。
---

# 电商售后智能助手回归验证

根据本次改动涉及的运行边界选择检查，并准确说明验证结果能够证明什么。

## 选择验证范围

- 只修改一个独立Python模块：先运行对应的 `unittest` 测试模块。
- 修改Python共享入口、图状态、工具契约、存储或RAG：先运行相关测试，再运行Python全量测试。
- 修改Java业务规则、Controller或DTO：运行相关Java测试类；共享服务或契约变化时运行Java全量测试。
- 修改Python与Java之间的契约：两端都运行相关测试。模拟HTTP测试只能证明序列化和错误映射，不能证明真实服务已经连通。
- 只修改文档：执行 `git diff --check`，检查链接、事实描述和意外泄露的敏感信息。没有运行时原因时无需执行应用测试。

## 隔离Python测试环境

在仓库根目录的专用测试终端中使用项目虚拟环境运行。覆盖本地服务配置，避免普通测试继承部署鉴权、数据库、限流和外部重排设置：

```powershell
$env:REDIS_URL=' '
$env:TICKET_REPOSITORY_BACKEND='memory'
$env:ORDER_QUERY_BACKEND='memory'
$env:KNOWLEDGE_STORE_BACKEND='memory'
$env:AFTERSALES_AUTH_REQUIRED='false'
$env:MODEL_RATE_LIMIT_REQUESTS='0'
$env:SILICONFLOW_API_KEY=' '
$env:RUN_REDIS_INTEGRATION='0'
$env:RUN_REDIS_RATE_LIMIT_INTEGRATION='0'
$env:RUN_POSTGRES_INTEGRATION='0'
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
```

需要针对性验证时，把 `discover -s tests` 替换为明确的测试模块，例如
`tests.test_return_reason_flow tests.test_return_draft_client`.

`AFTERSALES_AUTH_REQUIRED=false` 只用于普通离线测试；`tests.test_auth_boundary` 与 `tests.test_review_boundary_regressions` 会显式重新开启鉴权，验证未认证访问和部署禁用工具不能绕过。不要修改生产鉴权默认值来让测试通过。空白重排 Key 用于覆盖本机 `.env`；模型测试必须注入模拟网关或 HTTP 替身，此命令不授权运行真实模型评测脚本。

涉及知识回答时，检查最终答案来自已核验的摘录，且证据裁剪后不能沿用裁剪前的充分性结论；涉及工具时，同时检查提供给模型的工具列表、实际执行与旧检查点恢复入口。

## 验证Java代码

在 `business-service/` 目录运行。优先使用仓库或当前环境已经配置的Maven；只有所需依赖已经存在于本地时才使用离线模式：

```powershell
mvn -B -ntp test
```

针对性验证可使用 `-Dtest=ClassOne,ClassTwo test`。不得把某位开发者电脑上的IDE绝对路径写进仓库文件。

## 分析失败

修改代码前，先阅读最后一个异常和第一个与项目有关的调用栈位置。判断错误属于业务实现、接口契约、环境或依赖，还是测试替身。测试替身出错时应保留正确的生产边界；例如测试重复使用已关闭的HTTP Client时，不应因此修改生产网关。

Mock测试只能证明确定性的控制流程。被跳过的集成测试、模拟模型调用和固定测试数据，不能证明Redis或PostgreSQL真实连通，也不能证明真实模型准确率。

## 完成条件

相关测试通过，并且需要执行的全量测试也通过后结束验证。报告通过、失败和跳过数量，说明尚未验证的外部依赖及重要限制。不得暴露 `.env` 内容；本Skill不执行Git提交。
