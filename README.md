# FinalT · Tesla GPT Live 车载实时语音助手

一个基于 **OpenAI Live 实时双工语音 + Tesla Fleet API + 百度地图** 构建的开源车载 AI 语音助手。支持连续自然对话、浏览器本地唤醒词「你好，金豆」、一句话多点顺路导航与多任务并行控车、车机休眠自动唤醒，以及跨会话个人偏好记忆。

> 进阶文档：[API Key 获取指南](docs/api-keys-guide.md) · [中文指令与接口清单](docs/voice-commands.md) · [生产部署与证书模板](deploy/README.md) · [日志与用量排查](deploy/LOGGING.md) · [完整更新日志](CHANGELOG.md)

---

## 核心特性

- **实时双工语音与弱网优化**：基于 WebSocket Live 协议，支持随时打断插话；下行采用 24 kHz IMA ADPCM 压缩与断流按序补包，显著降低公网移动网络下的卡顿与断音。
- **浏览器本地唤醒词与 3 分钟自动休眠**：内置轻量级 ONNX 语音唤醒模型（「你好，金豆」），待命阶段纯本地运行不消耗语音费用；对话超过 3 分钟无有效交互自动休眠回本地待命，再次喊「你好，金豆」自动重连 Live；半途唤醒时若检测到仍在未完成导航行程中，自动播报剩余路段实时路况。
- **一键全车体检（主动技能）**：说“检查一下车辆”即可一次并发查询车机告警（胎压/未关门窗/低电量/系统更新，无告警自动跳过）、锁车/停放时的车门/前后备箱/车窗锁止关闭状态、当前定位天气与驾驶影响，以及电量续航与实时充电进度/充满剩余时间。
- **导航后被动路况提醒**：语音发送导航到车机后，自动结合百度实时路况播报预计耗时与沿途拥堵/缓行路段。
- **一句话多点顺路导航 + 多任务并行**：例如*“帮我导航到杭州西湖 Apple Store，出发附近顺路买杯星巴克和肯德基，顺便把空调开到 23 度、主驾座椅加热开 1 档”*，后台自动并行执行控车与百度驾车实测绕行最优规划，并将结果直接发送到车机。
- **全量 Tesla Fleet API 能力边界识别与替代引导**：覆盖 72 项官方车控接口边界，遇到官方不支持的指令（如常亮/关闭大灯、单扇车窗、单侧关空调、按歌名点播、座椅移动、雨刮/后视镜等）不再误调用近似接口或报错，而是简短解释限制并主动询问是否执行官方替代方案（如改关全车空调、四窗通风、闪灯寻车等）。
- **车机休眠自动唤醒**：查询车况或控车遇到 HTTP 408 休眠时，自动语音提示并触发 `/wake_up` 轮询等待上线，上线后自动重试并直接播报实时结果。
- **跨会话长期记忆**：支持直接口头记住常用地点别名（如“家”“公司”）和个人用车习惯（如默认空调温度、座椅加热档位），跨天重连依然有效。
- **通用聊天与联网检索**：日常科普与聊天直接回答，时效信息自动调用网页搜索并附带可点击来源。
- **可观测性**：内置单轮全链路耗时拆解日志（决策 / 工具 / 唤醒 / 播报）与模型 Token / 语音时长用量统计。

---

## 目录结构

```text
FinalT/
├── app/
│   ├── api/            # WebSocket Live 桥接、认证、配置、Tesla OAuth 与日志流路由
│   ├── core/           # 配置管理、安全鉴权、日志总线、Live 追踪与用量统计
│   └── services/       # Tesla Fleet、百度地图、多点行程规划、长期记忆与工具路由
├── web/                # 前端单页应用（Three.js 线框球、本地唤醒词 Worker、音频播放）
├── deploy/             # Nginx、systemd、Certbot 与可选 PostgreSQL 缓存部署模板
├── docs/               # 中文指令与接口能力清单
├── scripts/            # 版本发布同步、转写与用量统计脚本
├── tests/              # 600+ 项 Python 单元测试与前端回归测试
├── .env.example        # 环境变量配置模板
├── requirements.txt    # 核心依赖（锁版本见 requirements-lock.txt）
└── run.py              # 本地开发启动入口
```

---

## 从源码安装与本地调试

### 1. 环境要求

- **Python 3.12+**（推荐 3.12）
- **Node.js 20+**（仅运行前端测试 `tests/test_frontend.js` 时需要）
- **API 凭据**：
  - OpenAI API Key（支持 Live 语音与 Responses API）
  - 百度地图服务端 AK（用于 POI 搜索与驾车路线规划）
  - Tesla Developer Fleet API 应用凭据（用于读取车况与发送导航/控车指令）

