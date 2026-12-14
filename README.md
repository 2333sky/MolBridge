# MolBridge

在一台私有 Linux 服务器上运行 OpenMM 和 TMOL。局域网内的科研脚本、可视化程序和 MCP 客户端可以提交结构、轮询进度、取消任务并取回结果。客户端无需安装计算引擎。适用于同一信任域的小组，共享一个令牌和一条队列。

[部署与运维](docs/deploy.md) · [API、MCP 和集成](docs/api.md) · [调研与架构决策](docs/research.md) · [测试与扩展](docs/development.md)

| 操作 | 计算与输出 |
|---|---|
| `openmm.energy` | 单点势能，可选逐原子力 |
| `openmm.minimize` | 局部能量最小化，初末势能与末态 PDB |
| `openmm.md` | Langevin Middle 短程动力学，初末势能、时间与末帧 |
| `tmol.score` | beta2016 整体打分和引擎导出的 PDB |
| `tmol.batch_score` | 1–16 个结构合成 PoseStack，按输入顺序返回总分和加权分项 |
| `tmol.minimize` | beta2016 笛卡尔最小化，初末打分和末态 PDB |

## 在 CPU 上运行

已验证 Linux x86-64、CPython 3.12 和 [uv](https://docs.astral.sh/uv/)。先用自带的合成三甘氨酸跑通服务。以下命令在同一个 Bash 会话中执行。

```bash
git clone https://github.com/2333sky/MolBridge.git
cd MolBridge
uv venv --python 3.12
source .venv/bin/activate
uv pip install --torch-backend cpu -c constraints-cpu.txt '.[server,openmm,tmol,mcp,test]'
umask 077
export MOLBRIDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
molbridge &
server_pid=$!
until curl -fsS http://127.0.0.1:8787/health; do kill -0 "$server_pid" || break; sleep 1; done
python examples/client.py > job.json
python - <<'PY'
import json, pathlib
r = json.load(open("job.json"))["result"]
print(r["initial_kj_mol"], "->", r["potential_kj_mol"], "kJ/mol")
pathlib.Path("minimized.pdb").write_text(r["pdb"])
PY
kill "$server_pid"
```

运行时访问 [Swagger UI](http://127.0.0.1:8787/docs) 或获取 `/openapi.json`。远程机器可通过 [SSH 转发或 HTTPS](docs/deploy.md) 调用。测试命令为 `pytest -q`。仅启用 OpenMM 可安装 `'.[server,openmm]'`。仅做 MCP 客户端可安装 `'.[mcp]'`。

**科研边界**　首版以单模型、标准蛋白 PDB 为验证范围。OpenMM 使用非周期体系，支持真空或 OBC2 隐式溶剂。TMOL 分数与 kJ/mol 不可互换。输入前请确认质子化、端基、缺失重原子和链断点。程序不会自动修补缺失环区或为未知配体生成参数。动力学只保存末帧，不能据此推断平衡性质。示例只验证计算链路。
