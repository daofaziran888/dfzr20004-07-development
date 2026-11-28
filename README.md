# 内河航运调度中心

船东、船长和调度员共同编排航次计划、过闸排班与货物周转，按同一份运单完成从装港到卸港的全程跟踪。

这是一个前后端分离的管理平台：前端 Vue 3 + Vite + TypeScript，后端 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/berth_routes.py  换班可接泊位检索/预约/延长复核/靠泊核验
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/port_berth.py  泊位登记 + 可接泊位预约与窗口冲突判定
│   ├── app/services/berth_time.py  时刻/船长解析与区间相交工具
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 船舶登记 | `vessel` | 船舶 | 船名、船舶类型、载重吨位 |
| 船员调配 | `crew` | 船员 | 船员姓名、适任证书、在船职务 |
| 航线编排 | `route` | 航线 | 起点港、终点港、航程公里 |
| 航次计划 | `voyage` | 航次 | 航次编号、计划开航、预计到达 |
| 过闸排班 | `lock_booking` | 过闸申请 | 船闸名称、申请通过时间、排队序号 |
| 货物运单 | `cargo_manifest` | 运单 | 货物品名、托运重量、装货港 |
| 配载方案 | `load_plan` | 配载计划 | 装载顺序、舱位分配、稳性校验 |
| 燃油补给 | `fuel_supply` | 加油记录 | 油品标号、加油数量、补给港口 |
| 港口泊位 | `port_berth` | 泊位 | 泊位编号、靠泊能力、当前占用 |
| 水位监测 | `water_gauge` | 水位记录 | 监测站点、当前水位、警戒水位 |
| 气象预警 | `weather_alert` | 预警通知 | 预警类型、影响航段、预警等级 |
| 货损记录 | `cargo_damage` | 货损报告 | 货损品名、损毁程度、发现时间 |
| 船舶维保 | `maintenance` | 维保记录 | 维保项目、维保周期、上次维保日 |
| 规费结算 | `toll_fee` | 规费账单 | 费用类型、计费标准、应缴金额 |
| 航迹追踪 | `ais_track` | 位置报告 | 经度、纬度、航速节 |
| 航行事件 | `incident_log` | 事件日志 | 事件类型、发生航段、涉事船舶 |
| 卸货交接 | `discharge` | 卸货单 | 卸货港口、收货单位、实卸重量 |
| 禁限航管理 | `season_ban` | 禁限航令 | 禁航河段、禁航原因、开始时间 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 每个模块仍保留独立`backend/app/services/<模块>.py`；纯前端保留
  `frontend/src/domain/<模块>.ts`，负责各模块的业务逻辑。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 换班可接泊位

调度员换班时按 **港口 + 船长 + 到港时间** 一起检索可接泊位（三个条件同时满足才入选），
对候选泊位提交带具体时段的预约并取得泊位预约号；在泊后船可申请延长占用，港方复核通过后
推进预计释放时刻并联动在途预约；航次计划确认靠泊时凭关联预约号校验港口和实际靠泊窗口。

- 实际占用窗口（`berth_occupancy`，已确认）是冲突判定的事实依据；延长申请（`berth_extension`）
  在复核通过前不改写已确认占用窗口。
- 预约（`berth_reservation`）保存提交时看到的**释放时刻快照**与请求时段，后续延长不改写历史快照，
  但会更新「当前释放时刻」并把相交的在途预约置为「冲突待处理」。
- 相交的实际占用窗口不能确认给两艘船；首尾相接（如 15:40 开始）不算冲突。
- 窗口待核时返回扣除已确认占用后的空闲段，定位还需要港方复核的部分。

接口前缀 `/api/port-berth`：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/available-search` | 按港口、船长、到港时间检索可接泊位 |
| POST | `/reservations` | 提交带时段的预约，返回泊位预约号与释放快照 |
| GET | `/reservations/{预约号}` | 回查当时看到的释放时刻与请求时段 |
| POST | `/reservations/confirm`、`/withdraw` | 确认（再次做窗口冲突校验）/ 撤回预约 |
| POST | `/extensions`、`/extensions/review` | 延长占用申请 / 港方复核（通过或驳回） |
| POST | `/voyage-berthing-check` | 凭预约号校验港口和实际靠泊窗口 |

前端在左侧「换班可接泊位」（`/berth-handover`，`BerthHandoverView.vue`）操作。
种子数据提供江阴港 110 米（JYB-110，预计 15:00 释放）与 80 米（JYB-080）两个泊位，
覆盖测试见 `backend/tests/test_berth_handover.py`。

