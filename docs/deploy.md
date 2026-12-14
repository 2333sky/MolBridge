# 私有服务器部署

## 连接方式

在服务器按 [快速开始](../README.md) 安装。生产环境可去掉 mcp 和 test 两个 extra。令牌要在重启间保持一致。将随机令牌存入受限的秘密文件，客户端通过安全渠道取得同一值。

1. **SSH** 适合少数研究者。保持默认监听地址，在客户端执行 `ssh -N -L 8787:127.0.0.1:8787 user@server`。第二个终端设置 MOLBRIDGE_TOKEN 和 `MOLBRIDGE_URL=http://127.0.0.1:8787`，运行 `python examples/client.py`。客户端只需 httpx 和示例脚本。
2. **HTTPS** 适合共享部署。让 Caddy 或 Nginx 在内网域名终止 TLS，反代到 127.0.0.1:8787，保留 Authorization，限制请求体、连接数、速率和来源网络。Caddy 示例为 `molbridge.lab.example {\n reverse_proxy 127.0.0.1:8787\n}`（将换行符替换为实际换行）。使用机构证书或在各客户端安装受信任的 CA。客户端使用 HTTPS 根地址。示例客户端和 MCP 代理关闭了 HTTPX 环境代理，私有 CA 需加入其信任库。
3. **隔离的测试网** 可在服务器执行 `MOLBRIDGE_HOST=192.168.1.20 molbridge`，替换为实际内网 IP，防火墙只放行可信客户端。对应 URL 为 `http://192.168.1.20:8787`。明文 HTTP 会暴露令牌和结构，只适合受控测试。

## 配置

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| MOLBRIDGE_TOKEN | 必填 | 至少 32 个无空白 ASCII 字符，建议 32 随机字节转十六进制 |
| MOLBRIDGE_HOST / MOLBRIDGE_PORT | 127.0.0.1 / 8787 | HTTP 监听 |
| MOLBRIDGE_DB | molbridge.sqlite | 本机可写文件，目录需存在，避免 NFS |
| MOLBRIDGE_LIMIT | 16 | 运行与等待总数上限 |
| MOLBRIDGE_TIMEOUT | 600 | 单次执行秒数，含导入和初始化，超时杀掉子进程 |
| MOLBRIDGE_RETENTION | 86400 | 完成后保留秒数，在下一轮调度或空闲检查时清理 |
| OPENMM_PLATFORM / TMOL_DEVICE | CPU / cpu | 原生平台与设备，由管理员指定 |
| OPENMM_CPU_THREADS / OMP_NUM_THREADS | 2 / 2 | 工作进程的默认线程配置，部分库另有线程池 |

CPU 约束文件仅适用于已测试组合。使用 GPU 时单独创建环境，按 [TMOL 安装说明](https://github.com/RosettaCommons/tmol) 匹配 torch、CUDA 和 tmol-ops，按 [OpenMM 文档](https://docs.openmm.org/latest/userguide/application/01_getting_started.html) 安装对应平台。先执行 `python -m openmm.testInstallation`，再用 OPENMM_PLATFORM=CUDA、TMOL_DEVICE=cuda 做小结构验收，核对结果平台。GPU 路径尚未经本项目测试。

## systemd 示例

应用安装在 /opt/MolBridge/.venv，创建无登录权限的 molbridge 用户和同名组，确保可读取应用和 Python 解释器。若 uv 使用个人目录中的解释器，改用共享路径下的 Python。将以下配置写入 root 持有的 /etc/molbridge.env，权限 0600，并替换占位内容。

```ini
MOLBRIDGE_TOKEN=<replace-with-random-hex>
MOLBRIDGE_DB=/var/lib/molbridge/jobs.sqlite
MOLBRIDGE_LIMIT=16
```

```bash
sudo install -m 644 examples/molbridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now molbridge
sudo journalctl -u molbridge -f
```

[服务模板](../examples/molbridge.service) 由 systemd 建立状态目录，默认给服务组 6 GiB 和 128 个任务的限制。按负载调整。模板未在本次容器内实际启用。不要启动多个 Uvicorn worker 指向同一数据库。服务重启时 queued 继续，running 转失败，避免重复执行。升级前暂停接收任务、等待队列清空、停服并备份数据库及依赖版本；跨版本数据库迁移尚未实现。

## 数据与故障

单一令牌授予所有操作权限，持有任务 ID 和令牌即可读取或取消该任务。只在互信环境使用。子进程隔离原生崩溃，不提供恶意代码沙箱。避免在服务账户下放置其他凭据。部署前限制网络出口和磁盘用量。SQLite 明文保存输入和结果，终态清空输入字段，删除记录不保证物理擦除。访问日志含任务 ID，引擎报错可能包含结构片段。对日志、数据库、备份和临时目录执行同等保护。

若队列无法启动，先检查令牌、目录写权限和同库锁。若任务失败，读取 error 和服务日志，确认 CPU/GPU 运行库、残基模板、氢和端基。TMOL 的 AtomWorks 可能提示未设置 CCD 或 PDB 镜像，已测试的内联标准肽不依赖这两个镜像。若大量超时，先减少批次或结构大小并检查冷启动时间。观察磁盘和内存，SQLite 删除记录后会复用页，文件不会立即缩小。
