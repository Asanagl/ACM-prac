# 让 Caddy 接管 acm.eropchlight.top

> Caddy(2.6.2)已在服务器上监听 80/443,托管 `oj.syuctacm.cn`(Hydro)。
> **不要编辑、不要重启 Caddy 服务**;只做一次追加 + reload,且改前先验证。
> 维护者已选择「独立站点文件 + import」。

## 0. 前置

- Cloudflare:`acm` A 记录 → 服务器 IP,**灰云(DNS only)**
- `/srv/acm/frontend` 已有前端构建产物(由 `deploy.sh` 放置)
- 后端 `acm-backend` 就绪(``curl -s http://127.0.0.1:8000/api/health/ready`` 应为
  `{"status":"ok","db":"ok","redis":"ok"}`)

## 1. 放置站点文件(**必须先于**第 2 步)

```bash
install -d -m 755 /etc/caddy/conf.d
install -m 644 <仓库>/deploy/caddy/acm.eropchlight.top.caddy \
  /etc/caddy/conf.d/acm.eropchlight.top.caddy
```

先放文件再改主配置更稳妥(Caddy 2.6.2 对空通配只打印 `No files matching import glob pattern` 警告、
仍判为有效配置,但不要依赖这一点)。

## 2. 在主 Caddyfile 末尾追加一行

```bash
cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-$(date +%Y%m%d-%H%M%S)
printf '\n# 由 deploy/CADDY.md 引入:各站点的独立配置文件\nimport /etc/caddy/conf.d/*.caddy\n' \
  >> /etc/caddy/Caddyfile
```

这是对现有配置的**唯一**改动:一行 import。`oj.syuctacm.cn` 的站点块不动。

## 3. 验证后 reload(不 restart)

```bash
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
systemctl reload caddy
systemctl is-active caddy
```

`validate` 不通过就**停止**:用第 2 步的备份还原,再排查。

## 4. 验收

```bash
# 证书自动签发(首次几秒到几十秒)
curl -sS -o /dev/null -w '%{http_code} %{ssl_verify_result}\n' https://acm.eropchlight.top/api/health
# 应为 200 0
curl -sS https://acm.eropchlight.top/api/health
# {"status":"ok"}

# Hydro 不受影响
curl -sS -o /dev/null -w '%{http_code}\n' https://oj.syuctacm.cn/
```

若证书签发失败,`journalctl -u caddy -n 100` 看 ACME 报错。常见原因:Cloudflare 是橙云、
A 记录未生效、80/443 被别的进程挡在前面。

## 5. 回退(只影响 ACM)

```bash
mv /etc/caddy/conf.d/acm.eropchlight.top.caddy /root/acm.caddy.disabled
systemctl reload caddy     # 或: 注释掉 Caddyfile 里的 import 行
```

## 关于来源 IP(重要)

站点块里写了 `header_up X-Forwarded-For {remote_host}`,用 Caddy 看到的直连地址**覆盖**
客户端自带的值。后端以 `--proxy-headers --forwarded-allow-ips 127.0.0.1,172.16.0.0/12` 启动。

**为什么必须信任 172.16.0.0/12**:Caddy 经 Docker 发布端口连接后端时,后端看到的对端是 docker 网关
(172.x),而不是 127.0.0.1。uvicorn 只有在“对端可信”时才会采用 `X-Forwarded-For`。
所以**不要**因为日志里出现 172.x 就把该网段从信任列表删掉——删掉之后 uvicorn 会忽略这个头,
来源 IP 反而永远是 172.x,按 IP 限流也会失效。

部署后验证一次:用**错误密码**登录,再看日志里的来源 IP——

```bash
docker logs --since 2m acm-backend 2>&1 | grep -i 登录失败
```

应当是**你自己的公网 IP**。若看到 172.x,排查顺序:①Caddy 日志里该请求是否存在、是否设置了 XFF;
②`docker exec acm-backend python -c "import os;print(os.environ.get('FORWARDED_ALLOW_IPS','(未设置)'))"`
(未设置时以镜像 CMD 里的值为准,可 `docker inspect acm-backend --format '{{.Config.Cmd}}'` 查看);
③确认请求确实经过 Caddy(而不是直连 127.0.0.1:8000)。若需要更严格,可固定 compose 子网并只信任该子网。

> Caddy 2.6.2 的 `validate` 会对 `header_up X-Forwarded-For` 打印一条
> “Unnecessary header_up … ” 警告。**不要**因为这条警告删掉该行:`caddy adapt` 的输出确认它是
> `set` 语义(覆盖),正是我们要的。
