# 公益海报张贴路线组合接口与数据说明

社区宣传栏协调员查询社区公益海报张贴计划单时，使用 `POST /api/plan-walk`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "找 社区贴报",
  "facts": {
    "fit_cm": 35,
    "authorization": "community",
    "max_minutes": 38,
    "max_stops": 4,
    "essential": [
      "square",
      "market"
    ]
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/plan-walk/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `fit_cm` | 整数 | `35` |
| `authorization` | 字符串 | `"community"` |
| `max_minutes` | 整数 | `38` |
| `max_stops` | 整数 | `4` |
| `essential` | 字符串数组 | `["square", "market"]` |

查询也接受 ` 张贴宽=值`，可直接提供 `fit_cm`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照前先过词典召回护栏。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

### 词典召回护栏

发布新词典（`aliases`）在生成快照前，用与在线检索同构的倒排索引做发布前回归，保证“新叫法能搜到、撞词改写有处可贴、旧问法不失效”：

- **可贴判定**：target 的每个词项都要在某条在册栏位的可检索文本（标题/正文/标签）中出现，仅靠共用词命中不算可贴。
- **撞词改写**：同一词面在新旧版指向不同 target，而新 target 在新版目录没有任何可贴栏位时，拒绝发布（`DICTIONARY_REWRITE_UNPOSTABLE`）。
- **悬空新叫法**：不撞旧词但 target 在目录里无完整覆盖栏位时，拒绝发布（`DICTIONARY_TARGET_UNPOSTABLE`）。
- **整批回归**：整批替换后，旧词典每个有效 target 在新版在册栏位里仍须能完整召回，否则拒绝发布（`DICTIONARY_RECALL_REGRESSION`）。记录撤回属于正常下架（见 `impact.removed_boards`），不计入回归。
- 任一护栏失败都在事务内回滚，发布头版号与旧词典保持不变，线上继续按旧版规划。操作员确知风险时可在请求中加 `"allow_unpostable": true` 跳过拦截，此时发布结果仍带 `recall_guard` 诊断报告。

护栏错误与 `EDITION_ADVANCED`、`EMPTY_EDITION`、`OVERLAPPING_ALIASES` 同为 `409`，且不会推进版号。

发布响应的 `impact` 下用 `posting_permissions` 展示本版业务目录。运行状态的 `traffic.posting_itinerary` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `词项有序覆盖与倒排` 文本检索和 `facet` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