### 2. 拉取源码并安装依赖

```bash
git clone https://github.com/ykdbc/FinalT.git
cd FinalT

# 创建并激活虚拟环境
python3 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1

# 安装锁定依赖（推荐，确保版本一致）
pip install -r requirements-lock.txt
```

### 3. 准备配置文件

```bash
cp .env.example .env
```

按需编辑 `.env`（也可留空，启动后直接在网页的 **“接口与密钥配置”** 面板中填写并保存）。各项 Key 与 Tesla 虚拟钥匙申请步骤详见 [API Key 获取指南](docs/api-keys-guide.md)。

### 4. 启动本地服务

```bash
python run.py
```

默认监听 `http://127.0.0.1:8000`。

1. 首次启动会在项目根目录自动生成 `.access-token` 文件，并在终端打印一次性访问码（**请勿提交或泄露 `.access-token` 与 `.env`**）。
2. 在浏览器打开 `http://127.0.0.1:8000`，输入访问码登录。
3. 在页面右上角 **“接口与密钥配置”** 中填入 OpenAI、百度地图与 Tesla 凭据。
4. 点击页面中央线框球并允许麦克风权限即可开始对话。

> 浏览器安全策略要求麦克风权限只能在 `http://127.0.0.1`、`http://localhost` 或受信任的 **HTTPS** 域名下启用。局域网 IP 直接通过 HTTP 访问将无法调用麦克风。

### 5. 运行自动化测试

```bash
# 运行全部后端单元测试（620+ 用例，无需真实 API Key）
.venv/bin/python -m unittest discover -s tests

# 运行前端逻辑测试（需要 Node.js）
node --test tests/test_frontend.js

# 校验版本号与文档同步
python3 scripts/release.py --check
```

---

## 核心配置说明

| 配置项 | 必填 | 说明 |
| --- | --- | --- |
| `OPENAI_BASE_URL` / `OPENAI_API_KEY` | 是 | Live 实时语音上游地址与密钥 |
| `LIVE_MODEL` / `LIVE_VOICE` | 否 | 默认 `gpt-live-1.1` / `marin` |
| `TEXT_BASE_URL` / `TEXT_API_KEY` | 否 | 可选独立文本规划接口；留空则复用 `OPENAI_*` |
| `LIVE_BACKEND_MODEL` / `ROUTER_MODEL` | 否 | 后台工具规划与子路由模型 |
| `BAIDU_MAP_AK` | 导航必填 | 百度地图 Web 服务 API 服务端 AK |
| `TESLA_API_URL` / `TESLA_AUTH_URL` | 控车必填 | Tesla Fleet API 与 OAuth 地址（中国大陆与海外不同，见 `.env.example`） |
| `TESLA_CLIENT_ID` / `TESLA_CLIENT_SECRET` | 控车必填 | Tesla Developer 应用凭据 |
| `TESLA_REDIRECT_URI` | 控车必填 | OAuth 回调地址，如 `https://your-domain.example.com/auth/tesla/callback` |
| `TESLA_PROXY_URL` | 签名控车必填 | 本地或内网部署的 Tesla Vehicle Command Proxy 地址 |
| `TESLA_VIN` | 控车必填 | 目标车辆 VIN（OAuth 授权后可在页面自动拉取选择） |
| `HA_URL` / `HA_TOKEN` / `HA_GATE_ENTITY` | 否 | 可选 Home Assistant 联动（如远程开院门/车库门） |
| `FLEET_CACHE_DSN` | 否 | 可选 PostgreSQL 静态车辆资料缓存连接串 |

---

## 部署到自己的服务器（Linux 生产环境）

推荐使用 **Ubuntu / Debian + systemd + Nginx + Let's Encrypt HTTPS**，完整模板已放在 [`deploy/`](deploy/) 目录。

### 1. 准备运行目录与专用用户

```bash
sudo useradd -r -s /usr/sbin/nologin tesla-gpt
sudo mkdir -p /opt/tesla-gpt
sudo chown -R tesla-gpt:tesla-gpt /opt/tesla-gpt

# 拉取代码并安装依赖
sudo -u tesla-gpt git clone https://github.com/ykdbc/FinalT.git /opt/tesla-gpt
sudo -u tesla-gpt python3 -m venv /opt/tesla-gpt/.venv
sudo -u tesla-gpt /opt/tesla-gpt/.venv/bin/pip install -r /opt/tesla-gpt/requirements-lock.txt
sudo -u tesla-gpt cp /opt/tesla-gpt/.env.example /opt/tesla-gpt/.env
sudo chmod 600 /opt/tesla-gpt/.env
```

