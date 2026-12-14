# MolBridge

在一台私有 Linux 服务器上运行 OpenMM 和 TMOL。局域网内的科研脚本、可视化程序和 MCP 客户端可以提交结构、轮询进度、取消任务并取回结果。客户端无需安装计算引擎。适用于同一信任域的小组，共享一个令牌和一条队列。

[交互编辑与局部优化](docs/editing.md) · [部署与运维](docs/deploy.md) · [API、MCP 和集成](docs/api.md) · [调研与架构决策](docs/research.md) · [测试与扩展](docs/development.md)

## 从研究问题选择流程

| 问题 | 操作与产物 |
|---|---|
| 结构输入是否可信 | HTTP `/v1/inspect` 或 MCP `inspect_structure` 检查链、主链缺失、非标准组分和疑似肽键断裂 |
| 如何交互编辑结构 | `/v1/geometry` 直接量距离、角度、二面角和邻域。`openmm.edit` 选择组分、修复缺失重原子、调整坐标或扭转角。用 [PyMOL 扩展](examples/pymol_editor.py) 或 [Mol* 模块](examples/molstar.mjs) 查看新版本 |
| 如何重建侧链 | `tmol.edit` 按指定身份替换、重排局部侧链，可选邻域和 χ 优化。原始结构、逐原子改动及新坐标可单独下载 |
| 哪些残基需要检查 | `tmol.score` 返回 beta2016 加权分项，可选逐残基贡献、残基对表及逐原子梯度 |
| 如何比较构象和局部优化 | `tmol.batch_score` 按大小分组并恢复原序，`tmol.minimize` 支持残基掩码，`tmol.relax` 运行原生 FastRelax |
| 受力和势能是否合理 | `openmm.energy` 可选力向量和 Force 分组，`openmm.minimize` 可固定选区外原子。支持位置、距离、角度和扭转角谐和偏置 |
| 如何保存并延续模拟 | `openmm.md` 支持 GBn2、OBC2、真空或显式 TIP3P/PME，可选恒压。输出 DCD、PDB、能量与 Cα 分析表、状态和检查点，`openmm.resume` 从已完成分段续算 |

**0.3 的执行方式**　SQLite 管理队列与任务关系。工作进程按需启动并复用，可按设备分配并发。客户端可使用幂等键、长轮询、去溶剂预览、结果引用、分页表格和带 SHA-256 的文件下载。[研究流程脚本](examples/research.py) 演示真实蛋白的七次计算和结果校验。[验收记录](docs/development.md) 给出实际数值和复现条件。

## 在 CPU 上运行

已验证 Linux x86-64、CPython 3.12 和 [uv](https://docs.astral.sh/uv/)。快速检查用三甘氨酸，完整示例用 1CRN 和 1UBQ。以下命令在同一个 Bash 会话中执行。

```bash
git clone -b feature/interactive-modeling https://github.com/2333sky/MolBridge.git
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
# 运行实测流程，产物存到 runs/<job_id>/
python examples/research.py
python - <<'PY'
import json, pathlib
r = json.load(open("job.json"))["result"]
print(r["initial_kj_mol"], "->", r["potential_kj_mol"], "kJ/mol")
pathlib.Path("minimized.pdb").write_text(r["pdb"])
PY
kill "$server_pid"
```

运行时访问 [Swagger UI](http://127.0.0.1:8787/docs) 或获取 `/openapi.json`。远程机器可通过 [SSH 转发或 HTTPS](docs/deploy.md) 调用。测试命令为 `pytest -q`。仅启用 OpenMM 可安装 `'.[server,openmm]'`。启用远程 Streamable HTTP 需安装 mcp extra 并设置 `MOLBRIDGE_MCP=1`，与 REST 共用服务地址和令牌。本地 stdio 适配器可安装 `'.[mcp]'`。

**科研边界**　输入为单模型 PDB。除标准蛋白外，已检查双链 DNA 建系、带血红素的链提取和预参数化蛋白–配体复合物。各项适用范围见[编辑指南](docs/editing.md)。请确认质子化、端基、重原子、链断点和力场适用性。程序不自动补环或为未知配体生成参数。TMOL 分数不能换算成 OpenMM 的 kJ/mol。短轨迹只用于检查方法和数据链路，平衡、采样充分性和重复性需单独验证。服务使用共享令牌，适用于互信小组。请阅读部署文档后再开放远程访问。
