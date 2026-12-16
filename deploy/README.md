# your-domain.example.com 部署模板

这些文件面向 Linux + systemd + nginx。应先检查服务器现有 nginx 的配置目录、二进制位置和服务名，只增加本域名的站点，保留其他站点。公网 TCP 80 用于 ACME 验证，443 用于 HTTPS；应用仅监听 `127.0.0.1:18080`。

## 应用与公钥

1. 创建独立系统用户 `tesla-gpt`，把应用安装到 `/opt/tesla-gpt`，在该目录建立 Python 虚拟环境并安装 `requirements-lock.txt`。不要上传本地 `.venv`。当前应用在项目目录原子更新 `.env`、保存 `.access-token`，因此项目目录暂由 `tesla-gpt` 用户所有。两个凭据文件均设为 `0600`，不要放进 Web 根目录、备份压缩包或日志。
2. `.env` 设置 `TESLA_REDIRECT_URI='https://your-domain.example.com/auth/tesla/callback'`。取得 Tesla 开发者凭据后再配置 `TESLA_CLIENT_ID` 与 `TESLA_CLIENT_SECRET`。服务已关闭启动时打印访问码及 Uvicorn 请求日志。
3. 公钥目录 `/var/lib/tesla-gpt/public`、ACME 目录 `/var/lib/tesla-gpt/acme` 需要 nginx 可读取/遍历；私钥目录 `/var/lib/tesla-gpt/keys` 设 `0700`，私钥设 `0600`，均由 `tesla-gpt` 所有。用 OpenSSL 生成 EC `prime256v1`（secp256r1）应用私钥，再导出 PEM 公钥为 `/var/lib/tesla-gpt/public/com.tesla.3p.public-key.pem`（`0644`）。已有私钥必须保留，不要重新生成覆盖。
4. 安装 `tesla-gpt.service` 到 `/etc/systemd/system/`，执行 `systemctl daemon-reload` 与 `systemctl enable --now tesla-gpt`。服务始终只信任来自本机的反向代理头；不要把 18080 暴露到公网。

当前应用按开发者后台选择的全部七项范围发起授权：`openid offline_access user_data vehicle_device_data vehicle_location vehicle_cmds vehicle_charging_cmds energy_device_data energy_cmds`。如已有 `TESLA_OAUTH_SCOPES` 配置，它会覆盖默认值，需同步为上述内容。修改范围后需重新连接 Tesla 账号并确认授权，已有令牌不会自动扩权。具体功能仍取决于应用实现和用户实际授予的权限。

读取电量、位置和超充站直接使用 `TESLA_API_URL`，留空默认中国区 `https://fleet-api.prd.cn.vn.cloud.tesla.cn`。实时电量查询收到 HTTP 408 时，仅尝试一次 `vehicle_data_cached`，可用时返回明确标注记录时间的上次电量；缓存没有当前位置，也不能代表当前实时数据。缓存不可用时提示在 Tesla App 中确认车辆在线后重试。其他实时错误不走缓存。控车与发送导航使用单独的 `TESLA_PROXY_URL`，必须先部署命令签名代理并完成车辆应用公钥配对；读取数据无需配置签名代理。应用不会因查询失败自动唤醒车辆或重试控车命令。

网页通过 `/ws/live` 连接 OpenAI GPT-Live，默认模型为 `gpt-live-1.1`，音色为 `marin`。保留 `OPENAI_API_KEY` 和官方 `OPENAI_BASE_URL`，Live 管理双向音频与插话，地名复听通过同一官方账户调用 `gpt-transcribe`。旧 `REALTIME_MODEL`、`REALTIME_VOICE` 不影响 Live 页面。

要独立接入文本模型，请在设置页同时填写 `TEXT_BASE_URL`（以 `/v1` 结尾的 HTTPS 地址）和 `TEXT_API_KEY`。切换地址时需同时填写该接口的密钥。设置 `LIVE_BACKEND_MODEL` 和 `ROUTER_MODEL` 为 `gpt-6.2-astra`。前者接收项目后端转发的 Live 工具委托，后者用于地点提取、路线选择、复杂车控和联网搜索。接口需支持 Responses 工具调用和网页搜索，以及 Chat Completions 结构化输出。保存后重新连接 Live。