### 2. 配置 systemd 后台服务

```bash
sudo cp /opt/tesla-gpt/deploy/tesla-gpt.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tesla-gpt.service
sudo systemctl status tesla-gpt.service
```

服务默认仅监听 `127.0.0.1:18080`，由 Nginx 负责外部 HTTPS 终止与 WebSocket 转发。

### 3. 配置 Nginx 反向代理与 HTTPS 证书

1. 将 `deploy/nginx-bootstrap.conf` 与 `deploy/nginx-site.conf` 中的 `your-domain.example.com` 替换为你自己的域名。
2. 先启用 HTTP 引导配置并用 Certbot 签发证书，再切换至 `nginx-site.conf`（已针对 `/ws/live` 关闭缓冲并配置长连接超时）。
3. 将 Tesla Vehicle Command Proxy 所需的公钥文件放置在 `/.well-known/appspecific/com.tesla.3p.public-key.pem`（匿名可访问），并在手机 Tesla App 中打开 `https://www.tesla.com/_ak/你的域名` 完成车辆虚拟钥匙配对。

详细步骤、Nginx 调优参数、Certbot 自动续期以及可选的 PostgreSQL 缓存配置请直接查阅：
- [deploy/README.md — 生产部署、证书与 Tesla 配对详解](deploy/README.md)
- [deploy/LOGGING.md — 运行日志、转写复查与用量统计](deploy/LOGGING.md)

### 4. 常用运维与排查命令

```bash
# 查看实时服务日志（包含每轮 turn_timing 耗时拆解）
sudo journalctl -u tesla-gpt.service -f

# 查看访问码（首次启动自动生成）
sudo cat /opt/tesla-gpt/.access-token

# 升级代码并重启
cd /opt/tesla-gpt && sudo -u tesla-gpt git pull
sudo systemctl restart tesla-gpt.service
```

---

## 语音交互示例

| 场景 | 直接怎么说 |
| --- | --- |
| 一句话多点导航 + 控车 | “导航到杭州西湖 Apple Store，出发顺路买星巴克和肯德基，顺便把空调开到 23 度，主驾座椅加热 1 档” |
| 一键全车体检 | “检查一下车辆” / “帮我做个车况体检”（自动查告警、锁车门窗状态、定位天气驾驶影响、电量与充电进度） |
| 车况查询 | “查一下当前电量和续航” / “四轮胎压是多少” / “车窗和门都锁好了吗” |
| 车辆控制 | “打开空调调到 22 度” / “打开后备箱” / “四个车窗通风” / “闪一下灯” |
| 长期记忆 | “记住我家在杭州西湖区 XX 小区” / “记住我默认空调 22 度” / “导航回家” |
| 联网搜索 | “帮我查一下今天杭州的天气” / “查一下最新 Tesla FSD 国内进展” |

更多支持的中文指令与 Tesla 官方接口边界见 [docs/voice-commands.md](docs/voice-commands.md)。

---

## 安全与隐私提示

- `.env`、`.access-token`、`app/data/`（运行日志与个人长期记忆）均已加入 `.gitignore`，严禁提交至公开仓库。
- 涉及不可逆风险的 Tesla 接口（如清除用户数据、修改 PIN 码）在代码中保持永久禁用。
- 本地唤醒词模型与运行时遵循其原始开源协议，详见 [web/vendor/jindou-LICENSE.txt](web/vendor/jindou-LICENSE.txt)。

---

## 免责声明与开源协议

- **非官方声明**：本项目为独立的第三方开源软件，与 Tesla, Inc.、OpenAI 或百度公司无任何隶属、合作、背书或授权关系。
- **行车安全与使用风险**：本项目涉及语音识别、大模型推理、车辆远程状态查询与控制、导航及路况/天气提示，受网络延迟、模型识别误差及第三方接口限制影响，不能保证 100% 准确或实时。**驾驶期间请始终遵守当地交通法规，以实际道路环境、车辆仪表与车机界面为准，切勿因语音交互或操作页面分散驾驶注意力。**
- **责任豁免**：本软件严格按“现状（AS IS）”提供，不附带任何明示或暗示的适销性、特定用途适用性或无故障保证。因使用、修改、部署本项目或配置第三方服务（包括但不限于车辆操作后果、导航路线偏差、API 调用费用及第三方账号限制等）所产生的任何直接、间接、附带或衍生损失，项目作者及贡献者均不承担任何法律或经济责任。
- **开源协议**：本项目代码采用 [MIT License](LICENSE) 开源；内置本地唤醒词模型与运行时遵循其原始开源协议，详见 [web/vendor/jindou-LICENSE.txt](web/vendor/jindou-LICENSE.txt)。

