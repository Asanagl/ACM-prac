# 让 Caddy 接管 acm.eropchlight.top

> Caddy(2.6.2)已在服务器上监听 80/443,托管 `oj.syuctacm.cn`(Hydro)。
> **不要编辑、不要重启 Caddy 服务**;只做一次追加 + reload,且改前先验证。
> 维护者已选择「独立站点文件 + import」。

## 0. 前置

- Cloudflare:`acm` A 记录 → 服务器 IP,**灰云(DNS only)**
- `/srv/acm/frontend` 已有前端构建产物(由 `deploy.sh` 放置)
- 后端 `acm-backend` 健康(``curl -s http://127.0.0.1:8000/api/health``)

## 1. 放置站点文件(**必须先于**第 2 步)

```bash
install -d -m 755 /etc/caddy/conf.d
install -m 644 <仓库>/deploy/caddy/acm.eropchlight.top.caddy \
  /etc/caddy/conf.d/acm.eropchlight.top.caddy
```

先放文件再改主配置:如果 `import` 的通配匹配不到任何文件,Caddy 会直接报错。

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

部署后验证一次:用**错误密码**登录一次,再看日志里的来源 IP——

```bash
docker logs --since 2m acm-backend 2>&1 | grep -i 登录失败
```

应当是**你自己的公网 IP**,而不是 `172.x`(docker 网关)或 `127.0.0.1`。
若看到的是 172.x,说明 Docker 发布端口改变了源地址,把该网段从 `--forwarded-allow-ips`
里去掉之前,先确认没有别的容器会连它。
