# 云服务器部署说明

这份文档按 `Linux + Nginx + systemd + MySQL` 的常见部署方式整理。

## 1. 部署目标

推荐最终访问方式：

- 前端页面：`https://你的域名/web/`
- API：`https://你的域名/api/...`

这样前后端同源，Cookie 鉴权最稳。

## 2. 服务器准备

建议环境：

- Ubuntu 22.04 / CentOS 7+
- Python 3.11
- Node.js 18+
- MySQL 8.0
- Nginx 1.20+

项目目录示例：

```bash
/opt/robot-agent
```

## 3. 安装依赖

```bash
cd /opt/robot-agent
pip install -r requirements.txt
cd frontend
npm install
npm run build
cd ..
```

## 4. 配置环境变量

复制示例文件：

```bash
cp deploy/robot-agent.env.example /etc/robot-agent.env
```

至少需要修改这些值：

- `DASHSCOPE_API_KEY`
- `MYSQL_HOST`
- `MYSQL_USER`
- `MYSQL_PASSWORD`
- `MYSQL_DATABASE`
- `API_CORS_ALLOW_ORIGINS`
- `AUTH_COOKIE_SECURE=true`
- `AUTH_COOKIE_DOMAIN=你的域名`

如果你用 HTTPS，推荐：

```env
AUTH_COOKIE_SECURE=true
AUTH_COOKIE_SAMESITE=lax
```

## 5. 初始化知识库

```bash
cd /opt/robot-agent
python rag/vector_store.py
```

## 6. systemd 托管后端

复制服务文件：

```bash
cp deploy/robot-agent.service /etc/systemd/system/robot-agent.service
```

按你的实际路径修改：

- `WorkingDirectory`
- `ExecStart`
- `EnvironmentFile`

然后启动：

```bash
sudo systemctl daemon-reload
sudo systemctl enable robot-agent
sudo systemctl start robot-agent
sudo systemctl status robot-agent
```

## 7. Nginx 反向代理

复制示例：

```bash
cp deploy/nginx.robot-agent.conf /etc/nginx/conf.d/robot-agent.conf
```

需要改的地方：

- `server_name`
- 证书路径
- 如果后端端口不是 `8000`，同步修改 `proxy_pass`

检查并重载：

```bash
sudo nginx -t
sudo systemctl reload nginx
```

## 8. 关键配置建议

### Cookie

云上一定要改：

```env
AUTH_COOKIE_SECURE=true
AUTH_COOKIE_SAMESITE=lax
AUTH_COOKIE_DOMAIN=你的域名
```

### CORS

不要保留本地开发地址，改成你真实域名：

```env
API_CORS_ALLOW_ORIGINS=["https://你的域名"]
```

### MySQL

不要再用 `root/root`，单独创建业务账号：

```sql
CREATE DATABASE robot_agent CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'robot_agent'@'%' IDENTIFIED BY '强密码';
GRANT ALL PRIVILEGES ON robot_agent.* TO 'robot_agent'@'%';
FLUSH PRIVILEGES;
```

## 9. 部署后验证

先看后端：

```bash
curl http://127.0.0.1:8000/api/health
```

再看 Nginx：

```bash
curl https://你的域名/api/health
```

最后浏览器打开：

```text
https://你的域名/web/
```

## 10. 常见问题

### 1. 登录成功但刷新掉线

重点检查：

- 是否启用了 HTTPS
- `AUTH_COOKIE_SECURE` 是否和 HTTPS 配套
- `AUTH_COOKIE_DOMAIN` 是否填对
- 是否通过 `/web/` 同源访问

### 2. 天气/定位一直回退默认城市

重点检查：

- Nginx 是否透传了 `X-Forwarded-For`
- 是否是内网 IP 或本地回环地址
- 是否真的需要前端主动传 `client_city`

### 3. 页面能开，API 401

重点检查：

- 浏览器是否带上了 Cookie
- 前端请求是否 `credentials: include`
- 域名、协议、Cookie 配置是否一致