---

## 版本记录

### v0.3.9 · 2026-12-21

- 深色主题语音光球同步升级为流动七彩线条，保留原有动态追光与边缘辉光效果

### v0.3.8 · 2026-12-21

- 浅色主题语音光球升级为流动七彩渐变线条并消除暗部黑线，深色主题保持经典电光蓝

### v0.3.7 · 2026-12-21

- 新增自动跟随浏览器与特斯拉车机日间/夜间明暗主题切换（prefers-color-scheme 实时同步），提供右上角三态切换（自动/浅色/深色），同步适配语音光球配色

### v0.3.6 · 2026-12-20

- FSD 渐进式多点导航：明确终点与模糊途经点并行处理，先发明确终点到车机并播报以便立刻起步，联网查到模糊途经点真名后自动用完整多点路线覆盖更新

### v0.3.5 · 2026-12-20

- 修复长句停顿被切轮次导致后台委托静默丢弃卡死的问题；新增模糊地点「全网查真名→百度精准规划导航」两段式自动接力；车况播报续航里程四舍五入为整数公里

### v0.3.4 · 2026-12-19

- 单轮多指令全并发执行与快指令先播报：独立车控/查询与导航并行执行不互相等待；多点路线规划放宽至最多5个途经点；更新天气查询提示语

### v0.3.3 · 2026-12-19

- 全量固定结构车况查询（空调/充电/版本/配置/离线缓存）及全部直连控车与多任务并发回执升级为 0ms 本地直报

### v0.3.2 · 2026-12-19

- 重构 Live 调度层为并发非阻塞任务（导航唤醒期间补充查车/控车并行不互杀），单点导航 NoReliableMatch 自动兜底选首位百度候选，全量车况查询（体检/位置/电量/胎压/门窗）全部 0ms 直报

### v0.3.1 · 2026-12-19

- 清除 _commentary 二次轮次截杀门禁，放宽车机唤醒超时至 60 秒，并忽略呼吸声/语气词噪音轮次打断

### v0.3.0 · 2026-12-19

- 修复导航唤醒或执行期间补充非导航话术（如顺便查车况、呼吸声）触发“语音连接已切换”并丢弃任务与播报的 Bug

### v0.2.9 · 2026-12-19

- 全车体检 0ms 直报、Tesla 控车偶发 500 自动重试、未绑车友好引导及放宽单点地名后缀匹配

### v0.2.8 · 2026-12-19

- 清除 live_backend 硬编码念经纬度的逻辑并改为中文地址零延迟直报，修复半途唤醒查路况 native_latitude 缺失回退

### v0.2.7 · 2026-12-19

- 修复全车体检 endpoints 分号未编码导致锁车状态与天气缺失的 Bug，并接入百度逆地理编码直接播报中文地址、不再念原始经纬度

### v0.2.6 · 2026-12-19

- 查车机/车辆状态一律直连 read_vehicle(checkup) 省去多余大模型往返，并禁止 Live 无数据时凭空接话

### v0.2.5 · 2026-12-19

- 修复联网找地点后误调 send_planned_trip 导致导航无响应并增加兜底自动导航；全量梳理 72 项 Tesla Fleet API 能力边界，禁止大灯/单窗/单侧空调等不支持指令的误调用并主动解释与询问替代方案；修复 WebSocket 断开竞态异常

### v0.2.4 · 2026-12-16

- 新增主动全车体检（read_vehicle checkup）：先查车机告警（无告警自动跳过），锁车/停放时必报车门、前后备箱与车窗锁止关闭状态，并发查当前定位天气及驾驶影响，最后播报电量续航与充电状态/充满剩余时间；新增被动导航路况提醒：发完导航后自动结合百度驾车实时路况播报预计耗时与拥堵路段；前端「你好，金豆」唤醒模式支持 3 分钟无有效对话自动休眠回本地待命，半途再次唤醒时自动检测行车状态并主动提醒未完成行程的剩余路况

完整历史版本记录见 [CHANGELOG.md](CHANGELOG.md)。
