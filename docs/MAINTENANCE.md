# 珠宝镶嵌出货对账系统 · 维护文档 v1.0

> 更新日期：2026-12-15 ｜ 代码位置：`/workspace/inventory/` ｜ 状态：v1 已上线自测通过
> 本文档供后续维护/迭代使用，改版时请同步更新本文档并在「版本历史」追加记录。

## 1. 技术栈与部署

| 项 | 值 |
|---|---|
| 后端 | FastAPI + SQLAlchemy 2.0 + PostgreSQL 16（容器名 inv_api / inv_db） |
| 前端 | Streamlit（容器名 inv_web） |
| 部署 | `docker compose up -d --build`，本地运行不上云 |
| 端口 | 前端 8501 ｜ API 8000 ｜ PostgreSQL 5432（inv/inv_secret/inventory） |
| 数据卷 | `pgdata`（数据库）｜ `uploads`（图片） |
| pip 源 | Dockerfile 内已配清华源（外网拉包必须） |

**常用运维命令**
```bash
docker compose ps                        # 状态
docker compose build api && docker compose up -d api   # 改后端代码后必须重建镜像（restart 不生效）
docker compose build web && docker compose up -d web   # 改前端同理
docker compose down                      # 停止（不丢数据）；down -v 会清空数据，慎用
docker exec inv_db pg_dump -U inv inventory > backup.sql   # 备份
docker logs inv_api --tail 50            # 看后端报错（排查 500 第一现场）
```

**账号**（密码均 123456）：admin(C 管理员) / userA(跟单人) / userB(生产结算)。角色决定前端菜单可见性（A 只见件管理；B 见回填/出货/报表；C 全部）。

## 2. 代码结构

```
backend/app/
├── database.py   连接、会话、UPLOAD_DIR
├── models.py     全部表（见 §3）
├── calc.py       ★ 计算与校验引擎（金额一律走这里，四位小数 r4()）
└── main.py       FastAPI 全部路由 + 月结/出货单导出
frontend/app.py   Streamlit 全部页面（登录 + 5 个功能页）
```
**约定**：计算逻辑只写进 calc.py，不在 main.py/前端散落算术；金额 Decimal ROUND_HALF_UP 保留 4 位；副石重量内部统一 g 基准（1 ct = 0.2 g，常量 `calc.CT_IN_G`）。

## 3. 核心数据模型

- `users`（角色 A/B/C）、`customers`、`collaborators`（工厂/跟单人，exclude_profit 标记如小何师傅）
- `stone_types`（石类字典）、`fee_items`（展示工费杂项字典，预置 6 项可自定义）
- `items` 件：status(在单/已出货/已完结)、serial_no(空=维修件)、A 阶段字段(净重/损耗系数/金料来源)、B 阶段字段(工厂总费用 factory_fee/总重/金重/金价/主石重)、settled_at + snapshot(完结快照 JSON)
- `main_stones`：source(customer=0 价 / purchased=成本)、采购价+单位、出货价+单位、show_on_bill
- `side_stones`：weight_ct(A 计划) / actual_weight_ct(B 实际，成本与出货价均以 B 为准)、可不挂主石、show_on_bill 仅控制明细展示（始终计价）
- `fee_lines`：展示工费分项 JSON（给客户看，不进成本）
- `item_images`：每件上限 3 张（常量 MAX_IMAGES_PER_ITEM，可配置扩展）
- `gold_ledger`（客户预存金料，只记克重）、`prepay_ledger`（预存钱，delta 可负=抵扣）
- `bills` + `bill_items` + `payments`：出货单（bill_name=`日期-客户-当日批次`，如 11-19-沈总-01；global_code 全局唯一；type unpaid/payable）
- `expenses`：月度支出（工资/店面/工费支出/其他），不建人员档案

## 4. 计算口径（calc.py）

