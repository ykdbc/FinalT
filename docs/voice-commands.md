# 中文语音指令对照表

本文对照项目当前的 Fleet API 目录、语音直达规则及导航会话处理，说明可以表达的意图、接口用途和执行边界。**接口已登记、请求被受理、车辆完成动作是不同状态。** 硬件、固件、地区、授权范围、车辆在线状态以及相关服务配置都会影响实际可用性。

示例用于说明句式，不包含真实车辆、用户身份、部署站点、定位记录或访问凭据。示例中的地点、数值和确认编号应替换为实际目标及本次返回的编号。

## 静态车辆配置与 PostgreSQL 缓存

| 对 Live 说 | 用途 | 缓存与边界 |
|---|---|---|
| “查询车辆配置” | 只读获取车辆可返回的车型、颜色及配置资料。 | PostgreSQL（PG）缓存可用时，静态配置缓存最长有效 **24 小时**；没有有效缓存时读取上游资料。 |
| “我的车是什么颜色” | 从车辆配置中读取颜色字段。 | 不根据名称、图片或车型猜颜色；字段缺失时说明无法读取。有效静态配置可来自 PG 缓存。 |
| “重新查询车辆配置” | 请求重新读取上游配置资料。 | 绕过静态配置缓存并在成功后更新缓存；不会改变车辆设置。 |
| “上次记录的车机软件版本是多少？” | 读取 Tesla 上次记录的车机版本和记录时间。 | 单独缓存 1 小时。只用于历史版本问题，不用于判断现在是否已升级。 |

PG 未配置或不可用时，配置查询不依赖数据库才能发起上游读取；是否能取得资料仍由 Tesla 的实际响应决定。缓存命中时应说明资料获取时间；该时间表示本站取得资料的时间，不代表车辆现场实时采样。静态配置缓存只保存白名单内的车型、漆色、轮毂、座椅等资料，不能用于回答实时温度、电量、位置或驾驶状态，也不代表当前订阅权益。完整销售规格接口中的当前电池健康估计不由这份静态缓存替代。此能力复用现有车辆数据接口，不另计一项新的官方 Fleet 端点。

## 统计口径与可用性

| 官方分类 | 官方条目 | Live 公开定义 | 说明 |
|---|---:|---:|---|
| 车辆命令 | 72 | 61 | 11 个删除数据 / PIN 变更接口明确排除；61 项中 boombox 目前不可执行；GPS 导航走受控流程，另 3 个导航底层定义不直接语音调用 |
| 车辆查询与管理 | 27 | 25 | 2 个内部签名传输口不作为用户功能 |
| 车辆规格与企业管理 | 8 | 8 | 包括企业角色、付款方、选装、保修、可订阅项目、升级、价格与规格查询 |
| 能源产品 | 16 | 16 | 需要对应 Powerwall、太阳能或充电设备及区域权限 |
| 充电 | 3 | 3 | 商业会话接口需另外的商业车队凭据 |
| 用户账户 | 3 | 3 | 使用已授权用户 token |
| 合作伙伴 | 4 | 4 | 使用应用 partner token，需区域注册 |
| **合计** | **133** | **120** | **120 个公开定义中，1 个明确不可执行；其余包含只读、管理及受控导航定义，不等于 119 项可执行车控，仍受权限、地区、硬件、车况及服务支持限制** |

目录包括七个官方分类的全部条目，包含 `vehicle_management` 的 8 项。原有 35 个兼容工具多数是别名或组合流程，不重复计入上述数量。按函数名字统计，当前共 155 个工具定义（120 + 35），不等于 155 项不同实车能力。百度搜店与 Home Assistant 家居属于额外集成，不是 Tesla 官方车辆接口。`signed_command` 和 `fleet_telemetry_config_jws` 已记录，但只是内部签名输送口。`fleet_status` 与 `pricing` 虽使用 POST，仍是查询。

“可请求”表示工具可提交请求，不保证每个账户都有权限。车辆命令需检查 Tesla 返回的 `response.result`；REST 返回成功状态只表示对应请求被接受或得到数据，不能据此谎称物理动作已经发生。遥测批量配置还需逐项检查 `skipped_vehicles`。

## 典型用法

以下按项目源码描述语音处理流程，不承诺任意车辆已通过全部控制验证。

| 想做的事 | 对 Live 说 | 当前流程与边界 |
|---|---|---|
| 只查车温 | “现在车内温度多少度？” | 先读实时温度。车辆未响应时仅播报有时间戳的历史记录，不唤醒车辆，不启动空调。 |
| 设置温度 | “把车内空调调到二十四点五度。” | 只调温至 24.5°C，无需确认码，不主动开机。读回主副驾与开关状态。支持 15–28°C，步进 0.5°C。读回不一致或超时会说明未核实。 |
| 接着调温 | “现在空调设定多少度？” → “那设置成23度。” | 在同一语音会话中，上一句刚读到两侧实时设定，45 秒内可承接。历史值不能作为省略温控对象的依据。 |
| 开空调并设温 | “打开空调并调到23度。” | 按顺序执行开空调、设温；失败时明确哪些已执行，不自动重试。 |
| 两侧不同温度 | “主驾22度和副驾25度。” | 保留明确的两侧目标；单说“主驾调到22度”时先读取并保留另一侧设定，读不到就不改。 |
| 所有车窗通风 | “让所有车窗通风。” | 先复述四窗范围、给六位编号；用户说“确认执行123456”（实际编号）后再执行。 |
| 关闭全部车窗 | “关闭所有车窗。” | 本次 Live 浏览器获取新的用户定位，再确认；没有定位不发送，不能用车辆坐标或缓存定位代替。 |
| 城市搜店 | “找南京市咖啡店。” → “导航到第一家。” | 先搜索，不发送导航；同次会话按序号选择后，使用保存的候选坐标下发。 |
| 本地地名 | “导航到上吴村。” | 按对话中已指明的区划查找，未指定时用当前定位所在区县。 |
| 地名拼读 | “找安吉县鄣吴镇的上吴村，村名首字母 S W C。” | 汉字误听时，逐字比对候选末级地名的拼音首字母。若有多个匹配且无法区分，先读出候选和乡镇。 |
| 详细地址 | “导航到广州南站。” | 唯一准确匹配时直接发送。多个候选由模型选择可靠的目的地。 |
| 规划并发送 | “帮我规划去星巴克的路线。” | 模型提取目的地，从本次结果选择合适门店直接发送。没有可靠匹配时才需要补充地点。单纯搜店不会发送。 |
| 最近门店 | “导航到最近的星巴克。” | 以地图返回的距离排序，有唯一最近门店就发送。距离缺失、并列时不猜测。 |
| 城市或区县 | “去苏州市。” → 查看候选后选择 | 可能返回行政区中心，不等于具体门牌；需要具体目的地时继续搜索详细地址。 |
| 明确经纬度 | “导航到北纬30、东经120。” | 从完整用户原话解析纬度与经度；也支持中文读数，不接受模型补坐标。 |
| 按序号选多个地点 | 先搜索，再说“先去第二家再去第一家。” | 序号来自同批搜索候选，按用户要求的顺序使用地图坐标。 |
| 出发时停靠 | “我要去南京南站，先就近买杯咖啡路上喝，帮我发到车机。” | 先确定终点，再找起点附近和路线前段的门店。按时机和绕行代价选店，依次发送门店和车站。 |
| 临近目的地停靠 | “去苏州博物馆，快到的时候买束花，先只看路线。” | 仅规划，靠近终点再停靠。可在同会话五分钟内说“把这条路线发到车机”。 |
| 多项途中需求 | “去机场，先买早餐，途中再找个便利店，先别发。” | 可提出一至三个途经需求。模型保留顺序和偏好，缺实时车位、真实道路或任一必要地点时不发送。 |
| 附近超充 | “找附近超充。” → “导航到第一座超充站。” | 先查 Tesla 返回的站点、可用桩数，再按候选坐标走 GPS 流程；不让模型填写超充站 ID。 |

单次地点搜索最多展示 5 个候选，有效 5 分钟，仅在同次 Live 会话内使用。新搜索替换旧候选，重连后需重新搜索。行程规划会按实际道路采样，最多比较 8 个完整驾车方案，耗时不含进店停留。地点顺序来自所选方案，车机自行计算具体道路。部分地点可能已被受理，超时或中途失败后不会整批重发。

