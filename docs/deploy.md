# 私有服务器部署

浏览器工作台见 [Studio 部署与验证](studio.md)，包括同源静态目录、反代和 Compose 覆盖文件。

## 连接方式

在服务器按 [快速开始](../README.md) 安装。生产环境可去掉 test，关闭远程 MCP 时也可去掉 mcp。令牌要在重启间保持一致。将随机令牌存入受限的秘密文件，客户端通过安全渠道取得同一值。

1. **SSH** 适合少数研究者。保持默认监听地址，在客户端执行 `ssh -N -L 8787:127.0.0.1:8787 user@server`。第二个终端设置 MOLBRIDGE_TOKEN 和 `MOLBRIDGE_URL=http://127.0.0.1:8787`，运行 `python examples/client.py`。客户端只需 httpx 和示例脚本。
2. **HTTPS** 适合共享部署。让 Caddy 或 Nginx 在内网域名终止 TLS，反代到 127.0.0.1:8787，保留 Authorization，限制请求体、连接数、速率和来源网络。Caddy 示例为 `molbridge.lab.example {\n reverse_proxy 127.0.0.1:8787\n}`（将换行符替换为实际换行）。使用机构证书或在各客户端安装受信任的 CA。客户端使用 HTTPS 根地址。示例客户端和 MCP 代理关闭了 HTTPX 环境代理，私有 CA 需加入其信任库。
3. **隔离的测试网** 可在服务器执行 `MOLBRIDGE_HOST=192.168.1.20 molbridge`，替换为实际内网 IP，防火墙只放行可信客户端。对应 URL 为 `http://192.168.1.20:8787`。明文 HTTP 会暴露令牌和结构，只适合受控测试。

## 配置

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| MOLBRIDGE_TOKEN | 必填 | 至少 32 个无空白 ASCII 字符，建议 32 随机字节转十六进制 |
| MOLBRIDGE_HOST / MOLBRIDGE_PORT | 127.0.0.1 / 8787 | HTTP 监听 |
| MOLBRIDGE_MCP | 关闭 | 设为 1 启用同端口 /mcp，需要 mcp extra |
| MOLBRIDGE_MCP_HOSTS | 空 | 除本机回环地址外允许的 Host 值，用逗号分隔，保留实际端口（如有） |
| MOLBRIDGE_AMBER_DIR | 关闭 | 仅管理员可写的本地拓扑目录，见[复合物接入](editing.md) |
| OPENMM_PRECISION | 使用平台默认 | 支持 Precision 属性的平台可设 single、mixed 或 double |
| MOLBRIDGE_DB | molbridge.sqlite | 本机可写文件，目录需存在，避免 NFS |
| MOLBRIDGE_LIMIT | 16 | 运行与等待总数上限 |
| MOLBRIDGE_WORKERS | 1 | 同时执行的进程数，与 HTTP 进程数无关 |
| MOLBRIDGE_RECYCLE | 24 | 每个进程最多处理的任务数，设为 1 恢复逐任务进程 |
| MOLBRIDGE_CUDA_DEVICES | 空 | 可选逗号分隔设备编号，一进程一张卡，长度须等于 WORKERS |
| MOLBRIDGE_ARTIFACT_MIB | 4096 | 已发布文件总预算，单位 MiB |
| MOLBRIDGE_TIMEOUT | 600 | 单次执行秒数，含导入和初始化，超时杀掉子进程 |
| MOLBRIDGE_RETENTION | 86400 | 完成后保留秒数，在下一轮调度或空闲检查时清理 |
| OPENMM_PLATFORM / TMOL_DEVICE | CPU / cpu | 原生平台与设备，由管理员指定 |
| OPENMM_CPU_THREADS / OMP_NUM_THREADS | 2 / 2 | 工作进程的默认线程配置，部分库另有线程池 |

