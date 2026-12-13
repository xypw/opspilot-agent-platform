# 2026-10-28 账号功能提交前审查

本次范围：注册与管理员用户管理、门户至 Java 身份验证、等待期间输入草稿，以及对应迁移、文档和回归。Java 故障排查与补丁验证助手 未修改。

## 审查发现与处理

1. **延迟登录可能重新创建已撤销会话。** 登录读取账号并校验密码后，管理员可能先禁用并删除会话，随后旧登录才写入会话。虽然禁用期间会话不可用，再启用却可能使该旧会话恢复。创建会话现改为在同一事务锁定账号并确认启用；与禁用使用相同账号行锁串行化。新增真实 PostgreSQL 回归验证禁用后旧登录不能落会话，再启用也不能恢复旧凭据。
2. **管理员回填仅按用户名决定。** 升级脚本现同时要求用户名为约定的 `ys10087`、业务身份为 `U-admin`，且该身份存在于本机服务端配置；普通注册的同名账号不能借维护脚本升级为管理员。校验失败整次迁移回滚。
3. **账号数据库测试默认跳过，CI 没有单独运行。** 工作流新增临时 PostgreSQL 16 服务，并显式启用门户与注册事务测试；测试使用随机 schema 并清理自身数据。离线回归仍关闭集成开关，不调用模型。
4. **README 仍说没有开放注册。** 已同步实际能力及尚未提供的邮箱验证、找回密码等边界。

Java 新增签名身份回归：有效签名仍需受控服务凭据，载荷篡改、过期、未来签发、过长有效期、错误 audience/issuer 和非数字期限均拒绝；每次请求重新核对启用状态。

## 本机验证

- Python 全量：691 项，657 通过、34 项集成默认跳过，0 失败。
- Node 页面：33/33 通过。
- Java 定向：`PortalIdentityTest,AuthenticationApiTest`，7/7 通过；Maven 使用本机缓存离线执行。
- `git diff --check` 通过。待发布文件与本机 `.env` 的长凭据值对照未发现匹配；个人密码、`.env`、截图、模型、构建产物与简历不纳入提交。
- 初次定向命令误写了不存在的 `tests.test_auth`，产生测试发现错误；改用全量测试发现后全部通过，未据此修改生产代码。

复现 Python 和 Node 命令见 README。CI 另运行：

```sh
RUN_PORTAL_POSTGRES_INTEGRATION=1 python -X utf8 -m unittest \
  tests.test_portal_postgres_integration tests.test_portal_registration
```

需提供专用测试数据库 `DATABASE_URL`；不得对生产数据运行集成测试。每项使用随机 schema，连接限制在本机地址；工作流 PostgreSQL 口令仅为一次性 CI 测试容器配置。

## 部署与证据边界

本轮检查时 Docker 引擎不可连接，因此未重启 Docker、未重新构建/部署，也未重跑本机 HTTP/PG 验收。此前 24 项部署检查保留在 [原报告](accounts-deployment-20261028.json)，不能当作本次两处补丁已部署的证明。本轮无本地或云端模型调用，未更新模型效果指标。

GitHub Actions 将在推送后执行；最终状态与原始日志以该提交的 Actions 记录为准。本报告只描述本机结果和 CI 配置，不预先宣称远端通过。注册无邮箱/手机验证与密码找回，草稿刷新后不保留，仍属于本机演示系统。

## 用户批准后的部署补充

- 代码提交 `71dfba070fbb11c1a14bbaa612d032030e20ac44` 已推送；[GitHub Actions 40682062295](https://github.com/xypw/ecommerce-after-sales-assistant/actions/runs/40682062295) 的 Python/Node、真实PG账号事务、Java 和固定模拟任务回归均成功。
- 用户随后批准本机部署。启动 Docker Desktop 一次后引擎正常；复用原 PG/Redis 数据卷，增量构建 API 与 Java 镜像；Java 打包复用已通过测试的类文件和本机 Maven 缓存，不下载依赖。
- 应用005及身份回填成功，API、Java、PostgreSQL、Redis 四容器均健康，端口仅绑定127.0.0.1。原应用镜像保留为 `aftersales-api:before-review-20261028-1956` 和 `aftersales-business-service:before-review-20261028-1956`。
- 本机门户/注册测试显式启用PG后27项通过（含4项离线API边界、23项真实PG测试）。新的真实HTTP跨服务验收24项通过，见[本轮逐项报告](accounts-deployment-20261028-review.json)，临时测试账号和订单已清理。
- 额外HTTP检查：健康与门户页面200，匿名管理员列表及订单查询401。已逐文件核对容器中的账号/会话代码、迁移脚本、门户JS与本地源码哈希一致。
- 本轮模型调用0次，原用户密码、历史和业务数据保留。入口为 `http://127.0.0.1:8011/demo`。