当前导航流程实际通过 `navigation_gps_request` 按顺序下发。`navigation_request`、`navigation_sc_request`、`navigation_waypoints_request` 仍保留官方定义，但普通语音不能直接自由填参调用，也不能据此声称这三个端点已在车上通过。明确城市的搜索无需车辆定位。附近搜店优先使用实时车位。明确要求导航而没有实时车位时，Live 可用当前浏览器授权的单次定位搜索。拒绝定位且未提供城市或可用候选时不会发送。

## 怎么用中文调用

优先使用本文“典型用法”中的完整说法，不需要念函数名。表中的底层导航定义没有独立自由填参语音入口，不能只按官方功能名称理解为可以直接调用。其他示例表达意图；如缺少车辆、地点、时间、计划 ID 或其他必需参数，助手应先补齐。`vin` 未指定时使用应用中已保存的 VIN；其他路径 ID 不能凭空猜测。多辆车时应明确目标车辆。

四窗通风与全部关窗均需先确认；全部关窗还需由本次 Live 连接所在浏览器提供新的用户定位，不接受车辆坐标或模型坐标代替。拒绝定位、超时或浏览器不支持时不发送关窗操作。标记“需确认”的操作先复述具体动作并给出确认编号，用户明确说“确认执行 六位编号”（例如“确认执行 123456”，须使用当次实际返回的编号）后才执行。参数保存后不应由模型更改。涉及现有 PIN 的两项停用操作仅验证现有 PIN，日志应打码；创建、修改、重置、清除 PIN 和删除车辆用户数据全部不能调用。

“发导航到车机”与网页上的地图搜索不同：新版先冻结本次会话检索到的候选，按用户选择使用保存的坐标下发；或解析用户原话明确给出的经纬度。四个底层导航定义不接受模型自由生成目的地。最后仍要检查 Tesla 结果，不能把搜索、HTTP 或语音回复当作车机实际路线已经生效的证据。

参数表中 `＊` 表示目录要求必填；`vin` 可取应用默认值。时间的时区和单位按端点定义：车辆预约常用车辆当地午夜后分钟，软件更新延迟使用秒；限速值使用 mph，温度使用摄氏度。复杂对象需遵循官方格式。

## 授权、地区与部署条件

| OAuth scope | 用途 |
|---|---|
| `user_data` | 账户摘要、订单等用户数据 |
| `vehicle_device_data` | 车辆状态、告警、维护和相关车辆数据 |
| `vehicle_location` | 车辆位置；车辆共享权限仍可能禁止位置 |
| `vehicle_cmds` | 车辆远程控制 |
| `vehicle_charging_cmds` | 充电控制和充电记录 |
| `energy_device_data` | 能源产品状态和历史 |
| `energy_cmds` | 能源产品设置与控制 |
| `vehicle_specs` | 车辆销售规格及电池估计；仅 partner token |
| `vehicle_pricing_info` | 市场车型配置价格；仅 partner token |
| `enterprise_management` | 企业车辆角色与付款方管理；需要企业权限 |

开发者后台勾选范围、用户实际同意范围、token 内范围和车辆权限必须同时满足。勾选全部范围不会自动获得不存在的能源产品、商业车队功能或受限合作伙伴权限。

Fleet API 应选择与授权账户匹配的中国、北美或欧洲区域。数据报告接口仅向北美获批合作伙伴开放，不应将其他区域的请求自动改发北美。

伙伴接口通过 Client ID / Secret 获取 client_credentials partner token，并按端点使用相应 scope。`specs` 与 `pricing` 分别要求独立的 `vehicle_specs`、`vehicle_pricing_info` scope，普通用户授权不能代替。应用公钥需按 Tesla 要求发布在部署站点的 `/.well-known/appspecific/com.tesla.3p.public-key.pem`；HTTPS 证书、公钥、域名注册、签名代理及车辆钥匙都必须保持匹配。应用钥匙配对成功不等于车辆所有硬件和区域功能都受支持。

企业角色查询和付款方修改需企业权限，不是所有个人账户都可用。修改充电或订阅付款方会影响费用责任，须先复述目标车辆、付款类型和指定实体并取得一次性确认。`account_id`（企业）与 `federation_id`（个人）必须二选一；官方 204 空响应只表示受理，不能直接声称付款方已更改。

车辆规格 `specs` 每次成功返回按官方价格收取 **0.10 美元**，可返回销售时配置及现有电池估计，无需车主授权；电池健康度、容量和估计时间戳可能为空。车型价格 `pricing` 仅查询配置价格，官方支持市场当前不含 CN。可订阅项目与可购买升级两个接口也仅作查询，不会开通订阅或购买升级。

商业充电会话另外使用 `TESLA_CHARGING_CLIENT_ID` / `TESLA_CHARGING_CLIENT_KEY`，映射官方 `ApiClientId` / `ApiClientKey` 请求头。它们不是 Tesla OAuth Client ID / Secret。账单下载返回 PDF，不能按 JSON 解读。

## 完整接口与口语示例

工具名为 `fleet_` 加下面的目录 ID。已排除项不生成 Live 工具。传输栏中“签名代理”表示官方车辆命令代理；“REST”表示区域 Fleet API；“内部签名”不会直接暴露。


