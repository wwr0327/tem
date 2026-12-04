# 序图 · Task Decomposition System

这是项目 B 的独立工作区。B 通过只读 HTTP 接口同步 idea2req 的已审批规格，调用配置的模型生成三级 WBS，并将任务树、依赖图、追溯矩阵和详细 Markdown 绑定到同一份 TaskPlan。前端使用 React、TypeScript 和 React Flow，后端使用 FastAPI 和 SQLAlchemy。

## 本机工作区

当前工作区的本地配置使用用户指定的 idea2req 导出目录和模型环境文件。模型密钥只在后端进程读取。本地地址如下。

| 服务 | 地址 | 用途 |
| --- | --- | --- |
| 任务分解中心 | http://127.0.0.1:5174 | 项目 B 的网站 |
| 后端接口文档 | http://127.0.0.1:8010/docs | 项目 B 的 OpenAPI |
| 只读来源服务 | http://127.0.0.1:8766/api/integration/projects | 项目 A 的导出项目清单 |
| idea2req 原网站 | http://127.0.0.1:8765 | 在来源系统运行和审批需求 |

本机已经安装依赖。服务停止后，在本项目根目录运行以下命令即可启动 B 和只读网关。按 Ctrl+C 可停止这组服务。

```sh
python3.12 dev.py --with-source
```

单独运行 B 可用 `python3.12 dev.py`。来源网站按 idea2req 自身的方式启动，例如在其目录运行 `.venv/bin/python main.py serve --port 8765`。已同步的规格、计划和文档保存在 B 的数据库中，来源离线时仍可查看。

## 新环境安装

需要 Python 3.12 和 Node.js 22.12 或以上。下列命令从项目根目录执行，首次安装时从模板创建本地配置。已有配置的工作区可跳过复制步骤。

```sh
cp -n .env.example .env
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
python3.12 dev.py
```

在 Windows 中使用 `py -3.12` 和 `backend\.venv\Scripts\python.exe`。前端代理将同源的 `/api` 转发至后端。需要分开启动服务时可使用以下命令，各占一个终端。

```sh
backend/.venv/bin/python -m uvicorn app.main:app --app-dir backend --port 8010
npm --prefix frontend run dev
backend/.venv/bin/python -m uvicorn source_gateway.main:app --env-file .env --port 8766
```

## 配置来源与模型

- 在来源机器上把 `IDEA2REQ_OUTPUTS` 指向 idea2req 的 `outputs`。只读网关使用 Run.json 与版本化规格，核对运行类型、版本、冻结状态及审批编号。网关只需读权限。B 的后端只访问网关 HTTP 地址。
- 使用 `SOURCE_BASE_URL` 预置来源，或在“需求项目连接”添加地址、Token 和接口路径。设置 `SOURCE_API_TOKEN` 时，来源网关和 B 的预置连接使用同一值。网页手工添加的 Token 在数据库中加密保存。
- 配置 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`。基地址须包含供应商约定的路径前缀，后端会追加 `/chat/completions`。本机可用 `LLM_ENV_FILE` 引用 SE-Workflow 的 `.env`，也兼容使用 `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` 的 idea2req 环境文件。按模型能力设置输出上限和 `LLM_JSON_MODE`。修改环境后重启后端。
- 生产环境通过 HTTPS 反向代理和组织身份验证保护工作区，并设置 `APP_ENV=production` 和 `SOURCE_ALLOWED_ORIGINS`。本地启动器及 Compose 发布的端口默认仅绑定回环地址。审核记录中的操作人由操作者填写。
- 默认数据库为 `storage/workspace.db`。可用 `DATABASE_URL` 指向 PostgreSQL。备份数据库时同时备份 `storage/connection.key`，或自行保存 `CONNECTION_ENCRYPTION_KEY`。

## 使用顺序

1. 在 idea2req 的真实模型流程中完成需求审批并导出。打开 B 的“需求项目连接”，测试 API 并读取项目列表。
2. 选择项目和已审批版本，点击“同步需求”。检查文件名、版本、审批状态、同步时间和 SHA-256。选“使用此规格”进入总览。
3. 点击“生成任务计划”。模型先按 SE-Workflow v5.1 的阶段一规则拆分已审批规格，再把任务组织为三级 WBS、关联来源编号并分批细化。分解时建议的角色和优先级进入任务详情，预估人天按每天 8 人时换算。计划和初版 TaskPlan.md 同一事务提交。覆盖率、任务完整度和阻塞审核的问题显示在总览。
4. 在 WBS 中搜索任务，在依赖图定位关键路径，在追溯矩阵核对原始验收标准。点击任务打开完整详情。编辑任务或计划后填写原因，保存为新版本。
5. 校验通过后填写审核意见，审核通过的版本可发布。退回的版本通过“编辑为新版本”继续修改。打开“任务文档”，选择计划版本及文档修订号，预览或下载 Markdown。

## Docker Compose

先准备根目录 `.env`，填写 `POSTGRES_PASSWORD` 及 `LLM_*` 的实际值。容器里的回环地址指向该容器。连接独立部署的源服务时，把 `COMPOSE_SOURCE_BASE_URL` 设为容器可访问的来源地址，或从网页添加。

```sh
docker compose up --build -d
```

如需同时启动来源网关，将 `IDEA2REQ_OUTPUTS` 设为宿主机的绝对导出路径，设 `COMPOSE_SOURCE_BASE_URL=http://source-gateway:8766`，然后运行 `docker compose --profile idea2req up --build -d`。导出目录仅以只读方式挂载进网关。数据库和连接密钥使用独立命名卷。容器部署使用 PostgreSQL，访问端口与本机启动方式相同，切换前请关闭占用这些端口的服务。

## 验证

```sh
PYTHONPATH=backend:. backend/.venv/bin/python -m unittest discover -s backend/tests -v
npm --prefix frontend run build
```

自动化测试使用临时数据库以及隔离的来源、模型 HTTP 响应。覆盖只读接入、审批拦截、同版本变化、模型错误、并发版本分配、审核发布、离线读取及历史文档一致性。

本机联调时，idea2req 的四个运行中有三个真实模型运行尚无需求规格，一个模拟运行有待审批 V1 草稿。网站和 API 已读取项目及版本，最新和指定版本的草稿同步均返回 HTTP 409。正式库没有导入测试计划。首份真实业务计划需要来源端先导出已审批的真实规格。

[API 协议](docs/API.md) · [架构与来源适配](docs/ARCHITECTURE.md) · [TaskPlan 与文档格式](docs/TASK_PLAN_FORMAT.md)