独立文本接口可收到相关对话文字、地图候选、检索词和工具结果，音频和官方密钥仍只交给原语音服务。独立接口异常时不会自动改用官方密钥。两个文本接口字段都未设置的旧部署保留原有官方托管方式。

设置页提供 Live 的 Marin 及官方另列的 28 个音色。保存后需结束当前语音会话并重新连接。浏览器以 24 kHz 单声道 PCM16 持续采集和播放，保留静音；首次播放预留 120 ms 缓冲，音频按顺序完整播放，不再按队列长度裁掉音频。插话由 Live 处理。结束对话发送 `session.close`，服务器等待 `session.closed` 完成结算后释放连接。

支持 Media Session 的浏览器使用真实语音播放通道，媒体标题显示「Tesla AI 语音助手」。原生暂停或停止会结束语音会话并释放麦克风；不支持此能力的浏览器使用 Web Audio 播放。车机系统是否显示迷你播放器由浏览器与系统决定。

## 可选的 PostgreSQL 缓存

生产环境使用 PostgreSQL 16 和本机 Unix 套接字。服务进程以同名系统用户通过 peer 认证，不需要在应用项目中写数据库密码。使用专用实例时，设置 PostgreSQL 的 `listen_addresses = ''` 可关闭 TCP 监听。复用实例时保留其他业务的网络设置。

以数据库管理员身份在全新实例中执行以下初始化操作。数据库与角色已存在时先核对权限，跳过创建步骤。

```sql
CREATE ROLE "tesla-gpt" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 6;
CREATE DATABASE finalt;
REVOKE ALL ON DATABASE finalt FROM PUBLIC;
GRANT CONNECT ON DATABASE finalt TO "tesla-gpt";
\connect finalt
\i deploy/fleet-cache.sql
GRANT USAGE ON SCHEMA tesla_gpt_cache TO "tesla-gpt";
GRANT SELECT, INSERT, UPDATE, DELETE ON tesla_gpt_cache.query_cache TO "tesla-gpt";
```

安装依赖后，将 `20-fleet-cache.conf` 放入 `/etc/systemd/system/tesla-gpt.service.d/`，将 `finalt-cache-cleanup.service` 和 `finalt-cache-cleanup.timer` 放入 `/etc/systemd/system/`。运行 `systemctl daemon-reload`、`systemctl enable --now finalt-cache-cleanup.timer` 和 `systemctl restart tesla-gpt`。缓存最长 24 小时，计时从抓取开始，过期记录立即失效，定时任务每小时清理一次。移除该 drop-in 并重新加载、重启应用就能停用缓存。

车辆在线时先说“查询车辆配置”，再说“我的车是什么颜色”。离线时可连续两次询问“上次记录的车机版本是多少”。Tesla 返回有效字段且授权不变时，第二次查询的业务日志应显示 `postgres_cache`。历史版本单独缓存一小时。只用下列汇总检查保留期限，避免在终端打印车辆资料。

```sql
SELECT endpoint_id, count(*), max(expires_at - fetched_at) AS max_ttl
FROM tesla_gpt_cache.query_cache GROUP BY endpoint_id;
```

## 命令签名代理

生产环境使用 Tesla 官方 `tesla/vehicle-command` 容器，固定镜像摘要，仅发布到 `127.0.0.1:4443`。`tesla-gpt-command-proxy.service` 管理容器；已有 Fleet 应用私钥只读挂载，必须保留。应用配置：

```dotenv
TESLA_PROXY_URL='https://127.0.0.1:4443'
TESLA_PROXY_CA_CERT='/var/lib/tesla-gpt/proxy/tls-cert.pem'
```