```
件成本   = Σ自购主石成本 + Σ自购副石成本(B确认重量×采购单价) + 工厂总费用 + 金值(仅我方供金)
应收     = 金值(我方金,必展示) + 每颗石出货价(客户供石=0) + 展示工费分项合计
利润     = 应收 − 成本
```
- 校验：损耗系数 1.13~1.18 越界→警告可确认接受（不阻断）；副石重量差值=总重−金重−主石重 vs 副石记录合计(g)，容差 ±0.05g，超差提醒（负=补石/正=退石方向）需 B 确认；出货价<采购价仅提醒不阻断
- 出货单生成时自动用预存余额抵扣：全额抵扣=未收单，不足/无=应付单（抵扣写 prepay_ledger 负流水）
- 完结条件：未收单可直接完结；应付单需收满 → 勾选完结 → 件冻结快照、状态已完结

## 5. API 速览（详情见 /docs）

- `POST /api/login`（Header `X-User: <username>` 做后续鉴权）
- `GET/POST/PUT /api/items`、`PUT /api/items/{id}/bstage`（B 回填，含 weight_check 联动）、`POST /api/items/{id}/image`
- `GET/POST /api/bills`、`POST /api/bills/{id}/pay`、`POST /api/bills/{id}/complete`
- `POST /api/ledger/prepay|gold`、`GET /api/ledger/{customer_id}`
- `POST /api/expenses`、`POST /api/users`、`POST /api/masters/{kind}`
- `GET /api/export/monthly.xlsx?month=`、`GET /api/export/bill.xlsx?bid=`
- 主数据接口已做幂等（重复添加返回 exists=True 不报错）

## 6. 已知坑（改代码前必读）

1. FastAPI 鉴权参数必须写 `x_user: str | None = Header(alias="X-User")`，否则会被当查询参数，永远 401。
2. SideStone 的 Pydantic schema 继承自 MainStoneIn（含 weight_g），构造 ORM 时必须 `model_dump(exclude={"weight_g"})`。
3. 改任何代码都要 `docker compose build <service>` 重建，`restart` 不会加载新代码。
4. 导出文件名含中文必须 URL 编码放 `filename*=UTF-8''...`，否则 latin-1 编码 500。
5. sqlalchemy 的 `.where()` 挂在 select() 上，不能挂在 func.sum()/coalesce() 内层；用 func 前确认 calc.py 已 `from sqlalchemy import func`。
6. `docker compose up` 一律 background=true 跑（前台会被判长驻进程拒绝），之后 curl /api/health 验证。
7. 自动化测试容器内地址用 `http://api:8000`（服务名），不是 localhost。
8. Streamlit 密码框自动化输入后需派发 Enter keydown 才会生效（人工操作无此问题）。

## 7. 自测脚本与验收记录

- AC 测试脚本：宿主机 `/tmp/ac_test.py`、`/tmp/ac_test5.py`（容器 network=inventory_default 运行）
- v1 全部 AC 实测 PASS（2026-12-15）：登录/损耗校验/ct↔g 换算/价格提醒/重量差值/预存抵扣/部分收款/完结快照/月结 Excel/客户出货单(带图无成本字段)

## 8. Pending（用户主动挂起，勿擅自实现）

| 项 | 说明 |
|---|---|
| 退/补石流程细节 | 差值提醒后是否生成补/退记录单 |
| 重量容差配置化 | 当前写死 ±0.05g（calc.WEIGHT_TOLERANCE_G） |
| 工厂对账单逐条核对 | 当前只有按协作方自动汇总视图的设想 |
| 采购单 | 未设计 |
| 附加收费项建模 | 换弹片类杂项行 |
| 素金/维修件计价细则 | 维修件=无序号、工费即利润已实现，素金简化规则待确认 |
| 提成计算 | 仅预留（协作方利润已算出） |
| 139 件历史 Excel 导入 | 未做，格式解析复杂（多行合并、副石行、浮动图片） |
| 分页 | 件列表无分页，量级大后加 limit/offset |

## 9. 版本历史

- **v1.0（2026-12-15）**：首版上线。三角色、件全生命周期（创建→回填→出单→收款→完结快照）、预存钱/金料台账、损耗/重量/价格三重校验、月结 Excel + 客户出货单导出。修复：columns 解包错误(件列表 500)、Header 鉴权、schema 字段冲突、中文文件名、func 导入、主数据幂等。
