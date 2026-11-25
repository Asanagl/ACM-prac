# 生产镜像:python:3.12-slim(与本地 3.14 的差异见 CLAUDE.md;requires-python >= 3.12)
FROM python:3.12-slim

# pip 走 TUNA 镜像:服务器直连 PyPI 实测很慢(本机 ~10kB/s),构建会超时
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

WORKDIR /app

# 先只拷依赖声明,让这一层能命中缓存
COPY pyproject.toml constraints.txt ./
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./

# constraints.txt 是在 3.12 镜像里实测解析出的精确版本,避免每次构建悄悄升级到新大版本
RUN pip install --no-cache-dir -c constraints.txt .

# 非 root 运行;alembic 只需读迁移文件,不需要写权限
RUN useradd --create-home --uid 10001 acm
USER acm

EXPOSE 8000
# workers 与连接池的容量公式见 deploy/README(workers × (pool+overflow) + 余量 ≤ PG max_connections)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "2", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1,172.16.0.0/12"]
