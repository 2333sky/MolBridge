# 开发与验收

按 README 安装全部 extra，开发时将项目参数换成 `-e '.[server,openmm,tmol,mcp,test]'`。在仓库根目录运行，示例依赖数据已附在 [tests/data](../tests/data/README.md)。测试使用独立临时数据库，MCP 用真实本机 HTTP 和 stdio 子进程。保持默认单工作进程，测试会为并发场景单独设置配置。

```bash
uv pip check
ruff check .
ruff format --check .
pytest -q --durations=10
node tests/viewer.mjs
uv build --wheel
```

`pytest -m 'not native'` 可跳过计算，收集测试仍需 server、test 和 mcp。Node 18+ 的独立测试以模拟 fetch 检查同源请求、未就绪、去重和终态，不依赖 GUI。服务启动后可另执行 `python examples/research.py`。脚本将任务记录和经散列校验的文件存入 runs 下按 ID 命名的目录，需自行归档原始输入和环境。

## 0.2 验证记录

Linux x86-64，2 个 CPU 核的配额，8 GiB 内存上限，CPython 3.12.14、OpenMM 8.6.1 CPU、TMOL 1.1.0、torch 2.15.0+cpu、MCP SDK 1.30.0。基线 3d7884b 的 11 项用例通过，扩展后 20 项通过，约 79 秒。Starlette TestClient 对 httpx 有一条弃用警告。测试包含鉴权、非法输入、重试冲突、旧库、文件保留、清理、校验失败、并发取消、超时、进程复用、分页和真实引擎计算。

以下是一次通过本机 TCP 调用的记录。仅用于查验方法与数量级，原生版本、随机过程、并行归约和优化器会影响结果。不同结构的总分不能用来判断哪个蛋白更稳定。

| 流程 | 输入及观测 |
|---|---|
| TMOL 单结构、批量 | 1CRN 的单次 beta2016 为 31.16506，批量 [1CRN, 1UBQ] 为 [31.16508, 194.81929]。自动化测试另插入短肽检查分组后顺序、分项与逐位点总和 |
| 局部优化及 FastRelax | 另一次直接测试中 1CRN 仅放开 A:4 和 A:5，10 次迭代上限后约 28.085，自动测试对照其余原子的 PDB 坐标。HTTP FastRelax 一轮、每阶段上限 10，得到 −89.5483 |
| OpenMM 隐式溶剂 | 1UBQ 的 602 个重原子加氢后共 1231 个原子，ff14SB/GBn2 最小化由 −10372.22 至 −13101.89 kJ/mol。引用末态 PDB 再打分 −13101.41 kJ/mol，展示坐标舍入的影响 |
| 显式水和续算 | 1CRN 有 3 对二硫键，溶质 642 个原子。TIP3P 2273 个水、6 对 NaCl，共 7473 个原子。PME，1 bar、300 K，最小化上限 100，1 fs 步长，1000 步后续算 500 步。衔接势能 −97798.69059 和 −97798.69031 kJ/mol |
| 文件独立读回 | 使用 biotraj 读取两段 DCD，20 和 10 帧，末帧盒边长 42.64417 与 42.51806 Å，末帧同 PDB 最大坐标分量差约 0.00051 Å。自动化回归使用更短的 50+20 步，验证 CSV、盒矢量、坐标、步数、时间、HTTP Range 以及损坏检查点拒绝续算 |

1.5 ps 仅验证模拟流程，不支持平衡性质推断。未验证 GPU、非标准残基、跨主机网络、GUI、systemd 或生产负载。脚本不比较跨平台轨迹的逐位一致性。

## 增加引擎或协议

1. 在 pyproject.toml 声明可选依赖。为操作建立 RequestModel 子类，使用唯一的 operation 字面量，加入 models.Task 联合。队列对单结构、内联批量及续算分别生成摘要，其他输入形式须同步扩展哈希和脱敏测试。
2. 在 engines.py 注册同步适配器，内部延迟导入原生库，签名为 `(job, out, progress, parent)`。仅接受类型化选项。新建任务状态，避免修改进程级缓存。禁止客户端指定服务器路径、可执行表达式或反序列化对象。
3. 向 out 写平级产物，返回带单位、设备和方法信息的 JSON 兼容字典。worker 负责摘要、PDB、清单和进度协议。大数组要从摘要排除。操作自动出现在 OpenAPI、能力列表与同版 MCP 输入 schema。同步更新文档、原生数值参照、资源上限、失败恢复和集成测试。

## 0.3 验证记录

