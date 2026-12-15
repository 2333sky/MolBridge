# MolBridge

**面向交互式结构编辑、蛋白质建模和分子模拟的私有分子计算服务。**

[English](README.md) · [编辑指南](docs/editing.md) · [部署与运维](docs/deploy.md) · [API 与 MCP](docs/api.md) · [测试与验证](docs/development.md) · [调研与架构](docs/research.md)

MolBridge 将 [TMOL](https://github.com/RosettaCommons/tmol) 和 [OpenMM](https://github.com/openmm/openmm) 的计算能力封装为远程服务。在 Linux 服务器安装计算引擎后，局域网内其他机器可以通过 Python、PyMOL、Mol* 或 MCP 客户端调用，无需在客户端安装 TMOL、OpenMM 或 CUDA。

**当前版本：v0.4.0，早期科研软件。** 已完成真实 CPU 计算及本机 HTTP/MCP 集成验证；支持配置 CUDA，但尚未完成 GPU 实机验收。

0.4.0 新增 [CPU 容器部署](docs/deploy.md#compose)、MD 被动测量、溶质选帧、可选最小化轨迹和 TMOL 组间评分。详见[版本说明](docs/v0.4.md)。

## MolBridge Studio

[启动与使用指南](docs/studio.md) · [实测记录](docs/studio.md#验证和复现)

默认界面沿用原生 Mol*。打开 PDB 或 mmCIF 文本后，通过右侧 TMOL Modeling 运行全局任务，或右键单击残基选择局部操作。原有 OpenMM 工作台可从 `/studio/?legacy` 进入。

完成下方 Core 安装后，在根目录用 Node 24 执行 `npm --prefix studio ci` 和 `npm --prefix studio run build`。启动服务前设置 `export MOLBRIDGE_STUDIO_DIR="$PWD/studio/dist"`，打开 [Studio](http://127.0.0.1:8787/studio/)。不设置该变量即可独立运行 Core。

## 核心能力

- **交互式分子建模**：残基突变、邻域侧链重排、二面角修改、局部结构优化。
- **跨引擎工作流**：使用 TMOL 编辑蛋白质，再交给 OpenMM 优化；保留原始结构、计算产物及编辑历史。
- **远程计算**：共享任务队列、可复用 Worker、CPU/GPU 设备配置、进度查询、任务取消及文件完整性校验。
- **多客户端**：REST API、Python SDK、原生 Streamable HTTP MCP、本地 stdio 适配器，以及 PyMOL 和 Mol* 集成示例。

```mermaid
flowchart TD
    A[Python / PyMOL / Mol*] --> B[REST API]
    C[AI Agent] --> D[MCP Streamable HTTP]
    D --> B
    B --> E[任务队列与产物存储]
    E --> F[可复用计算进程]
    F --> G[TMOL]
    F --> H[OpenMM]
    E --> I[结构、能量、轨迹和检查点]
```

## 计算功能

| 引擎 / 操作 | 能力 |
| --- | --- |
| `tmol.score` | beta2016 总分、加权分项、可选残基与残基对分解、笛卡尔坐标梯度 |
| `tmol.batch_score` | 按结构大小分组的批量打分 |
| `tmol.edit` | 指定单点或多点突变、局部侧链 Packing、邻域重排和 χ 角优化 |
| `tmol.minimize` | 笛卡尔或侧链扭转空间最小化，可指定移动区域 |
| `tmol.relax` | 原生 FastRelax |
| `openmm.edit` | 组分选择、缺失重原子修复、坐标和扭转角编辑、整链平移 |
| `openmm.energy` | 势能、可选原子受力及 Force 分组能量 |
| `openmm.minimize` | 全局或选区最小化、位置及几何约束势 |
| `openmm.md` | Langevin MD、真空/隐式溶剂或 TIP3P/PME、可选控压、轨迹及观测量 |
| `openmm.resume` | 从已完成的 MD 分段检查点续算 |
| `openmm.frame` | 按从零开始的帧号提取无盒溶质 PDB |

还支持结构预检、几何测量、历史任务引用、SDK 编辑器的撤销与重做，以及计算产物散列校验。参数及资源限制见 [API 文档](docs/api.md)，选择与约束的科学含义见 [编辑指南](docs/editing.md)。

## 快速开始（CPU）

已验证 Linux x86-64、Python 3.12、TMOL 1.1.0 和 OpenMM 8.6.1。请先安装 [uv](https://docs.astral.sh/uv/)。

```bash
git clone https://github.com/2333sky/MolBridge.git
cd MolBridge
uv venv --python 3.12
source .venv/bin/activate
uv pip install --torch-backend cpu -c constraints-cpu.txt '.[server,openmm,tmol,mcp]'
umask 077
export MOLBRIDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export MOLBRIDGE_MCP=1
molbridge
```

默认监听 `127.0.0.1:8787`。保持服务运行，在另一终端激活同一环境，并安全设置相同的令牌：

```bash
export MOLBRIDGE_URL=http://127.0.0.1:8787
curl -fsS "$MOLBRIDGE_URL/health"
python examples/check_devices.py
python examples/research.py
```

设备检查会向两个计算引擎提交真实任务；研究流程示例使用 1CRN、1UBQ，并将通过校验的结果保存在 `runs/<job_id>/`。服务提供 [Swagger UI](http://127.0.0.1:8787/docs)。

### 局域网及 GPU 部署

参考 [部署与运维](docs/deploy.md) 安装匹配的 CUDA 原生依赖，配置 `OPENMM_PLATFORM=CUDA` 和 `TMOL_DEVICE=cuda` 后，在客户端执行：

```bash
python examples/check_devices.py --require-gpu
```

CPU 安装不会因为设置环境变量而自动获得 GPU 支持。局域网部署推荐 SSH 转发或 HTTPS 反向代理；远程 MCP 还需配置允许的 Host。不要在不可信网络中明文传输令牌和私有结构。

## Python 示例：突变与局部优化

客户端只需安装基础包（Python 3.12+）：

```bash
pip install git+https://github.com/2333sky/MolBridge.git
```

设置 `MOLBRIDGE_URL` 和 `MOLBRIDGE_TOKEN`。下例使用仓库自带的 1UBQ 结构，实际使用时请替换输入路径和残基编号。

```python
from pathlib import Path
from molbridge.client import Client, Editor

with Client() as client:
    editor = Editor(client, Path("tests/data/1UBQ.pdb").read_text())
    mutant = editor.apply(
        "tmol.edit",
        replacements=[dict(residue="A:6", expected="LYS", identity="SER")],
        shell_angstrom=3,
        chi_iterations=8,
    )
    refined = editor.apply(
        "openmm.minimize",
        movable_residues=["A:5", "A:6", "A:7"],
        solvent="gbn2",
        max_iterations=100,
    )
    client.download(refined["id"], "final.pdb", "refined.pdb")
    editor.undo()
    editor.redo()
```

TMOL 和 OpenMM 使用不同的能量模型。TMOL 分数不能换算为 OpenMM 的 kJ/mol，也不能直接解释为突变自由能。

## 客户端集成

| 客户端 | 接入方式 |
| --- | --- |
| REST API | Bearer Token 鉴权，`/v1/jobs`、`/v1/geometry`、计算产物接口及 OpenAPI |
| MCP | 设置 `MOLBRIDGE_MCP=1`，通过 Streamable HTTP 连接 `/mcp`；远程访问需配置 `MOLBRIDGE_MCP_HOSTS`，亦支持 stdio 适配器 |
| PyMOL | 加载 [examples/pymol_editor.py](examples/pymol_editor.py)，使用 `mb_start`、`mb_replace`、`mb_repack`、`mb_minimize`、`mb_poll` 和撤销重做命令 |
| Mol* | 将 [examples/molstar.mjs](examples/molstar.mjs) 集成到现有应用，通过经过鉴权的同源代理访问 |
| Python | `molbridge.client.Client` 和 `Editor`，无需安装原生计算引擎 |

除 Studio 外，仍提供嵌入其他应用的 PyMOL 与 Mol* 示例。详细操作见 [编辑指南](docs/editing.md)。

## 科学验证与适用边界

已验证原生打分及有限差分梯度、残基突变、固定区域优化、显式溶剂短程 MD 及续算、DNA 建系、预参数化蛋白质-配体体系，以及无界面 PyMOL、Mol* 解析器和本机 MCP 集成。

- 单结构 TMOL 支持单模型 PDB 和文本 mmCIF。OpenMM 和批量评分沿用 PDB。未提供任意配体自动参数化。
- 非标准化学体系、金属配位和共价配体需针对具体方法验证；血红素测试验证了组分提取，而非金属中心的计算准确性。
- 预参数化 Amber 非周期复合物要求管理员提供审核过、与输入原子和化学键匹配的拓扑。
- 短轨迹只用于验证计算流程，不能证明平衡、采样充分性或实验预测准确性。
- 尚未完成 GPU 实机、多主机 TLS、桌面硬件加速渲染 和生产负载验收。
- 共享令牌仅适用于互信科研小组，不是多租户公共服务；部署前应检查资源限制、保留期限和数据安全。

具体数值、测试条件和复现命令见 [测试与验证](docs/development.md)。

## 开发与测试

```bash
uv pip install --torch-backend cpu -c constraints-cpu.txt -e '.[server,openmm,tmol,mcp,test]'
pytest -q
ruff check .
ruff format --check .
node tests/viewer.mjs
```

Node 测试需要 Node 18+。可选原生引擎及查看器测试、引擎扩展方式见 [开发文档](docs/development.md)。MolBridge 复用上游引擎的科学计算实现，不重新实现力场和模拟算法。

## 文档索引

- [私有服务器部署与 GPU 检查](docs/deploy.md)
- [REST、MCP 与客户端接口](docs/api.md)
- [交互式编辑及局部优化](docs/editing.md)
- [测试、数值验证和扩展](docs/development.md)
- [同类项目调研与架构决策](docs/research.md)

MolBridge 代码采用 [MIT 许可证](LICENSE)。依赖项保留各自的许可条款。结构数据来源及引用方式见[测试结构](tests/data/README.md)。
