# 社区温室浇灌与交班服务

开班值班员发放当轮可放水量。种植员按畦领单，在现场开浇、逐次计量并收水。值班员核实源台实扣后可给另一台追加水量。下一班按交班件号复领固定实绩。

## 运行

使用 Python 3.11 标准库。`python3 -B check_project.py` 运行完整回归。`python3 -B demo.py` 在临时目录开三份独立 SQLite 库，经环回 HTTP 走完样例并检查实绩。

`python3 -B demo.py --serve --directory ./state` 初始化样例并打印三个服务地址。可向打印的地址调用下表接口。服务仅监听本机，公开业务接口面向同一受信的本机使用环境。值班端和台站之间的内部交接使用独立进程启动密钥。停止后用同一目录重开，值班库和两台库继续使用原回执。样例配置见 `sample.json`。初始化重复使用样例中的固定班次和发额号，保留已有浇灌、退拨、封班和回执。对同班次改报固定配置或对同发额号改报数量会拒绝。换用新的班次号可登记另一个班次。

## HTTP 接口

全部采用 `POST` 和 JSON 对象。表中字段是每个入口所需的完整字段集。编号为非空字符串。台站请求中的 `station` 必须与所访问的台相同。操作号按班次、台站侧或值班侧及操作种类区分。开浇成功后，`run` 等于本次 `begin` 的 `op`。

| 服务 | 路径 | 请求字段 | 返回内容 |
| --- | --- | --- | --- |
| 值班 | `/open` | `round, total, stations, beds` | 固定登记。两台确认后为 `opened`，缺确认时为 `pending_registration`，同参可续办 |
| 值班 | `/round` | `round` | 固定登记与当前班次状态 |
| 值班 | `/grant` | `round, station, op, liters` | `complete`、`pending_delivery` 或预算不足 `denied`。待确认金额仍占预算 |
| 台站 | `/queue` | `round, station, order, bed, limit` | 固定领单回执 `queued` |
| 台站 | `/order` | `round, station, order` | 当前排队或已开状态与原单 |
| 台站 | `/begin` | `round, station, order, op` | `opened` 和原上限，或 `denied` 与原因 |
| 台站 | `/meter` | `round, station, run, op, liters` | `dispensed`、本笔量、累计量、单内原序和剩余承诺，或 `denied` 与原因 |
| 台站 | `/stop` | `round, station, run, op` | `stopped`、实际总用量和释放量，或 `denied` 与原因 |
| 台站 | `/allowance` | `round, station` | 净入账、已出水、剩余承诺和可开量 |
| 值班 | `/transfer` | `round, source, target, op, liters` | `pending_source`、`denied`、`pending_delivery` 或 `complete`，保留能确认的原依据 |
| 值班 | `/lookup` | `round, op` | 持久的退拨当前状态，纯查询。用原 `/transfer` 请求续办 |
| 值班 | `/switch-run` | `round, op, source, run, target` | 截断未核回 `pending`、确认截断 `ready`、原单不能移交 `denied` |
| 值班 | `/resume-run` | `round, op` | 未核实截断或未确认实开 `pending`、确认拒办 `denied`、乙台实开后 `opened` |
| 值班 | `/closeout` | `round, op` | `sealed` 固定件或 `not_ready` 与原因。同封班号可续办 |
| 值班 | `/archive` | `round, op` | 原封班件 |

例如在打印的值班地址向 `/transfer` 提交 `{"round":"R","source":"A","target":"B","op":"M4","liters":4}`。样例班次中东畦为 `east`，西畦为 `west`。数量为整升 JSON 整数，`total` 和初发 `liters` 可为零。分数、布尔和缺字段为 `400`。未知班次、单据和交班件为 `404`。同号异参、已封班的新值班操作和取证冻结时的新现场写入为 `409`。错误体为 `{"error":"错误代码"}`。余额不足等已经确定的业务拒绝在正常 JSON 响应中返回。已知的原回执可在随后状态变化后重读。待开单因余额不足拒绝后，可在余额变动时换开浇操作号重试。

## 核算与归档

两台分别提交。领单占用零升，开浇占用原上限。逐次出水把承诺转为实出，收水后只有累计实出继续扣减余额。源台实扣立即减少本台可开量。值班台查实该笔实扣后才签发目标额度，目标台入账后才可用。待核时两台仍按各自已入账额度作业。出水回执按实际接受顺序记录。同参重投领回首次回执里的数量和序号。

封班时会检查初发及退拨结局和两台未收水单。现场快照与本地冻结同时成立，回执仍可读。确认未齐时解除准备，未知时用原封班号核回。交班件保留各台实出、收水、初发、退拨出处和可开量。未用量为固定总额减实际总出水。空班可签出零实出和空明细。样例中甲出 1 升再出 2 升、收水并退拨 4 升，乙出 2 升并收水。交班实出 5 升、未用 5 升，乙余 5 升。

## 换台续浇

甲台停用时，值班员可用 `/switch-run` 把仍在浇且有余量的单截断后交给乙台，同班只允许成功截断一次。甲台按截断时已受理的计量确定余量并结束原段：新的计量不能再出水，已受理的原计量回执仍可复领。截断余量在两台账上均为预留，普通开浇和退拨都不能动用；乙台仅能用 `/resume-run` 为原畦开一张续浇单，上限即截断余量。续段用乙台返回的 `run` 走原 `/meter`、`/stop`；乙台收水后，未用的预留才释放为本台普通可开量。

`/switch-run` 的 `ready` 回包含 `source`、`source_run`、`target`、`bed`、原单上限 `limit` 和 `cutoff`（`dispensed`、`remaining`、最后一笔已受理计量的 `sequence`，无计量时序号为 0）。`/resume-run` 的 `opened` 回包含 `station`、乙台 `run`、`bed`、续段上限 `limit`、`source` 和 `source_run`。两端失答或进程重开后均可按原请求重投接办；已经实开的续单原样复领，同号异参返回 `409`，未登记的换台号续浇返回 `404`。换台未兑现（仍 `pending` 或已 `ready` 未续浇）或续浇未收水时，封班返回 `not_ready`。含完成换台的封班件增加 `switch` 对象，按同一作业列出两台原计量、甲台截断与乙台收水出处，两段合计实出不超过原单上限；无换台的班次沿用原封班件格式。请求与回包字段细节见 `SWITCH.md`。