在上述 CPU 环境安装 PDBFixer 1.12.0。全套 28 项通过，约 101 秒，仍有一条 TestClient 弃用警告。另行构建并安装 wheel，通过本机 TCP 验收以下可选集成。输入和散列见[数据来源](../tests/data/README.md)。

| 输入 | 验收要点 |
|---|---|
| 1UBQ | A:6 χ1 从 −175.56° 调到 60°，四个重原子移动。测试撤销、重做、分支和错误时保持版本。环内旋转及带可疑缺口的旋转会失败。移去 NZ 后用 PDBFixer 恢复该原子 |
| 1UBQ | TMOL 建模 1231 个原子，检查逐原子梯度与标识。固定 pose，在三个原子的 x 方向取 ±0.002 Å，中心差分与梯度最大绝对差约 0.0092 评分单位/Å。A:6 LYS 换 SER，邻域 3 Å，χ 优化上限 8，检查未选区并用 OpenMM 直接接收 1220 个原子。另验 1CRN 拒绝替换二硫键位点 |
| 1UBQ | 指定 A:68 为 HIP，独立计算三项偏置能。只放开 A:6 的 22 个原子进行带位置目标的最小化，其他坐标未动。带偏置 MD 的 3+3 步续算检查几何连续性和表格步号，仅作协议测试 |
| 1BNA 和 4HHB | DNA 的两条链逐原子比对位移，原始双链用 amber14-all 加氢后共 758 原子，核对分项之和。血红蛋白保留 A 链并去水后共 1112 个原子，HEM 的铁坐标保持不变 |
| T4 溶菌酶 L99A 与对二甲苯 | 2621 原子，OBC2。相同 PDB 精度输入的直接 OpenMM 和 HTTP 服务结果均为 −25594.31418 kJ/mol。放开配体 18 个原子，最多 10 次迭代后约 −25696.844 kJ/mol。去除配体 CONECT 后拒绝计算 |
| 远程交互 | 官方 MCP 客户端用 stdio 和 Streamable HTTP 连接本地服务。检查令牌、Host、Origin、编辑和测量。无界面 PyMOL 独立回读 59.994°，完成历史切换、替换和位置拟合。Mol* 5.14 的解析器从编辑结果构建出 602 原子的模型。未实测桌面窗口、浏览器 WebGL 或跨主机 TLS 代理 |

### 可选集成复现

在仓库根目录、已激活的 CPU 环境运行。下面的拓扑只供本机验收。外部文件可能更新，测试会核对两个输入的固定散列。不要向生产拓扑目录下载未审核资料。临时目录在测试后自行归档或清理。

```bash
python tests/gradient_check.py
uv pip install 'pymol-open-source==3.2.0a0.post5859'
scratch=$(mktemp -d)
npm install --prefix "$scratch" --ignore-scripts molstar@5.14.0  # Node 22+
export MOLBRIDGE_AMBER_DIR="$scratch/amber"
mkdir "$MOLBRIDGE_AMBER_DIR"
src=https://raw.githubusercontent.com/choderalab/openmmtools/main/openmmtools/data/T4-lysozyme-L99A-implicit
digest=b63a05ad70c60fb94895532f28c7fd9579463230a1af3859b0c65e9e8085e758
curl -fsSL "$src/complex.prmtop" -o "$MOLBRIDGE_AMBER_DIR/$digest.prmtop"
curl -fsSL "$src/complex.crd" -o "$MOLBRIDGE_AMBER_DIR/lysozyme.crd"
export MOLBRIDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export MOLBRIDGE_DB="$scratch/jobs.sqlite" MOLBRIDGE_PORT=18793
export MOLBRIDGE_URL=http://127.0.0.1:18793 MOLBRIDGE_MCP=1
molbridge &
pid=$!
until curl -fsS "$MOLBRIDGE_URL/health"; do kill -0 "$pid" || break; sleep 1; done
python tests/amber_roundtrip.py "$MOLBRIDGE_AMBER_DIR"
NODE_PATH="$scratch/node_modules" node tests/molstar_roundtrip.mjs
python tests/pymol_roundtrip.py
python examples/check_devices.py
kill "$pid"
```

本次环境只有 CPU 和 Reference 平台。要求 GPU 时，设备验收脚本对两个真实任务均报告 cuda=false，进程返回 1。另以 OPENMM_PLATFORM=CUDA 和 TMOL_DEVICE=cuda 启动，两个任务分别报告无 CUDA 平台和 PyTorch 或 TMOL 的 CUDA 运行时不可用，未静默切换 CPU。此检查能发现配置未生效，不能代替 CUDA 实机的性能、精度及多卡调度测试。
