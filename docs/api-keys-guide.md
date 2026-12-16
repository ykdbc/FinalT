# API Key 与第三方凭据获取指南

本指南说明如何获取 FinalT 运行所需的全部第三方凭据：

1. **OpenAI API Key**（必填，用于 Live 实时语音与文本规划）
2. **百度地图服务端 AK**（导航与多点顺路规划必填）
3. **Tesla Fleet API 凭据与虚拟钥匙**（查车与控车必填）
4. **Home Assistant 令牌**（可选，用于联动智能家居/车库门）

---

## 1. OpenAI API Key（Live 实时语音 & 文本模型）

1. 打开 [OpenAI Platform](https://platform.openai.com/) 并登录开发者账号。
2. 前往 **Billing** 绑定支付方式并充值（OpenAI API 与 ChatGPT 网页会员账单独立，需单独开通 API 额度）。
3. 前往 **API Keys** 点击 **Create new secret key**，复制生成的 `sk-...` 密钥。
4. 填入 `.env` 或网页配置面板：
   - `OPENAI_BASE_URL`：官方默认 `https://api.openai.com/v1`（如使用兼容中转接口，填写对应 HTTPS 地址）
   - `OPENAI_API_KEY`：刚复制的密钥
   - `LIVE_MODEL`：默认 `gpt-live-1.1`
   - `LIVE_VOICE`：默认 `marin`

> **进阶（可选拆分文本模型）**：如果想把实时语音接口与后台文本规划接口分开，可同时填写 `TEXT_BASE_URL`、`TEXT_API_KEY`、`LIVE_BACKEND_MODEL`、`ROUTER_MODEL`；不填则默认复用 `OPENAI_*` 配置。

---

## 2. 百度地图服务端 AK（导航、POI 搜索与实时路况）

1. 打开 [百度地图开放平台](https://lbsyun.baidu.com/) 登录并完成个人/企业实名认证。
2. 进入 **控制台 → 应用管理 → 我的应用 → 创建应用**。
3. 填写应用名称，**应用类型必须选择「服务端」**（不要选浏览器端或 Android/iOS）。
4. 勾选以下服务权限：
   - 地点检索（Place API v2 / v3）
   - 地点输入提示（Place Suggestion）
   - 逆地理编码（Geocoding）
   - 驾车路线规划（DirectionLite v1 & Direction v2）
5. **IP 白名单**：生产服务器建议填写你的服务器公网 IP；本地调试可临时填 `0.0.0.0/0`。
6. 提交后复制 **访问应用（AK）**，填入 `BAIDU_MAP_AK`。

---

## 3. Tesla Fleet API 凭据、公钥托管与车辆配对

Tesla 官方 Fleet API 要求拥有一个**带有效 HTTPS 证书的域名**用于托管应用公钥与 OAuth 回调。

### 步骤 A：注册 Tesla 开发者应用
1. 打开 [Tesla Developer Portal](https://developer.tesla.com/) 登录你的 Tesla 账号，创建应用（Application）。
2. 在应用表单中填写：
   - **Allowed Origin URL**：`https://你的域名`
   - **Allowed Redirect URI**：`https://你的域名/auth/tesla/callback`
   - **Allowed Returned URL**：`https://你的域名`
3. 勾选权限（Scopes）：
   - `openid`、`offline_access`
   - `vehicle_device_data`、`vehicle_location`、`vehicle_cmds`、`vehicle_charging_cmds`
4. 创建完成后记录 **`Client ID`** 与 **`Client Secret`**，填入 `TESLA_CLIENT_ID`、`TESLA_CLIENT_SECRET`，并将 `TESLA_REDIRECT_URI` 设为 `https://你的域名/auth/tesla/callback`。
5. 按车辆所在区域填写接口地址：
   - **中国大陆**：
     - `TESLA_API_URL='https://fleet-api.prd.cn.vn.cloud.tesla.cn'`
     - `TESLA_AUTH_URL='https://auth.tesla.cn/oauth2/v3'`
   - **北美 / 亚太海外**：
     - `TESLA_API_URL='https://fleet-api.prd.na.vn.cloud.tesla.com'`
     - `TESLA_AUTH_URL='https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3'`

### 步骤 B：生成并托管应用公钥（虚拟钥匙必需）
1. 在服务器生成 EC P-256 密钥对：
   ```bash
   openssl ecparam -name prime256v1 -genkey -noout -out private-key.pem
   openssl ec -in private-key.pem -pubout -out public-key.pem
   ```
2. 通过 Nginx 将 `public-key.pem` 托管在：
   ```text
   https://你的域名/.well-known/appspecific/com.tesla.3p.public-key.pem
   ```
   确认外部可直接匿名访问并返回 PEM 公钥内容（无需登录）。

### 步骤 C：部署 Tesla Vehicle Command Proxy（签名控车必需）
1. 2024 年后的 Tesla 车辆发送控车命令需通过官方签名代理 [tesla-http-proxy](https://github.com/teslamotors/vehicle-command) 签名。
2. 按官方说明使用步骤 B 的 `private-key.pem` 启动本地代理（例如监听 `https://127.0.0.1:4443`），并将地址与自签 CA 证书路径填入：
   - `TESLA_PROXY_URL='https://127.0.0.1:4443'`
   - `TESLA_PROXY_CA_CERT='/path/to/proxy-cert.pem'`

### 步骤 D：OAuth 登录选车 & 手机添加虚拟钥匙
1. 在 FinalT 网页右上角打开 **“接口与密钥配置”**，点击 **连接 Tesla 账号** 完成 OAuth 授权，系统会自动写入 `TESLA_ACCESS_TOKEN` / `TESLA_REFRESH_TOKEN`，并选择你的车辆 VIN。
2. 在手机浏览器打开 `https://www.tesla.com/_ak/你的域名`，跳转至 Tesla App，在车辆附近确认 **添加应用虚拟钥匙**。

更多生产环境 Nginx / Certbot 模板详见 [deploy/README.md](../deploy/README.md)。

---

## 4. Home Assistant 联动（可选）

如果希望语音联动家里的车库门/大门：
1. 登录你的 Home Assistant，点击左下角个人头像 → **安全（Security）→ 长期访问令牌（Long-Lived Access Tokens）→ 创建令牌**，填入 `HA_TOKEN`。
2. `HA_URL` 填写 Home Assistant 访问地址（如 `https://ha.your-domain.example.com`）。
3. `HA_GATE_ENTITY` 填写要控制的实体 ID（如 `cover.garage_door` 或 `button.gate_open`）。