代理使用本地 TLS 证书，应用通过上述 CA 文件验证，不关闭 TLS 校验。`tesla-gpt-proxy-tls-renew.timer` 每天检查证书，有效期不足 30 天时重新签发 90 天证书并重启代理；公网 HTTPS 仍由下方 Certbot 调度续期。

车主还需在手机 Tesla App 打开 `https://www.tesla.com/_ak/your-domain.example.com`，在车辆附近确认添加应用钥匙。账号 OAuth 授权不能替代这一步。Fleet 状态查询可验证 `key_paired_vins`；配对前不能确认签名控车已完成实车验证。

删除车辆数据，以及设置、修改、重置、清除 PIN 的接口不提供 Live 工具，底层调用也会拒绝。可能首次创建 PIN 的模式启用接口同样禁用。

## HTTPS 与自动续期

1. 把 `nginx-http-settings.conf` 放进 nginx `http {}` 中加载的配置目录（例如 `/etc/nginx/conf.d/10-tesla-settings.conf`）。它定义 WebSocket 升级映射和不含查询参数/Referer 的专用日志格式。
2. 先安装 `nginx-bootstrap.conf` 为唯一的本域名站点配置，执行 `nginx -t` 成功后平滑 reload。确认公网能访问 HTTP 的 ACME challenge 路径。
3. 用现有发行版的软件包安装 Certbot；取得首张证书，例如：

   ```sh
   certbot certonly --webroot -w /var/lib/tesla-gpt/acme \
     --cert-name your-domain.example.com -d your-domain.example.com \
     --email '证书到期提醒邮箱' --agree-tos --non-interactive
   ```

4. 用 `nginx-site.conf` **替换** bootstrap 站点文件，再次 `nginx -t` 后 reload。检查实际证书目录名称与配置一致。回调位置关闭访问日志和错误日志输出，避免授权码出现在日志中；其他请求的访问日志也去掉查询参数。若外层还有其他代理，同样关闭其回调查询日志。
5. 把 `certbot-deploy-hook.sh` 安装为 root 所有、`0755` 的 `/etc/letsencrypt/renewal-hooks/deploy/tesla-nginx-reload`。若 nginx 不在 `/usr/sbin/nginx` 或服务不叫 `nginx`，在安装的脚本中调整默认值。每次续期成功先检查配置再 reload，以加载新证书。
6. 启用发行版提供的续期调度（APT 常见为 `systemctl enable --now certbot.timer`），确认 `systemctl list-timers --all 'certbot*'` 存在下次执行时间。已有 Certbot 调度应复用，不要增加重复 cron。
7. 执行 `certbot renew --cert-name your-domain.example.com --dry-run --run-deploy-hooks`，同时验证续期及 reload hook；只有测试成功才能确认自动续期链路已完成。若当前 Certbot 不支持 `--run-deploy-hooks`，单独运行 dry-run 和部署 hook。

## 验证

- `https://your-domain.example.com/` 返回应用页面，证书的 SAN 包含本域名，且链验证成功。
- `https://your-domain.example.com/.well-known/appspecific/com.tesla.3p.public-key.pem` 匿名返回有效的 P-256 PEM 公钥，不能要求访问码。
- 未登录不能读取 `/api/config`；登录 cookie 应含 `Secure`、`HttpOnly`。
- `/auth/tesla/callback` 没有有效 state 时应拒绝授权，不应显示或记录授权码/令牌。完整授权需要已获批的 Tesla 客户端凭据。
- WebSocket 可以建立；拒绝未登录及不同源的连接。
- `systemctl is-enabled tesla-gpt` 和续期 timer 为启用状态，续期 dry-run 成功。

开发者表单：允许的源 URL 为 `https://your-domain.example.com`；允许的重定向 URI 为 `https://your-domain.example.com/auth/tesla/callback`；允许的返回 URL 为 `https://your-domain.example.com/auth/tesla/return`。设置页「管理 Tesla 授权」使用此返回地址，前往 Tesla 中国区官方页面修改权限或撤销访问。