CPU 约束文件仅适用于已测试组合。使用 GPU 时单独创建环境，按 [TMOL 安装说明](https://github.com/RosettaCommons/tmol) 匹配 torch、CUDA 和 tmol-ops，按 [OpenMM 文档](https://docs.openmm.org/latest/userguide/application/01_getting_started.html) 安装对应平台。先执行 `python -m openmm.testInstallation`，再用 OPENMM_PLATFORM=CUDA、TMOL_DEVICE=cuda 做小结构验收，核对结果平台。在客户端运行 `python examples/check_devices.py --require-gpu`。它实际提交 1CRN OpenMM 能量与力、TMOL 分数与梯度。任一任务失败或未使用 CUDA 都会非零退出。查看 OpenMM Context 的 platform_properties 和 TMOL 的 GPU 型号、torch 及 CUDA 版本。若有多卡，应逐卡指定可见设备单独验收，队列不保证两个任务命中同一工作进程。本次仅验证 CPU 和设备不满足时的拒绝行为。

## 远程 MCP

服务启动前设置 `MOLBRIDGE_MCP=1`。通过 SSH 转发连接 `http://127.0.0.1:8787/mcp`，或使用内网 TLS 地址 `https://molbridge.lab.example/mcp`，后者需配置 `MOLBRIDGE_MCP_HOSTS=molbridge.lab.example` 并由代理保留 Host。客户端选择 Streamable HTTP，从秘密存储提供 `Authorization: Bearer <token>`。官方 SDK 的完整调用见 [test_mcp.py](../tests/test_mcp.py)。使用无状态 JSON 响应，任务状态保存在同一队列。SDK 限制请求体为 200 万字节，拒绝未许可的 Host 和带 Origin 的浏览器请求。不要把令牌嵌入网页。仅支持 OAuth 的客户端可通过本地 stdio 适配器连接。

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

[服务模板](../examples/molbridge.service) 由 systemd 建立状态目录，默认给服务组 6 GiB 和 128 个任务的限制。按负载调整。模板未在本次容器内实际启用。不要启动多个 Uvicorn worker 指向同一数据库。服务重启时 queued 继续，running 转失败，避免重复执行。升级前暂停接收任务、等待队列清空、停服并备份数据库及依赖版本；0.2 启动时自动给 0.1 库补列，保留历史内联结果。旧任务没有独立文件或续算能力。降级时恢复升级前备份。

## 数据与故障

单一令牌授予所有操作权限，包括枚举近期任务及读取、取消其他持有者的任务。只在互信环境使用。子进程隔离原生崩溃，不提供恶意代码沙箱。避免在服务账户下放置其他凭据。部署前限制网络出口和磁盘用量。SQLite 明文保存输入及结果摘要，终态清空输入字段，删除记录不保证物理擦除。访问日志含任务 ID，引擎报错可能包含结构片段。对日志、数据库、备份和临时目录执行同等保护。

若队列无法启动，先检查令牌、目录写权限和同库锁。若任务失败，读取 error 和服务日志，确认 CPU/GPU 运行库、残基模板、氢和端基。TMOL 的 AtomWorks 可能提示未设置 CCD 或 PDB 镜像，已测试的内联标准肽不依赖这两个镜像。若大量超时，先减少批次或结构大小并检查冷启动时间。观察磁盘和内存，SQLite 删除记录后会复用页，文件不会立即缩小。

## 并发和存储

仅运行一个 HTTP 进程。计算进程按需启动，连续处理任务并复用已加载的模块。每次新建模拟 Context 和计算输入。任务异常、超时或主动取消后销毁对应进程。进程在空闲时仍可能占用内存和显存。以实际 CPU 配额为准，先控制 WORKERS × 每进程线程数，再测吞吐量和常驻内存。对共享机器建议配置 systemd CPU、内存、文件系统配额和本地磁盘告警。

双卡示例为 `MOLBRIDGE_WORKERS=2 MOLBRIDGE_CUDA_DEVICES=0,1 OPENMM_PLATFORM=CUDA TMOL_DEVICE=cuda:0`。每个子进程只看见自己的卡，使用进程内编号 0。映射会覆盖子进程的 CUDA_VISIBLE_DEVICES，已由外部调度器限制可见设备时请不要重复设置。不同型号设备上的检查点未必兼容，续算服务宜使用单卡或相同硬件。未设置映射的多进程会继承同一设备配置。

结果按 `<MOLBRIDGE_DB>.artifacts/<job_id>/` 存放，目录须与数据库一起保护和备份。只有发布成功的清单文件可下载，MD 预览单独按原子替换方式更新。到期和失败清理文件，父任务在子任务等待或运行时暂缓清理。发布时检查总预算，超出则该任务失败并删除新文件。此预算不含 SQLite、日志和仍在生成中的文件，不能代替硬盘配额。升级前清空队列并停服。不要将目录共享给不可信写入者，服务会从中加载原生检查点及 XML。散列能发现意外损坏，无法防止能同时修改数据库的攻击者。

## Compose

Linux x86-64、Docker BuildKit、Compose v2，默认 CPU 单 worker。首次启动前在安全位置保存令牌，后续启动复用。以下命令在仓库根目录执行。

```bash
export MOLBRIDGE_TOKEN="$(openssl rand -hex 32)"
docker compose config -q
docker compose up --build -d --wait
curl -fsS http://127.0.0.1:8787/health
curl -fsS -H "Authorization: Bearer $MOLBRIDGE_TOKEN" http://127.0.0.1:8787/v1/capabilities
docker compose logs --tail=50 molbridge
```

仅在宿主机回环地址发布。容器内用户为 UID 10001，数据库和产物共用 /data 命名卷。升级前停止写入并备份整卷，回滚时一并恢复匹配版本的卷和镜像。用 `docker compose down` 保留数据。4 GiB 配额只统计已完成产物，另为镜像、临时文件与数据库留空间。健康检查只确认调度器存活。环境变量对 Docker 管理员可见，不要公开展开后的配置。

使用内部 CA 时可通过 BuildKit 临时挂载完整 PEM 信任包，构建后用本地镜像启动。不要关闭证书验证。

```bash
docker build --secret id=ca,src=/etc/ssl/certs/ca-certificates.crt -t molbridge:cpu .
```
