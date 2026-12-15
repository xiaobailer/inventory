# 部署指南（给任何 Agent / 开发者）：把本系统在你的本地跑起来

> 系统名称：珠宝镶嵌出货对账系统 v1.0 ｜ 位置：`/workspace/inventory/`
> 架构：FastAPI(API) + Streamlit(Web) + PostgreSQL 16，Docker Compose 一键启动，纯本地运行不上云。

## 0. 前置条件

- Docker + Docker Compose v2（`docker compose version` 能执行即可）
- 无需 Python 环境（一切在容器内）；无需外网也行，但首次 build 需要能访问 pypi 镜像
- 端口占用检查：8000、8501、5432 三个端口若被占用，改 `docker-compose.yml` 里映射的宿主端口即可

## 1. 拷贝代码

把整个 `inventory/` 目录拷贝到目标机器任意目录（含 `backend/ frontend/ docker-compose.yml README.md docs/`）。

## 2. 一键启动

```bash
cd inventory
docker compose up -d --build     # 首次构建约 3~5 分钟
```

⚠️ 注意：该命令会前台占用/被某些 agent 判为长驻进程。Agent 执行时请用后台方式（如 background=true），启动后另起命令验证。

## 3. 验证部署成功（依次执行，全部通过才算成功）

```bash
docker compose ps                # 三个容器 Up，inv_db 显示 (healthy)
curl http://localhost:8000/api/health          # 期望 {"status":"ok"}
curl -s -o /dev/null -w '%{http_code}' http://localhost:8501   # 期望 200
```

浏览器打开 http://localhost:8501 → 登录页 → 输入 `admin / 123456` → 应看到左侧功能菜单（件管理/加工回填/出货单与收款/报表导出/主数据与台账）。

## 4. 冒烟测试（可选，10 分钟验证全流程）

```bash
# 1) 建主数据（浏览器操作 或 curl，X-User 为登录名）
curl -X POST http://localhost:8000/api/masters/customers -H 'X-User: admin' \
     -H 'Content-Type: application/json' -d '{"name":"测试客户"}'
curl -X POST http://localhost:8000/api/masters/collaborators -H 'X-User: admin' \
     -H 'Content-Type: application/json' -d '{"name":"测试工厂","type":"factory"}'
# 2) 界面操作：userA 登录 → 件管理 → 下单创建件（客户供主石+自购副石）
# 3) userB 登录 → 加工回填 → 录工厂费用/总重/金重 → 确认重量差值提醒
# 4) userB → 勾选件生成出货单 → 部分收款 → 完结
# 5) 报表导出 → 下载月结 Excel 与客户出货单 Excel，打开验证
```

## 5. 源码地图（要看源码从这里读）

| 文件 | 内容 | 阅读顺序 |
|---|---|---|
| `docker-compose.yml` | 3 服务编排、数据卷、健康检查 | 1 |
| `backend/app/models.py` | 全部数据库表（件/主石/副石/出货单/台账…） | 2 |
| `backend/app/calc.py` | ★ 核心计算引擎：成本/应收/利润、ct↔g 换算、三重校验（改业务规则只改这里） | 3 |
| `backend/app/main.py` | 全部 REST API + Excel 导出（月结三 Sheet / 客户出货单嵌图片） | 4 |
| `backend/app/database.py` | DB 连接与上传目录配置 | 5 |
| `frontend/app.py` | Streamlit 全部页面（登录/件管理/回填/出货/报表/主数据） | 6 |
| `backend/requirements.txt` `frontend/requirements.txt` | 依赖清单（pip 清华源已配在 Dockerfile） | — |
| `docs/MAINTENANCE.md` | 维护文档：计算口径/已知坑/Pending/版本历史 | 改代码前必读 |

API 交互式文档：启动后访问 http://localhost:8000/docs

## 6. 关键配置（按需改）

| 想改什么 | 位置 |
|---|---|
| 数据库密码 | `docker-compose.yml` environment + `backend/app/database.py` 默认值 |
| 端口 | `docker-compose.yml` ports 映射 |
| 图片上限(默认3) | `backend/app/main.py` → `MAX_IMAGES_PER_ITEM` |
| 重量容差(默认±0.05g) | `backend/app/calc.py` → `WEIGHT_TOLERANCE_G` |
| 损耗系数区间(1.13~1.18) | `backend/app/calc.py` → `LOSS_MIN/LOSS_MAX` |
| 预置账号/密码 | `backend/app/main.py` → `seed()`（改后需删库重建或改 users 表） |

## 7. 数据与备份

- 数据全在 Docker 卷 `pgdata` 和 `uploads`；`docker compose down` **不丢数据**；`down -v` 会清空
- 备份：`docker exec inv_db pg_dump -U inv inventory > backup.sql`
- 恢复：`cat backup.sql | docker exec -i inv_db psql -U inv inventory`
- 图片备份：`docker run --rm -v inventory_uploads:/data -v $(pwd):/out alpine tar czf /out/uploads.tgz /data`

## 8. 常见问题

| 现象 | 处理 |
|---|---|
| build 时 pip 拉包失败 | 确认 Dockerfile 有 `ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple` |
| 5432 被占 | 改映射为 `"15432:5432"` |
| 改了代码没生效 | 必须 `docker compose build <服务> && docker compose up -d <服务>`，restart 无效 |
| API 全部 401 | 请求需带 Header `X-User: <username>`（登录接口除外） |
| 前端报 `too many values to unpack` 已修复于 v1.0 | 若复现检查 `st.columns(N)` 与解包变量数是否一致 |

更多历史坑与 Pending 项见 `docs/MAINTENANCE.md`。