### 车辆命令（72 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `vehicle_actuate_trunk`<br>**打开前备箱或后备箱**<br>“打开后备箱” | `POST /api/1/vehicles/{vin}/command/actuate_trunk` | `vin`:文本<br>`which_trunk`＊:文本[front / rear] | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>front / rear；前备箱通常为解锁开启，后备箱动作受车型和车况限制，不保证均可电动关闭。 |
| `vehicle_add_charge_schedule`<br>**添加或更新充电计划**<br>“每天晚上十一点在家开始充电” | `POST /api/1/vehicles/{vin}/command/add_charge_schedule` | `vin`:文本<br>`lat`＊:数值[-90–90]<br>`lon`＊:数值[-180–180]<br>`id`:整数<br>`days_of_week`＊:文本<br>`start_enabled`＊:开关<br>`start_time`:整数[0–1439]<br>`end_enabled`＊:开关<br>`end_time`:整数[0–1439]<br>`one_time`:开关<br>`enabled`＊:开关 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>时间以车辆当地午夜后的分钟表示；先查询现有计划避免 ID 冲突。 |
| `vehicle_add_precondition_schedule`<br>**添加或更新预热计划**<br>“工作日早上八点在家预热” | `POST /api/1/vehicles/{vin}/command/add_precondition_schedule` | `vin`:文本<br>`lat`＊:数值[-90–90]<br>`lon`＊:数值[-180–180]<br>`id`:整数<br>`days_of_week`＊:文本<br>`precondition_time`＊:整数[0–1439]<br>`one_time`:开关<br>`enabled`＊:开关 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>时间以车辆当地午夜后的分钟表示；位置、日期和计划 ID 需明确。 |
| `vehicle_adjust_volume`<br>**设置车内媒体音量**<br>“把车内媒体音量设为三（零到十一）” | `POST /api/1/vehicles/{vin}/command/adjust_volume` | `vin`:文本<br>`volume`＊:数值[0–11] | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>0–11；用户需在场且启用移动访问。 |
| `vehicle_auto_conditioning_start`<br>**开启车内空调**<br>“打开空调” | `POST /api/1/vehicles/{vin}/command/auto_conditioning_start` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要车辆远程访问和可用连接。 |
| `vehicle_auto_conditioning_stop`<br>**关闭车内空调**<br>“关闭空调” | `POST /api/1/vehicles/{vin}/command/auto_conditioning_stop` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>关闭空调；车辆可能因状态限制拒绝。 |
| `vehicle_cancel_software_update`<br>**取消已安排的软件更新**<br>“取消预约的软件更新” | `POST /api/1/vehicles/{vin}/command/cancel_software_update` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>安装已经开始后不能取消。 |
| `vehicle_charge_max_range`<br>**设置最大续航充电模式**<br>“这次使用最大续航充电模式” | `POST /api/1/vehicles/{vin}/command/charge_max_range` | `vin`:文本 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>长途出行场景的满电模式；以车辆返回为准。 |
| `vehicle_charge_port_door_close`<br>**关闭充电口盖**<br>“关闭充电口” | `POST /api/1/vehicles/{vin}/command/charge_port_door_close` | `vin`:文本 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>已插线、无电动盖板或已经关闭时可能拒绝。 |
| `vehicle_charge_port_door_open`<br>**打开充电口盖**<br>“打开充电口” | `POST /api/1/vehicles/{vin}/command/charge_port_door_open` | `vin`:文本 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要驻车；洗车模式可能拒绝。 |
| `vehicle_charge_standard`<br>**恢复标准充电模式**<br>“恢复标准充电模式” | `POST /api/1/vehicles/{vin}/command/charge_standard` | `vin`:文本 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>车辆默认上限；当前已符合时可能返回 already_started。 |
| `vehicle_charge_start`<br>**开始充电**<br>“开始充电” | `POST /api/1/vehicles/{vin}/command/charge_start` | `vin`:文本 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>需接好有电的充电器；已完成、已充电等状态可能拒绝。 |
| `vehicle_charge_stop`<br>**停止充电**<br>“停止充电” | `POST /api/1/vehicles/{vin}/command/charge_stop` | `vin`:文本 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>当前未充电时可返回 not_charging。 |
| `vehicle_clear_pin_to_drive_admin`<br>**管理员清除驾驶 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/clear_pin_to_drive_admin` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_door_lock`<br>**锁车**<br>“锁车” | `POST /api/1/vehicles/{vin}/command/door_lock` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>执行结果必须检查 Tesla 业务响应。 |
| `vehicle_door_unlock`<br>**解锁车辆**<br>“帮我解锁车辆” | `POST /api/1/vehicles/{vin}/command/door_unlock` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>只解除整车门锁；没有物理打开指定左门或右门的功能，不能代替“开左门”。须先确认。 |
| `vehicle_erase_user_data`<br>**删除车辆用户数据**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/erase_user_data` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_flash_lights`<br>**闪灯找车**<br>“让车闪一下灯” | `POST /api/1/vehicles/{vin}/command/flash_lights` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要驻车。 |
| `vehicle_guest_mode`<br>**切换访客模式**<br>“开启访客模式” | `POST /api/1/vehicles/{vin}/command/guest_mode` | `vin`:文本<br>`enable`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>固件 2024.14+；影响访客权限；扫码可授予应用访问，须先确认。 |
| `vehicle_honk_horn`<br>**鸣笛找车**<br>“鸣一下笛” | `POST /api/1/vehicles/{vin}/command/honk_horn` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要驻车。 |
| `vehicle_media_next_fav`<br>**切换下一个收藏媒体**<br>“播放下一个收藏电台” | `POST /api/1/vehicles/{vin}/command/media_next_fav` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要已授权车辆和相应硬件；检查 Tesla 实际业务结果。 |
| `vehicle_media_next_track`<br>**切换下一首**<br>“下一首” | `POST /api/1/vehicles/{vin}/command/media_next_track` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要已授权车辆和相应硬件；检查 Tesla 实际业务结果。 |
| `vehicle_media_prev_fav`<br>**切换上一个收藏媒体**<br>“播放上一个收藏电台” | `POST /api/1/vehicles/{vin}/command/media_prev_fav` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要已授权车辆和相应硬件；检查 Tesla 实际业务结果。 |
| `vehicle_media_prev_track`<br>**切换上一首**<br>“上一首” | `POST /api/1/vehicles/{vin}/command/media_prev_track` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要已授权车辆和相应硬件；检查 Tesla 实际业务结果。 |
| `vehicle_media_toggle_playback`<br>**切换媒体播放或暂停**<br>“切换车里音乐的播放暂停状态” | `POST /api/1/vehicles/{vin}/command/media_toggle_playback` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>切换状态，不保证重复调用仍保持暂停；应结合当前播放状态。 |
| `vehicle_media_volume_down`<br>**降低媒体音量**<br>“音量调低一点” | `POST /api/1/vehicles/{vin}/command/media_volume_down` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要已授权车辆和相应硬件；检查 Tesla 实际业务结果。 |
| `vehicle_media_volume_up`<br>**提高媒体音量**<br>“音量调高一点” | `POST /api/1/vehicles/{vin}/command/media_volume_up` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要已授权车辆和相应硬件；检查 Tesla 实际业务结果。 |
| `vehicle_navigation_gps_request`<br>**GPS 坐标导航（受控流程）**<br>“导航到北纬三十、东经一百二十” | `POST /api/1/vehicles/{vin}/command/navigation_gps_request` | `vin`:文本<br>`lat`＊:数值[-90–90]<br>`lon`＊:数值[-180–180]<br>`order`＊:整数 | `vehicle_cmds`<br>用户 token / REST | **仅受控导航流程使用**<br>只接受原话明确给出的纬度、经度，或同次会话已保存的搜索候选。模型不能自由填坐标；经 Fleet REST 请求，回执不证明车机路线已核实。 |
| `vehicle_navigation_request`<br>**地点分享导航（底层定义）**<br>“先搜索广州南站，再说：导航到第一家” | `POST /api/1/vehicles/{vin}/command/navigation_request` | `vin`:文本<br>`type`＊:文本<br>`value`＊:对象<br>`locale`＊:文本<br>`timestamp_ms`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **普通语音不直接调用**<br>官方分享报文定义仍登记；新版地点流程是搜索后选择候选，经受控GPS下发，不直接使用此端点。 |
| `vehicle_navigation_sc_request`<br>**超充 ID 导航（底层定义）**<br>“先找附近超充，再说：导航到第一座超充站” | `POST /api/1/vehicles/{vin}/command/navigation_sc_request` | `vin`:文本<br>`id`＊:整数<br>`order`＊:整数 | `vehicle_cmds`<br>用户 token / 签名代理 | **普通语音不直接调用**<br>底层超充站ID定义；新版超充选择使用Tesla候选坐标走GPS，不让模型填写ID，也不直接调用此端点。 |
| `vehicle_navigation_waypoints_request`<br>**途经点报文（底层定义）**<br>“同批搜索结果中：先去第二家再去第一家” | `POST /api/1/vehicles/{vin}/command/navigation_waypoints_request` | `vin`:文本<br>`waypoints`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **普通语音不直接调用**<br>底层途经点报文定义；新版只按同次候选的序号顺序使用已保存坐标，走GPS流程，不自由生成该端点报文。 |
| `vehicle_parental_controls_activate`<br>**启用家长控制并设置 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/parental_controls_activate` | `vin`:文本<br>`pin`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_parental_controls_clear_pin_admin`<br>**管理员清除家长控制 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/parental_controls_clear_pin_admin` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_parental_controls_deactivate`<br>**停用家长控制**<br>“验证我提供的现有 PIN 后停用家长控制” | `POST /api/1/vehicles/{vin}/command/parental_controls_deactivate` | `vin`:文本<br>`pin`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>只验证已有四位 PIN，未修改 PIN；须确认，日志打码。 |
| `vehicle_parental_controls_enable_setting`<br>**设置家长控制选项**<br>“启用家长控制里的浏览器限制” | `POST /api/1/vehicles/{vin}/command/parental_controls_enable_setting` | `vin`:文本<br>`setting`＊:文本[SpeedLimit / Acceleration / SafetyFeatures / Curfew / BrowserBlocked / TheaterBlocked / ArcadeBlocked]<br>`enable`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>家长控制未启用时调整；允许的 setting 见参数；当前启用时会拒绝。 |
| `vehicle_parental_controls_set_speed_limit`<br>**设置家长控制速度上限**<br>“把家长控制限速设为每小时六十英里” | `POST /api/1/vehicles/{vin}/command/parental_controls_set_speed_limit` | `vin`:文本<br>`limit_mph`＊:整数 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>单位 mph；家长控制启用中不可配置。仅调整限速值，不创建 PIN，也不会自动启用家长控制。 |
| `vehicle_remote_auto_seat_climate_request`<br>**切换座椅自动温控**<br>“打开主驾座椅自动温控” | `POST /api/1/vehicles/{vin}/command/remote_auto_seat_climate_request` | `vin`:文本<br>`auto_seat_position`＊:整数<br>`auto_climate_on`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要预热或空调保持；座椅能力因车型不同。 |
| `vehicle_remote_auto_steering_wheel_heat_climate_request`<br>**切换方向盘自动加热**<br>“打开方向盘自动加热” | `POST /api/1/vehicles/{vin}/command/remote_auto_steering_wheel_heat_climate_request` | `vin`:文本<br>`on`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需要兼容硬件以及预热或空调保持。 |
| `vehicle_remote_boombox`<br>**播放车外扬声器声音**<br>“播放找车提示音” | `POST /api/1/vehicles/{vin}/command/remote_boombox` | `vin`:文本<br>`sound`＊:整数[0 / 2000] | `vehicle_cmds`<br>用户 token / 签名代理 | **登记但当前不可执行**<br>当前不可执行：官方命令代理尚未实现；REST 不能绕过车辆签名协议要求。 |
| `vehicle_remote_seat_cooler_request`<br>**设置座椅通风**<br>“把主驾座椅通风设为二档” | `POST /api/1/vehicles/{vin}/command/remote_seat_cooler_request` | `vin`:文本<br>`seat_position`＊:整数[1 / 2]<br>`seat_cooler_level`＊:整数[0 / 1 / 2 / 3] | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>支持座椅 1/2，档位 0–3；需相应硬件与空调工作。 |
| `vehicle_remote_seat_heater_request`<br>**设置座椅加热**<br>“把主驾座椅加热设为一档” | `POST /api/1/vehicles/{vin}/command/remote_seat_heater_request` | `vin`:文本<br>`seat_position`＊:整数[0 / 1 / 2 / 3 / 4 / 5 / 6 / 7 / 8]<br>`level`＊:整数[0 / 1 / 2 / 3] | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>座椅 0–8，档位 0–3；需对应座椅硬件与空调工作。 |
| `vehicle_remote_start_drive`<br>**授权无钥匙驾驶**<br>“允许这辆车临时无钥匙驾驶” | `POST /api/1/vehicles/{vin}/command/remote_start_drive` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>需车辆允许无钥匙驾驶；临时驾驶授权，不是启动自动驾驶或让车辆自行移动。须先确认。 |
| `vehicle_remote_steering_wheel_heat_level_request`<br>**设置方向盘加热等级**<br>“方向盘加热设为低档” | `POST /api/1/vehicles/{vin}/command/remote_steering_wheel_heat_level_request` | `vin`:文本<br>`level`＊:整数[0 / 1 / 3] | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>0 关闭、1 低、3 高；需硬件和空调工作。 |
| `vehicle_remote_steering_wheel_heater_request`<br>**切换方向盘加热**<br>“打开方向盘加热” | `POST /api/1/vehicles/{vin}/command/remote_steering_wheel_heater_request` | `vin`:文本<br>`on`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需方向盘加热硬件和空调工作。 |
| `vehicle_remove_charge_schedule`<br>**删除指定充电计划**<br>“取消编号一的充电计划” | `POST /api/1/vehicles/{vin}/command/remove_charge_schedule` | `vin`:文本<br>`id`＊:整数 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>仅移除明确 ID 的充电计划，不是删除车辆用户数据。 |
| `vehicle_remove_precondition_schedule`<br>**删除指定预热计划**<br>“取消编号一的预热计划” | `POST /api/1/vehicles/{vin}/command/remove_precondition_schedule` | `vin`:文本<br>`id`＊:整数 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>仅移除明确 ID 的预热计划，不是删除车辆用户数据。 |
| `vehicle_reset_pin_to_drive_pin`<br>**重置驾驶 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/reset_pin_to_drive_pin` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_reset_valet_pin`<br>**重置代客泊车 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/reset_valet_pin` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_schedule_software_update`<br>**安排软件更新**<br>“十分钟后安装车辆软件更新” | `POST /api/1/vehicles/{vin}/command/schedule_software_update` | `vin`:文本<br>`offset_sec`＊:整数 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>offset_sec 为距离现在的秒数；安装会影响车辆使用，须先确认。 |
| `vehicle_set_bioweapon_mode`<br>**切换生物武器防御模式**<br>“开启生物武器防御模式” | `POST /api/1/vehicles/{vin}/command/set_bioweapon_mode` | `vin`:文本<br>`on`＊:开关<br>`manual_override`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>需车型具有生物武器防御硬件。 |
| `vehicle_set_cabin_overheat_protection`<br>**设置驾驶室过热保护**<br>“开启驾驶室过热保护并使用空调” | `POST /api/1/vehicles/{vin}/command/set_cabin_overheat_protection` | `vin`:文本<br>`on`＊:开关<br>`fan_only`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>on 开关；fan_only 表示只用风扇。 |
| `vehicle_set_charge_limit`<br>**设置充电上限**<br>“把充电上限设为百分之八十” | `POST /api/1/vehicles/{vin}/command/set_charge_limit` | `vin`:文本<br>`percent`＊:整数[50–100] | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>仅接受 50–100%；无效百分比可能仍出现 success，因此应用先校验范围。 |
| `vehicle_set_charging_amps`<br>**设置充电电流**<br>“充电电流设为十六安” | `POST /api/1/vehicles/{vin}/command/set_charging_amps` | `vin`:文本<br>`charging_amps`＊:整数 | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>安培；实际允许值取决于充电设备和车辆。 |
| `vehicle_set_climate_keeper_mode`<br>**设置空调保持模式**<br>“开启露营模式” | `POST /api/1/vehicles/{vin}/command/set_climate_keeper_mode` | `vin`:文本<br>`climate_keeper_mode`＊:整数[0 / 1 / 2 / 3] | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>0 关闭、1 保持、2 宠物、3 露营。 |
| `vehicle_set_cop_temp`<br>**设置过热保护温度等级**<br>“过热保护温度设为中档” | `POST /api/1/vehicles/{vin}/command/set_cop_temp` | `vin`:文本<br>`cop_temp`＊:整数[0 / 1 / 2] | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>0 低、1 中、2 高；本操作不启用过热保护。 |
| `vehicle_set_pin_to_drive`<br>**设置驾驶 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/set_pin_to_drive` | `vin`:文本<br>`on`＊:开关<br>`password`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_set_preconditioning_max`<br>**切换最大预热或除霜**<br>“开启最大除霜” | `POST /api/1/vehicles/{vin}/command/set_preconditioning_max` | `vin`:文本<br>`on`＊:开关<br>`manual_override`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>最大预热 / 除霜；取决于车辆支持。 |
| `vehicle_set_scheduled_charging`<br>**设置旧版预约充电**<br>“旧版预约充电时间设为凌晨一点” | `POST /api/1/vehicles/{vin}/command/set_scheduled_charging` | `vin`:文本<br>`enable`＊:开关<br>`time`＊:整数[0–1439] | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>2024.26+ 不推荐；优先使用新增充电计划。时间是当地午夜后分钟；官方英文描述为完成时间，不应把此参数承诺为开始时间。 |
| `vehicle_set_scheduled_departure`<br>**设置旧版预约出发**<br>“工作日早上八点准备出发” | `POST /api/1/vehicles/{vin}/command/set_scheduled_departure` | `vin`:文本<br>`enable`＊:开关<br>`departure_time`＊:整数[0–1439]<br>`off_peak_charging_enabled`:开关<br>`off_peak_charging_weekdays_only`:开关<br>`preconditioning_enabled`:开关<br>`end_off_peak_time`:整数[0–1439] | `vehicle_cmds, vehicle_charging_cmds`<br>用户 token / 签名代理 | **可请求**<br>2024.26+ 不推荐；优先使用新增预热计划。时间是当地午夜后分钟。 |
| `vehicle_set_sentry_mode`<br>**切换哨兵模式**<br>“开启哨兵模式” | `POST /api/1/vehicles/{vin}/command/set_sentry_mode` | `vin`:文本<br>`on`＊:开关 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>控制哨兵模式，不等同于获取实时摄像头视频。 |
| `vehicle_set_temps`<br>**设置车内温度**<br>“把车内温度调到二十三度” | `POST /api/1/vehicles/{vin}/command/set_temps` | `vin`:文本<br>`driver_temp`＊:数值<br>`passenger_temp`＊:数值 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>当前直达温控接受15–28°C、半度步进；设置目标不等于实际车温，也不等于开启空调。单侧先读回并保留另一侧设定；读不到则不改。设置后读回一致才称已验证。 |
| `vehicle_set_valet_mode`<br>**设置代客泊车模式及 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/set_valet_mode` | `vin`:文本<br>`on`＊:开关<br>`password`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_set_vehicle_name`<br>**修改车辆名称**<br>“把车辆名称改成我指定的新名称” | `POST /api/1/vehicles/{vin}/command/set_vehicle_name` | `vin`:文本<br>`vehicle_name`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>访客模式不支持。 |
| `vehicle_speed_limit_activate`<br>**启用限速模式并建立 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/speed_limit_activate` | `vin`:文本<br>`pin`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_speed_limit_clear_pin`<br>**清除限速 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/speed_limit_clear_pin` | `vin`:文本<br>`pin`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_speed_limit_clear_pin_admin`<br>**管理员清除限速 PIN**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/command/speed_limit_clear_pin_admin` | `vin`:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **已排除，不可调用**<br>项目不提供：删除车辆用户数据，或创建、修改、重置、清除 PIN。 |
| `vehicle_speed_limit_deactivate`<br>**关闭限速模式**<br>“验证我提供的现有 PIN 后关闭限速模式” | `POST /api/1/vehicles/{vin}/command/speed_limit_deactivate` | `vin`:文本<br>`pin`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>仅验证已有四位 PIN，未修改 PIN；须确认，日志打码。 |
| `vehicle_speed_limit_set_limit`<br>**设置限速值**<br>“把限速值设为每小时六十英里” | `POST /api/1/vehicles/{vin}/command/speed_limit_set_limit` | `vin`:文本<br>`limit_mph`＊:整数 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>单位 mph。 |
| `vehicle_sun_roof_control`<br>**控制天窗**<br>“把天窗开到通风位置” | `POST /api/1/vehicles/{vin}/command/sun_roof_control` | `vin`:文本<br>`state`＊:文本[stop / close / vent] | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>仅限有天窗的车型；stop / close / vent。 |
| `vehicle_trigger_homelink`<br>**触发 HomeLink 车库门**<br>“触发已配对的 HomeLink 车库门” | `POST /api/1/vehicles/{vin}/command/trigger_homelink` | `vin`:文本<br>`lat`＊:数值[-90–90]<br>`lon`＊:数值[-180–180]<br>`token`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>需 HomeLink 硬件和配置；实际动作可能打开或关闭车库门，须先确认。 |
| `vehicle_upcoming_calendar_entries`<br>**同步即将到来的日程**<br>“把我选中的日程同步到车机” | `POST /api/1/vehicles/{vin}/command/upcoming_calendar_entries` | `vin`:文本<br>`calendar_data`＊:文本 | `vehicle_cmds`<br>用户 token / 签名代理 | **可请求**<br>calendar_data 需采用官方日历数据格式，包含个人行程。 |
| `vehicle_window_control`<br>**四窗通风或全部关闭**<br>“让所有车窗通风” | `POST /api/1/vehicles/{vin}/command/window_control` | `vin`:文本<br>`lat`:数值[-90–90]<br>`lon`:数值[-180–180]<br>`command`＊:文本[vent / close] | `vehicle_cmds`<br>用户 token / 签名代理 | **需确认**<br>通风与关窗均需确认；关窗要求本次 Live 浏览器获取新用户定位后再确认，拒绝、超时或不支持定位时不发命令。需驻车；仅整体通风或全部关闭，不支持单窗、单侧、开度；不能用车辆坐标冒充用户位置。 |

### 车辆查询与管理（27 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `vehicle_share_invites`<br>**查询共享驾驶邀请**<br>“查看这辆车的驾驶员邀请” | `GET /api/1/vehicles/{vin}/invitations` | `vin`:文本<br>`page`:整数<br>`per_page`:整数 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>每页最多 25 条。 |
| `vehicle_share_invites_create`<br>**创建共享驾驶邀请**<br>“为这辆车创建一个驾驶邀请” | `POST /api/1/vehicles/{vin}/invitations` | `vin`:文本<br>`page`:整数<br>`per_page`:整数 | `vehicle_cmds`<br>用户 token / REST | **需确认**<br>一次性邀请，24 小时过期，最多 5 位驾驶员；将授予车辆位置和远程控制访问。 |
| `vehicle_share_invites_redeem`<br>**接受共享驾驶邀请**<br>“接受我提供的车辆驾驶邀请” | `POST /api/1/invitations/redeem` | `code`＊:文本 | `vehicle_cmds`<br>用户 token / REST | **需确认**<br>兑换后当前账户获得共享驾驶访问。 |
| `vehicle_share_invites_revoke`<br>**撤销共享驾驶邀请**<br>“撤销这个未使用的驾驶邀请” | `POST /api/1/vehicles/{vin}/invitations/{id}/revoke` | `vin`:文本<br>`id`＊:文本 | `vehicle_cmds`<br>用户 token / REST | **需确认**<br>撤销驾驶邀请并使链接失效。 |
| `vehicle_vehicle`<br>**查询车辆基本信息**<br>“看看这辆车的基本信息和在线状态” | `GET /api/1/vehicles/{vin}` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>hide_private=true 时禁止位置共享。 |
| `vehicle_list`<br>**列出已授权车辆**<br>“列出我账户下已授权的车辆” | `GET /api/1/vehicles` | `page`:整数<br>`per_page`:整数 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>列表查询；使用分页；hide_private 同样有效。 |
| `vehicle_drivers`<br>**查询授权驾驶员**<br>“看看这辆车有谁可以驾驶” | `GET /api/1/vehicles/{vin}/drivers` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>仅车主可查询全部驾驶员。 |
| `vehicle_drivers_remove`<br>**移除指定授权驾驶员**<br>“移除这辆车中我指定的驾驶员” | `DELETE /api/1/vehicles/{vin}/drivers` | `vin`:文本<br>`share_user_id`＊:整数 | `vehicle_cmds`<br>用户 token / REST | **需确认**<br>车主可撤销共享访问；共享驾驶员只能撤销自身访问。 |
| `vehicle_mobile_enabled`<br>**查询手机远程访问开关**<br>“检查车里是否允许手机远程访问” | `GET /api/1/vehicles/{vin}/mobile_enabled` | `vin`:文本 | `vehicle_cmds`<br>用户 token / REST | **可请求**<br>查询车辆是否允许手机远程访问。 |
| `vehicle_nearby_charging_sites`<br>**查询附近充电站**<br>“看看车辆附近有哪些超级充电站” | `GET /api/1/vehicles/{vin}/nearby_charging_sites` | `vin`:文本<br>`count`:整数<br>`radius`:整数<br>`detail`:开关 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>依赖车辆位置及相关权限；需要实际区域支持。 |
| `vehicle_recent_alerts`<br>**查询近期车辆告警**<br>“查看车辆最近的告警” | `GET /api/1/vehicles/{vin}/recent_alerts` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>最近车辆告警。 |
| `vehicle_data_report`<br>**查询车辆数据报告进度**<br>“查一下之前申请的车辆数据报告好了没有” | `GET /api/1/vehicles/{vin}/data_report` | `vin`:文本 | `vehicle_device_data`<br>partner token / REST | **可请求**<br>获批合作伙伴、partner token、仅北美；中国和欧洲返回 404。 |
| `vehicle_data_report_request`<br>**申请车辆数据报告**<br>“申请我指定日期范围的车辆数据报告” | `POST /api/1/vehicles/{vin}/data_report` | `vin`:文本<br>`start_date`＊:文本<br>`end_date`＊:文本 | `vehicle_device_data`<br>partner token / REST | **需确认**<br>获批合作伙伴、partner token、仅北美；申请历史报告并非立即生成。 |
| `vehicle_service_data`<br>**查询车辆服务状态**<br>“查一下这辆车的维修服务状态” | `GET /api/1/vehicles/{vin}/service_data` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>车辆维护状态。 |
| `vehicle_service_history`<br>**查询历史维修记录**<br>“查一下这辆车已完成的维修记录” | `GET /api/1/vehicles/{vin}/service_history` | `vin`:文本<br>`page`:整数<br>`per_page`:整数 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>已完成维修；每页 1–50 条；按 next 翻页并按 visit ID 去重；受持有时间限制。 |
| `vehicle_service_history_visit`<br>**查询指定维修详情**<br>“查看我选中的那次维修详情” | `GET /api/1/vehicles/{vin}/service_history/{service_visit_id}` | `vin`:文本<br>`service_visit_id`＊:整数 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>需有效 service_visit_id；费用可能仅最终开票后出现，并受付款人或车主权限限制。 |
| `vehicle_signed_command`<br>**提交已签名车辆命令消息**<br>“不提供语音入口” | `POST /api/1/vehicles/{vin}/signed_command` | `vin`:文本<br>`routable_message`＊:文本 | `vehicle_cmds, vehicle_charging_cmds, vehicle_device_data`<br>用户 token / 内部签名 | **内部传输，不暴露**<br>仅内部传输；必须使用真实签名，不接受模型编造签名。 |
| `vehicle_vehicle_data`<br>**查询车辆实时数据**<br>“查一下车子现在的电量和位置” | `GET /api/1/vehicles/{vin}/vehicle_data` | `vin`:文本<br>`endpoints`:文本 | `vehicle_device_data, vehicle_location`<br>用户 token / REST | **可请求**<br>实时访问可能失败或需唤醒；位置需 location_data 和位置权限；隐藏位置的共享车辆不会返回位置。 |
| `vehicle_vehicle_data_cached`<br>**查询缓存车辆数据**<br>“不唤醒车辆，看看最近缓存的电量” | `GET /api/1/vehicles/{vin}/vehicle_data_cached` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>不会唤醒车辆；可能已过时数小时；检查时间戳；不含位置、驾驶状态和媒体信息。 |
| `vehicle_release_notes`<br>**查询车辆软件发行说明**<br>“看看本次车辆软件更新有什么变化” | `GET /api/1/vehicles/{vin}/release_notes` | `vin`:文本<br>`staged`:开关<br>`language`:整数 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>区分已安装 / 待安装固件和语言。 |
| `vehicle_wake_up`<br>**唤醒车辆**<br>“唤醒我的车” | `POST /api/1/vehicles/{vin}/wake_up` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>唤醒会消耗待机电量；唤醒请求被接受不代表立即在线。 |
| `vehicle_fleet_telemetry_config_get`<br>**查询车辆遥测配置**<br>“查看这辆车当前的遥测配置” | `GET /api/1/vehicles/{vin}/fleet_telemetry_config` | `vin`:文本 | `vehicle_device_data, vehicle_location`<br>用户 token / REST | **可请求**<br>synced=true 才表示车辆已采用配置。 |
| `vehicle_fleet_telemetry_config_delete`<br>**删除车辆遥测订阅配置**<br>“停止这辆车向应用发送遥测” | `DELETE /api/1/vehicles/{vin}/fleet_telemetry_config` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **需确认**<br>停止该应用的车辆遥测订阅；不删除车辆用户数据。 |
| `vehicle_fleet_telemetry_errors`<br>**查询车辆遥测错误**<br>“查看这辆车最近的遥测传输错误” | `GET /api/1/vehicles/{vin}/fleet_telemetry_errors` | `vin`:文本 | `vehicle_device_data, vehicle_location`<br>用户 token / REST | **可请求**<br>指定车辆最近遥测错误。 |
| `vehicle_fleet_telemetry_config_create`<br>**创建或更新车队遥测配置**<br>“把我提供的遥测服务器配置应用到所选车辆” | `POST /api/1/vehicles/fleet_telemetry_config` | `vins`＊:列表<br>`config`＊:对象 | `vehicle_device_data, vehicle_location`<br>用户 token / 签名代理 | **需确认**<br>使用签名代理；一次一请求；检查 skipped_vehicles；需应用钥匙、兼容硬件和固件。 |
| `vehicle_fleet_telemetry_config_jws`<br>**提交签名遥测配置**<br>“不提供语音入口” | `POST /api/1/vehicles/fleet_telemetry_config_jws` | `vins`＊:列表<br>`token`＊:文本 | `vehicle_device_data, vehicle_location`<br>用户 token / 内部签名 | **内部传输，不暴露**<br>仅内部签名传输；优先通过官方代理生成签名，不作为口语功能。 |
| `vehicle_fleet_status`<br>**批量查询车辆配对和遥测兼容状态**<br>“检查这些车辆是否完成应用公钥配对” | `POST /api/1/vehicles/fleet_status` | `vins`＊:列表 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>POST 查询；可检查协议需求、钥匙配对和遥测兼容状态；不发送车辆控制。 |

### 车辆规格与企业管理（8 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `vehicle_options`<br>**查询车辆选装配置**<br>“查一下这辆车的选装配置” | `GET /api/1/dx/vehicles/options` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>选装配置明细；中国站文档标注尚未开放，以实际区域权限为准。 |
| `vehicle_enterprise_payer`<br>**修改企业车辆付款方**<br>“把这辆企业车辆的充电付款方设为我指定的账户” | `POST /api/1/dx/enterprise/v1/{vin}/payer` | `vin`:文本<br>`account_id`:文本<br>`federation_id`:文本<br>`role`＊:文本[CHARGING / SUBSCRIPTION] | `enterprise_management`<br>用户 token / REST | **需确认**<br>企业权限及 enterprise_management；CHARGING / SUBSCRIPTION；account_id 与 federation_id 必须二选一；需确认；204 空响应仅表示受理，未证明付款方已经生效。企业需有效付款方式。 |
| `vehicle_enterprise_roles`<br>**查询企业车辆角色与付款方**<br>“查一下这辆企业车辆的车主驾驶员和付款方” | `GET /api/1/dx/enterprise/v1/{vin}/roles` | `vin`:文本 | `user_data, enterprise_management`<br>用户 token / REST | **可请求**<br>企业权限；同时需要 user_data 与 enterprise_management；查询车主、驾驶员和付款方。 |
| `vehicle_pricing`<br>**查询车型配置价格**<br>“查一下美国市场 Model Y 的配置价格” | `POST /api/1/dx/vehicles/pricing` | `market`＊:文本[US / CA / MX / PR / GB / DE / FR / NO / NL / SE / DK / FI / IT / ES / PT / AT / CH / IE / IS / CZ / PL / RO / GR / HR / SI / HU / AU / NZ / AE]<br>`model`＊:文本[ms / m3 / mx / my / ct]<br>`language`＊:文本 | `vehicle_pricing_info`<br>partner token / REST | **可请求**<br>partner token + vehicle_pricing_info；POST 查询；官方 market 枚举目前不包含 CN，语言须与市场匹配；不购买车辆或升级。 |
| `vehicle_eligible_subscriptions`<br>**查询可订阅项目及价格**<br>“查询这辆车可订阅的项目” | `GET /api/1/dx/vehicles/subscriptions/eligibility` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>仅查询有资格购买的订阅项目和价格；不是已订阅状态，不会购买或开通订阅。 |
| `vehicle_eligible_upgrades`<br>**查询可购买升级及价格**<br>“看看这辆车有哪些可购买的升级” | `GET /api/1/dx/vehicles/upgrades/eligibility` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>仅查询可购买升级和价格；不会购买或安装升级。 |
| `vehicle_warranty_details`<br>**查询车辆保修详情**<br>“看看这辆车还剩哪些保修” | `GET /api/1/dx/warranty/details` | `vin`:文本 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>查询授权车辆的保修详情。 |
| `vehicle_specs`<br>**查询车辆销售规格及电池估计**<br>“查询这辆车的销售规格及可用的电池估计” | `GET /api/1/vehicles/{vin}/specs` | `vin`:文本 | `vehicle_specs`<br>partner token / REST | **可请求**<br>partner token + vehicle_specs；每次成功返回 0.10 美元；无需车主授权；电池容量与健康度为估计值，可能为空。 |

### 能源产品（16 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `energy_backup`<br>**设置 Powerwall 备用电量**<br>“把家里 Powerwall 备用电量设为百分之二十” | `POST /api/1/energy_sites/{energy_site_id}/backup` | `energy_site_id`＊:整数<br>`backup_reserve_percent`＊:整数[0–100] | `energy_cmds`<br>用户 token / REST | **需确认**<br>备用电量百分比 0–100。 需账户拥有已授权的相应能源产品。 |
| `energy_off_grid_vehicle_charging_reserve`<br>**设置离网车辆充电备用电量**<br>“把离网车辆充电备用比例设为百分之四十” | `POST /api/1/energy_sites/{energy_site_id}/off_grid_vehicle_charging_reserve` | `energy_site_id`＊:整数<br>`off_grid_vehicle_charging_reserve_percent`＊:整数[0–100] | `energy_cmds`<br>用户 token / REST | **需确认**<br>离网时保留给车辆充电的电量百分比 0–100。 需账户拥有已授权的相应能源产品。 |
| `energy_operation`<br>**设置能源站点运行模式**<br>“把 Powerwall 切换为按分时电价控制” | `POST /api/1/energy_sites/{energy_site_id}/operation` | `energy_site_id`＊:整数<br>`default_real_mode`＊:文本[autonomous / self_consumption] | `energy_cmds`<br>用户 token / REST | **需确认**<br>autonomous 为分时电价控制；self_consumption 为自发自用。 需账户拥有已授权的相应能源产品。 |
| `energy_storm_mode`<br>**切换风暴防护**<br>“开启 Powerwall 风暴防护” | `POST /api/1/energy_sites/{energy_site_id}/storm_mode` | `energy_site_id`＊:整数<br>`enabled`＊:开关 | `energy_cmds`<br>用户 token / REST | **需确认**<br>产品和所在地区必须支持 Storm Watch。 需账户拥有已授权的相应能源产品。 |
| `energy_grid_import_export`<br>**设置电网充放电规则**<br>“设置太阳能安装后的电网充电和馈电规则” | `POST /api/1/energy_sites/{energy_site_id}/grid_import_export` | `energy_site_id`＊:整数<br>`disallow_charge_from_grid_with_solar_installed`:开关<br>`customer_preferred_export_rule`:文本[battery_ok / pv_only / never] | `energy_cmds`<br>用户 token / REST | **需确认**<br>出口规则 battery_ok / pv_only / never；业务成功码为 response.code=204。 需账户拥有已授权的相应能源产品。 |
| `energy_time_of_use_settings`<br>**设置分时电价方案**<br>“把我提供的分时电价方案应用到能源站点” | `POST /api/1/energy_sites/{energy_site_id}/time_of_use_settings` | `energy_site_id`＊:整数<br>`tou_settings`＊:对象 | `energy_cmds`<br>用户 token / REST | **需确认**<br>复杂费率 JSON；至少一个 season；仅基本结构本地校验，完整合法性由 Tesla 判断。 需账户拥有已授权的相应能源产品。 |
| `energy_live_status`<br>**查询能源实时状态**<br>“看看家里太阳能和 Powerwall 当前功率” | `GET /api/1/energy_sites/{energy_site_id}/live_status` | `energy_site_id`＊:整数 | `energy_device_data`<br>用户 token / REST | **可请求**<br>功率单位 W，电量单位 Wh。 需账户拥有已授权的相应能源产品。 |
| `energy_site_info`<br>**查询能源站点信息**<br>“查一下家里的能源站点配置” | `GET /api/1/energy_sites/{energy_site_id}/site_info` | `energy_site_id`＊:整数 | `energy_device_data`<br>用户 token / REST | **可请求**<br>设备组成、设置和可用能力。 需账户拥有已授权的相应能源产品。 |
| `energy_site_status`<br>**查询能源站点状态**<br>“看看 Powerwall 电量和风暴模式状态” | `GET /api/1/energy_sites/{energy_site_id}/site_status` | `energy_site_id`＊:整数 | `energy_device_data`<br>用户 token / REST | **可请求**<br>摘要状态；完整实时功率与电网状态使用 live_status。 需账户拥有已授权的相应能源产品。 |
| `energy_backup_time_remaining`<br>**查询备用供电剩余时间**<br>“停电后 Powerwall 还能供电多久” | `GET /api/1/energy_sites/{energy_site_id}/backup_time_remaining` | `energy_site_id`＊:整数 | `energy_device_data`<br>用户 token / REST | **可请求**<br>单位小时；42 表示无负荷这一特殊状态；离线可能返回 408。 需账户拥有已授权的相应能源产品。 |
| `energy_charger_live_status`<br>**查询 Wall Connector 实时状态**<br>“查一下家里 Wall Connector 的状态” | `GET /api/1/energy_sites/{energy_site_id}/charger_live_status` | `energy_site_id`＊:整数 | `energy_device_data`<br>用户 token / REST | **可请求**<br>需要站点下存在受支持的 Wall Connector / Wall Box。 需账户拥有已授权的相应能源产品。 |
| `energy_tariff_rate`<br>**查询能源站点配置的电价方案**<br>“查一下家里能源站点配置的电价方案” | `GET /api/1/energy_sites/{energy_site_id}/tariff_rate` | `energy_site_id`＊:整数 | `energy_device_data`<br>用户 token / REST | **可请求**<br>返回站点配置的套餐、时段及购售电价，不是通用实时电价查询；Tesla Electric 允许空的 200 响应，不能解读成零电价；无 Gateway 可返回 400。 需账户拥有已授权的相应能源产品。 |
| `energy_backup_history`<br>**查询备用供电历史**<br>“查看这个月的停电备用供电记录” | `GET /api/1/energy_sites/{energy_site_id}/calendar_history` | `energy_site_id`＊:整数<br>`kind`＊:文本[backup]<br>`start_date`＊:文本<br>`end_date`＊:文本<br>`period`＊:文本<br>`time_zone`＊:文本 | `energy_device_data`<br>用户 token / REST | **可请求**<br>离网事件时长单位秒。 需账户拥有已授权的相应能源产品。 |
| `energy_energy_history`<br>**查询能源流量历史**<br>“查看昨天太阳能发电和家庭用电记录” | `GET /api/1/energy_sites/{energy_site_id}/calendar_history` | `energy_site_id`＊:整数<br>`kind`＊:文本[energy]<br>`start_date`＊:文本<br>`end_date`＊:文本<br>`period`＊:文本<br>`time_zone`＊:文本 | `energy_device_data`<br>用户 token / REST | **可请求**<br>按时间段聚合，电量单位 Wh。 需账户拥有已授权的相应能源产品。 |
| `energy_charge_history`<br>**查询能源站点充电历史**<br>“查看家用充电设备昨天的充电记录” | `GET /api/1/energy_sites/{energy_site_id}/telemetry_history` | `energy_site_id`＊:整数<br>`kind`＊:文本[charge]<br>`start_date`＊:文本<br>`end_date`＊:文本<br>`time_zone`＊:文本 | `energy_device_data`<br>用户 token / REST | **可请求**<br>Wall Connector 充电历史，电量单位 Wh。 需账户拥有已授权的相应能源产品。 |
| `energy_products`<br>**查询账户下车辆和能源产品**<br>“列出我账户里的车辆和家庭能源设备” | `GET /api/1/products` | 无 | `vehicle_device_data, energy_device_data`<br>用户 token / REST | **可请求**<br>产品清单包含车辆与能源产品，可据此取得 energy_site_id。 |

### 充电（3 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `charging_history`<br>**查询充电历史**<br>“查一下这辆车最近的充电记录” | `GET /api/1/dx/charging/history` | `vin`:文本<br>`startTime`:文本<br>`endTime`:文本<br>`pageNo`:整数<br>`pageSize`:整数<br>`sortBy`:文本<br>`sortOrder`:文本 | `vehicle_charging_cmds`<br>用户 token / REST | **可请求**<br>分页结果；中国站文档标注尚未开放，以实际区域权限为准。 |
| `charging_invoice`<br>**下载充电账单 PDF**<br>“下载这笔充电记录的账单” | `GET /api/1/dx/charging/invoice/{id}` | `id`＊:文本 | `vehicle_charging_cmds`<br>用户 token / REST | **可请求**<br>返回 PDF；id 来自充电历史 invoices.contentId。 |
| `charging_sessions`<br>**查询商业车队充电会话**<br>“查一下公司车队上周的充电会话” | `GET /api/1/dx/charging/sessions` | `vin`:文本<br>`date_from`:文本<br>`date_to`:文本<br>`limit`:整数<br>`offset`:整数 | `按 token 权限`<br>商业车队凭据 / REST | **可请求**<br>商业车队专用；使用 ApiClientId / ApiClientKey；中国站文档标注尚未开放。 |

### 账户（3 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `account_orders`<br>**查询 Tesla 订单**<br>“查一下我的 Tesla 订单” | `GET /api/1/users/orders` | 无 | `vehicle_device_data`<br>用户 token / REST | **可请求**<br>查询已授权账户的活跃订单，不是当前订阅清单，不能据此证明 FSD 已开通。 |
| `account_me`<br>**查询账户个人信息**<br>“查看当前授权的 Tesla 账户信息” | `GET /api/1/users/me` | 无 | `user_data`<br>用户 token / REST | **可请求**<br>访问已授权账户的个人摘要。 |
| `account_region`<br>**查询账户车辆所属区域**<br>“看看我的 Tesla 账户应该连接哪个区域” | `GET /api/1/users/region` | 无 | `vehicle_device_data, vehicle_location, vehicle_charging_cmds, vehicle_cmds, energy_cmds, energy_device_data, user_data`<br>用户 token / REST | **可请求**<br>无需参数；根据当前用户 token 返回 Fleet 区域。 |

### 合作伙伴（4 项）

| 目录 ID / 中文功能与说法 | HTTP 方法与路径 | 参数 | 权限 / 传输 | 状态与限制 |
|---|---|---|---|---|
| `partner_register`<br>**注册合作伙伴域名**<br>“在所选区域注册我提供的应用域名” | `POST /api/1/partner_accounts` | `domain`＊:文本 | `按 token 权限`<br>partner token / REST | **需确认**<br>partner token；域名、公钥和 allowed origins 根域需匹配；每个区域分别注册。 |
| `partner_public_key`<br>**查询合作伙伴公钥**<br>“检查这个应用域名登记的公钥” | `GET /api/1/partner_accounts/public_key` | `domain`＊:文本 | `vehicle_device_data, vehicle_cmds`<br>partner token / REST | **可请求**<br>partner token；检查注册域名对应的公钥与应用信息。 |
| `partner_fleet_telemetry_errors`<br>**查询应用遥测错误**<br>“查看整个应用的车队遥测错误” | `GET /api/1/partner_accounts/fleet_telemetry_errors` | 无 | `vehicle_device_data`<br>partner token / REST | **可请求**<br>partner token；应用级最近遥测配置错误。 |
| `partner_fleet_telemetry_error_vins`<br>**查询发生遥测错误的车辆**<br>“列出这个应用遥测出错的车辆” | `GET /api/1/partner_accounts/fleet_telemetry_error_vins` | 无 | `vehicle_device_data`<br>partner token / REST | **可请求**<br>partner token；应用级存在遥测错误的 VIN 清单。 |

## 复杂参数与结果判定

导航分享 `value`、日历 `calendar_data`、遥测 `config` 和分时费率 `tou_settings` 均有专门格式。目录提供已公开的参数结构，不等于能仅靠一句话生成所有第三方地点引用或完整电价合同。

遥测配置 `config` 至少包含 `hostname`、`ca`、`port`；按需提供 `fields`、`alert_types`、`exp`、`delivery_policy`。字段采样规则包括 `interval_seconds`，部分新字段要求更高车辆固件。需要部署独立遥测接收服务器；注册接口不会自动建立该服务。老款车辆、Intel 车型或未满足固件要求的车辆可能被拒绝，应逐辆报告原因。

分时费率 `tou_settings.tariff_content_v2` 至少应提供非空 `seasons`；可包括币种、费率和时段等官方结构。时段不能遗漏或重叠，价格与时段需要对应；本地只校验公开的基本结构和范围，最终由 Tesla 校验完整费率。禁止把空对象当作有效费率方案提交。

车辆命令以 Tesla 业务结果为准。能源设置通常要求 `response.code=201`；电网充放电设置要求 `response.code=204`；分时电价响应采用 `response.response.code=201`。状态码不匹配时不能报告操作成功。Tesla Electric 费率查询的合法空响应单独处理。

**remote_boombox 当前明确不可执行。** 官方车辆代理没有实现此命令；不能用 REST 当作绕过签名协议的兜底。目录保留其定义和限制，是为了完整追踪官方清单，程序必须在发请求前返回不可用原因。

## 常用查询细项

以下问题复用对应查询接口，不按每一种问法重复计算官方接口数。只能回答实际返回的字段；缺少数据时应说明限制。

| 查询内容 | 口语示例 | 数据与限制 |
|---|---|---|
| 静态配置 | “查询车辆配置”“我的车是什么颜色”“重新查询车辆配置” | 读取配置；PG 可用时缓存最长 24 小时，重新查询绕过缓存。 |
| 车内外温度 | “现在车内和车外分别多少度？” | 先读实时数据；车辆未响应时仅报告有时间的历史记录，不自动唤醒或开空调。 |
| 空调设定 | “主驾和副驾分别设了多少度？空调开着吗？” | 目标设定不等于实际气温；只查询不设温。 |
| 电量与续航 | “现在电量多少？还可以跑多远？” | 明确实时或历史来源；缓存须说明记录时间。 |
| 充电情况 | “在充电吗？功率多少？还要多久充满？” | 状态、功率和预计时间以实际返回为准。 |
| 充电上限 | “充电上限设为多少？” | 当前设置值不等于电池实际电量。 |
| 胎压 | “四个轮胎的胎压多少？” | 只报告车辆返回的各轮数值，缺失不猜测。 |
| 车门、车窗与门锁 | “车门和车窗关好了吗？” | 读取状态不等于可以逐门、逐窗控制。 |
| 车辆位置 | “我的车在哪里？” | 需要实时位置和位置授权；历史缓存不能当作当前位置。 |
| 近期告警 | “查看车辆最近的告警。” | 告警列表不等同于完整维修诊断。 |
| 维护与保修 | “查看已完成维修记录。”“还剩哪些保修？” | 记录及费用受车辆持有时间和账户访问权限限制。 |
| 软件说明 | “这次更新有什么变化？” | 仅查询说明，不下载或安装软件。 |
| 应用钥匙配对 | “检查车辆是否完成应用公钥配对。” | 配对结果不证明所有控制接口可用。 |
| 可选订阅和升级 | “查询车辆可订阅的项目。”“有哪些可购买升级？” | 是购买资格，不是当前已购权益，不会购买。 |

## 不支持或不能互相替代的操作

- 单个车窗、左侧或右侧车窗、任意开度没有对应参数，不能改为整体通风执行；四窗通风和全部关闭均需确认。
- 全部关窗需要本次 Live 浏览器提供新的用户位置；定位被拒绝、超时或不受支持时不发送操作，不使用车辆坐标代替。
- 整车解锁不等于物理打开指定车门；锁车不等于电动关闭车门。
- 开启哨兵不提供本项目中的实时摄像头画面。
- 当前目录没有任意雨刷、任意空调风量、持续大灯开关或车辆自动转向的语音工具。
- 媒体播放/暂停是状态切换，HomeLink 是触发动作；不能保证反复调用仍保持某个单一状态。
- 订单、配置代码与可订阅资格不能证明当前 FSD 订阅；直接询问电池健康或衰减时，当前语音路径不会用电量、续航推断结果。
- 查询成功不能报告控制已完成；搜索成功不能报告导航已发送；导航回执也不能替代车机路线核对。
- 删除车辆用户数据、创建/修改/重置/清除 PIN 不开放；使用已有 PIN 停用家长控制或限速模式不更改 PIN，但仍需确认。

## 非 Tesla 附加集成

| 集成 | 口语示例 | 条件与边界 |
|---|---|---|
| 百度地点搜索与导航组合 | “找南京市咖啡店。” → “导航到第一家。” | 配置百度 Web 服务权限；明确行政区时限定范围，附近搜索需要车辆实时位置。搜索与导航分两步，候选只在同次会话内有效。 |
| Home Assistant | “查询后大门状态。”“打开后大门。”“关闭后大门。” | 配置 Home Assistant 和对应实体；不是 Tesla 原生车辆接口。 |

## 实现依据

- [Fleet API 目录](../app/services/tesla_fleet_catalog.py)：官方端点、参数、授权范围及排除项。
- [工具分发与语义校验](../app/services/router_engine.py)：分类、只读/控制边界和完整意图校验。
- [语音直达处理](../app/services/voice_actions.py)：常用查询、设温、车窗及受控操作。
- [可选静态资料缓存](../app/services/fleet_cache.py)：PostgreSQL 白名单静态字段、24 小时上限与主动刷新。
- [导航会话](../app/services/navigation_session.py)：候选保存、按序号选择、明确坐标与防止重复提交。
- [Fleet 执行与确认](../app/services/tesla_fleet.py)：保存待确认参数、一次性确认和业务结果检查。

这些统计描述源码定义，不是实车逐项通过的承诺。数据来源、是否使用缓存、回执与最终状态应在每次调用中分别说明。
