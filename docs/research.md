# 选型调研与决策记录

调研日期为 2026-12-14。目标场景是一个小组在内网共享一台配置好科学软件的服务器。研究者关心结构是否按预期处理、能否拿回分值和坐标、脚本能否批量调用，以及计算失败是否影响后续任务。

## 方法与证据范围

使用 GitHub 仓库检索，查询包括 `openmm mcp`、`molecular dynamics server`、`molecular simulation REST API`、`tmol molecular`、`openmm remote`、`qcfractal`、`biosimspace` 和 `molecular dynamics workflow`。按是否能执行真实分子计算、是否提供服务或可复用计算层筛选，并沿依赖补查上游项目。例如 [QBT-Labs/openmm-mcp](https://github.com/QBT-Labs/openmm-mcp) 的 OpenMM 指交易工具，已排除。未在抽查结果中找到同时覆盖这两套引擎及目标调用方式的现成项目。搜索不保证穷尽。

核心引擎按已安装 wheel 读源码并运行。外围项目核对仓库说明和许可证，另抽查 QCEngine 与 QCFractal 实现。成熟度判断依据为发布方式、可见测试、文档、已有客户端和职责范围，未对第三方服务做负载测试或安全审计。下列 GitHub 链接可继续查阅当前上游，默认分支可能变化。

## 0.1 基线调查和引擎边界

### TMOL 1.1.0

[发行版](https://pypi.org/project/tmol/1.1.0/) · [教程](https://rosettacommons.github.io/tmol/latest/quickstart.html) · [结构读写](https://github.com/RosettaCommons/tmol/blob/master/tmol/io/_structure_io.py) · [评分实现](https://github.com/RosettaCommons/tmol/blob/master/tmol/score/_score_function.py) · [许可证](https://github.com/RosettaCommons/tmol/blob/master/LICENSE)

- 发行包的 tmol/__init__.py 先加载原生算子，再按需导出高层功能。PyTorch、原生算子和 GPU 运行时需要匹配。选用已有 Linux CPU wheel 测试，避免在请求入口编译扩展。
- pose_stack_from_file 接受流、模型号和格式，通过 AtomArray 构建 PoseStack。上游可读 PDB、CIF、MOL2、SDF，读入能力和力场覆盖应分别验证。首版传 StringIO 和显式 pdb 格式。file_from_pose_stack 直接生成文本。
- beta2016_score_function 产生评分函数。render_whole_pose_scoring_module 针对固定拓扑构造模块，默认返回每个 pose 的加权总分。PoseStackBuilder.from_poses 将兼容的化学数据库和不同长度坐标组合成带填充的批次。对两个三甘氨酸样例实测 sum_terms=False 返回 25×2 张量，按 all_score_types 的原生顺序命名并核对列和。批次内尺寸差异太大会浪费填充空间，建议按相近长度分组。
- run_cart_min 使用原生 CartesianSfxnNetwork 和默认 LBFGS_Armijo，限制 max_iter。上游还提供扭转空间优化、约束、侧链打包和 FastRelax。选择移动区域、构象采样和评分权重都需明确的科学语义，暂不把它们压缩为一个“优化强度”。
- 发布包 LICENSE 为 BSD-3-Clause。若分发二进制或数据库还应检查随附第三方声明、独立数据和依赖条款。

### OpenMM 8.6.1

[用户指南](https://docs.openmm.org/latest/userguide/) · [ForceField](https://github.com/openmm/openmm/blob/master/wrappers/python/openmm/app/forcefield.py) · [Modeller](https://github.com/openmm/openmm/blob/master/wrappers/python/openmm/app/modeller.py) · [Simulation](https://github.com/openmm/openmm/blob/master/wrappers/python/openmm/app/simulation.py) · [授权说明](https://docs.openmm.org/latest/userguide/library/01_introduction.html#license)

- 应用层处理 PDB、拓扑、力场模板、加氢、溶剂、模拟和报告器。底层 System 描述粒子、力与约束，Context 持有平台状态。按任务构建后，使用同一 Context 获取初末状态。仅在需要时提取力，显式换算 kJ/mol、nm、ps。
- Modeller.addHydrogens 内含随机放置及局部最小化，可能改变输入能量。默认关闭，启用时固定 Python 随机种子。速度和随机积分器另设原生种子。并行归约和平台差异仍可能改变轨迹。Simulation.minimizeEnergy 的 maxIterations=0 会取消上限，远程接口要求正数。
- ForceField 源码在加载和建系时可执行 XML 内脚本，内置 implicit/obc2.xml 也包含脚本。只映射管理员安装的力场，拒绝用户 XML、服务器文件路径、Python 表达式和动态导入。Amber 蛋白参数与 OBC2 组合的验收只证明能运行，具体研究须选择经过相应体系验证的参数组合。
- 原生还支持 PME、显式水、GPU、CustomForce、检查点和 DCD 等。周期模拟需要保存盒子、拓扑、速度和重启状态，单独传末帧 PDB 会丢信息，首版限非周期短任务。
- 上游说明将 API、Reference、CPU 和应用层列为 MIT，CUDA、HIP 和 OpenCL 平台列为 LGPL，另有第三方组件。重新分发镜像时需逐组件保留相应声明并核对源码义务。

## 同类项目与复用决策

| 项目及许可证 | 架构和成熟度依据 | 对 MolBridge 的意义 |
|---|---|---|
| [OpenMM MCP Server](https://github.com/PhelanShao/openmm-mcp-server) · GPL-3.0 | OpenMM/Abacus 工具、模板、任务控制、状态与分析，仓库给出启动器和测试脚本。高级 MD 工具声明 50 多个参数，未验证其并发和隔离 | 参考异步状态体验。保留少量有明确约束的操作，独立实现跨协议服务 |
| [NanoVer](https://github.com/IRL2/nanover-server-py) · MIT | 有 Conda 包、实时 OpenMM 服务、录制回放、XR 客户端。目标是交互式动力学 | 实时交互优先评估其服务和客户端协议。首版完成后一次取结果，避免维护常驻模拟会话 |
| [QCFractal](https://github.com/MolSSI/QCFractal) · BSD-3-Clause | 面向大量计算与持久记录。[TaskSocket](https://github.com/MolSSI/QCFractal/blob/master/qcfractal/qcfractal/components/tasks/socket.py) 对 manager、任务认领和结果归属做检查。已有数据库和分布式管理体系 | 多机调度和长期归档时值得评估。单机采用简化状态机，避免引入管理节点 |
| [QCEngine](https://github.com/MolSSI/QCEngine) · BSD-3-Clause | 有统一 QCSchema 和多个程序适配器。[OpenMMHarness](https://github.com/MolSSI/QCEngine/blob/master/qcengine/programs/openmm.py) 使用 OpenFF、RDKit 等，缓存 System，实现 energy 和 gradient | 已有 QCSchema 小分子工作流可直接复用。当前需要蛋白 PDB、末态和 MD，直接使用 OpenMM app |
| [BioSimSpace](https://github.com/OpenBioSim/biosimspace) · GPL-3.0 | 有论文、工作流组件和跨引擎进程控制，依赖 Sire 和相应模拟程序 | 多程序准备流程可由客户端编排。避免为两种不同的计算语义引入第二套分子对象模型 |
| [PDBFixer](https://github.com/openmm/pdbfixer) · MIT | 成熟的 OpenMM 结构准备工具，支持补重原子、氢和缺失环 | 需修复时在提交前显式使用并保存修复记录，避免服务静默改结构 |
| [openmmforcefields](https://github.com/openmm/openmmforcefields) · MIT | AMBER、CHARMM、OpenFF、GAFF 等模板与参数化生态，另有外部依赖和数据授权 | 配体参数化优先复用，须先定义键级、电荷和参数来源 |
| [openmmtools](https://github.com/choderalab/openmmtools) · MIT | 已有 REMD、SAMS 和存储工具，面向增强采样 | 长时采样先解决检查点和结果存储，再考虑接入 |

许可证列指所查仓库代码。此项目通过依赖直接使用 OpenMM、TMOL 和 [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 等，未复制上述对比项目的代码。MolBridge 自身代码采用 [MIT 许可证](../LICENSE)，该许可不改变依赖项与第三方数据的条款。

## 0.2 复审与决定

复审以 3d7884b 为基线。逐一运行原来的 11 个测试，阅读安装包的模型构建、打分、优化、溶剂化、报告器和重启实现，并用两个晶体结构检验关键假设。上文保留首版选择的历史背景。以下为本轮取舍，实际可用合同以 [API](api.md) 为准。

### 直接对照

| 项目与抽查材料 | 观察 | 采用与限制 |
|---|---|---|
| Demotic [说明](https://github.com/Hazqeel09/demotic/blob/34ed2dba9d394a8eab28549d13a3b0e2aa937e1d/README.md) 和 [benchmark](https://github.com/Hazqeel09/demotic/blob/34ed2dba9d394a8eab28549d13a3b0e2aa937e1d/benchmarks/benchmark_demotic.py) | 区分方法来源、评分、选择和结构操作，脚本用 1UBQ 比较单结构及批量评分，另有形式验证相关声明 | 借鉴真实结构基准和方法标识。代码采用 Modified MIT，未引入其实现。数学性质、数值实现、力场有效性和实验预测需要不同证据，未据其宣传认定物理准确性 |
| MDClaw [生产流程](https://github.com/matsunagalab/mdclaw/blob/6955ae88bf0917c5a1c087a2bc33f5269dae0755/skills/md-production/SKILL.md) 和 [工具注册测试](https://github.com/matsunagalab/mdclaw/blob/6955ae88bf0917c5a1c087a2bc33f5269dae0755/tests/test_registry.py) | Agent 技能和 CLI 分开，生产节点继承平衡节点条件，支持结果图、显示和外部调度 | 采用父任务 ID、继承协议、独立产物和可恢复查询。服务不会自行宣称平衡。保留一个本地队列，未内置 AmberTools、Slurm 管理或整个研究项目图 |
| NovoMCP [架构](https://github.com/NovoMCP/novomcp/blob/2fb2fe5cac5a1c48f469882c845f197ad5ee8dfd/README.md) 和 [spine.py](https://github.com/NovoMCP/novomcp/blob/2fb2fe5cac5a1c48f469882c845f197ad5ee8dfd/orchestrator/src/novomcp/mcp/spine.py) | 入口共享执行层，AuthGate、UsageMeter 和 AuditSink 分离。README 与源码的路径和计量接口名称有出入，以源码为准 | 共享 Pydantic 合同和 HTTP 作业生命周期，MCP 不另外调度。保留请求指纹和结果来源。未引入计费和商业授权受限的编排核心 |
| [tmol-mutscan](https://github.com/pablo-arantes/tmol-mutscan) 与上文的 NanoVer、QCFractal | 批量张量、实时运动会话、持久分布式记录分别有不同的吞吐和状态要求 | 采用小批次和低频最新帧。逐步实时施力、长期归档和跨机调度要用独立协议，不能把短任务队列当作实时控制环 |

同类项目仅核查公开材料和注明的源码，未执行它们的基准、许可证审计或部署评估。上述功能独立实现。未把不同项目、设备和负载下的速度数字并列排名。

### 两个引擎的能力边界

- **TMOL 输入和化学**。高层 AtomArray、PoseStack、PDBInfo、参数库和上下文可复用，支持多种格式、非标准组分与金属处理。需要区分读取、建模、重建缺失原子和具有参数支持。此版先保留标准蛋白输入的链和残基标识，加入主链检查与残基数守卫。异构配体和核酸仍需独立数据集、键级、电荷与参数来源验收。
- **TMOL 评分和优化**。检查了 [ScoreFunction](https://github.com/RosettaCommons/tmol/blob/38ed9ebe86e9d275d945600170d0dc6181a1935a/tmol/score/_score_function.py)、安装包的 run_cart_min、run_kin_min、PackerTask、pack_rotamers 和 fast_relax。逐项矩阵在 1CRN 上存在超过 5 个分数单位的方向差，不能只读上三角。使用完整矩阵核对总和，逐位点分摊。Cartesian 的原子掩码直接表达局部固定，扭转空间则需要 FoldForest、跳跃和下游联动语义。普通 PackerTask 的默认采样器仅为 FallbackSampler，实测单纯 restrict_to_repacking 会原样返回。选用 FastRelax 自带采样和渐进权重，最终重建评分模块。未开放可变外部权重、任意约束代码、序列设计和任意自动求导图。跨请求缓存渲染图需要证明拓扑与化学状态一致。
- **OpenMM 应用层**。PDB/PDBx、Amber、CHARMM、GROMACS、Modeller、ForceField 与 openmmforcefields 可以处理不同的拓扑和参数来源。当前固定 Amber 蛋白模板和明确水模型，用原生加氢、离子、PME 与 HBonds 组合。不同模型的能量零点和环境不同。输入晶胞可能来自晶格，计算前清除。双层建系、自定义外部模板和 PDBFixer 缺失环建模都会改变科学假设，需要单独追踪。
- **OpenMM 核心层**。System、Force、Integrator、Context、State 和 Platform 分工明确。Force groups 用于诊断，可包含多个物理项。支持 LangevinMiddle、可选 Monte Carlo 控压和受限的固定公式 CustomExternalForce。更高阶能力包括多时间步、极化、可变参数、偏置与增强采样、Torch 插件和多平台调度。开放这些功能前需要相应参数验证、估计量与收敛检验。参见 [应用指南](https://docs.openmm.org/latest/userguide/application/02_running_sims.html)、[高级模拟](https://docs.openmm.org/latest/userguide/application/04_advanced_sim_examples.html) 和 [平台属性](https://docs.openmm.org/latest/userguide/library/04_platform_specifics.html)。
- **轨迹和续算**。PDB 丢失速度和内部随机状态。XML State 有利于交换，二进制 [Checkpoint](https://docs.openmm.org/latest/api-python/generated/openmm.app.simulation.Simulation.html) 对硬件和版本敏感。采用分段检查点、拓扑、协议、DCD 和独立日志。流式累积对齐后的 Cα 方差，避免把所有帧堆到内存。更复杂的成像和多段分析可由 MDTraj 或 MDAnalysis 读取完整轨迹后完成。

### 服务审查

| 基线问题 | 改动与代价 |
|---|---|
| 每次新进程重复导入，单队列阻塞后续短作业 | 保留单控制进程和 SQLite 条件更新，提供多个可重用子进程。一次 1CRN 直接探查中首次评分 12.94 秒，再次约 0.19 秒，受缓存和机器负载影响。失败时回收，定期轮换，代价是空闲内存和显存占用 |
| 混合长度批量全部填充至最长 | 按原子数分组，最大尺寸比取 2，组内填充原子目标上限 32000。经验阈值可按硬件基准调整，不能保证不会耗尽显存 |
| 内联结果迫使 Agent 反复传坐标，重发重复计算 | 兼容 v1，加入引用、幂等键、长轮询、分页表和文件清单。只公布受控文件，独立预览降低可视化传输量。完整 JSON 保留旧行为，大数组优先流式下载 |
| 旧版只保留末帧，无可核对的轨迹和重启状态 | 成功分段独立保存，父记录在子任务活动时保留。损坏拒绝重启。清单发布有预算，实际磁盘仍需操作系统配额 |
| 令牌等价于整个组权限 | 新增 recent 后共享令牌可以枚举近期任务。仅限互信域。未实现多租户身份、对象授权、不可抵赖审计或恶意原生代码隔离 |

## 0.3 引擎和交互复审

本轮从用户希望保持不变的量出发区分计算。直接改角要求几何可预期，重排要求局部身份和构象可控，能量优化要求受力模型和自由度明确。为这些目标分别保留原始坐标编辑、离散构象打包、扭转最小化及力场计算。实际验收和反例见[开发记录](development.md)。

| 上游实现与取舍 | 在服务中的处理 |
|---|---|
| [TMOL 原生替换实现](https://github.com/RosettaCommons/tmol/blob/38ed9ebe86e9d275d945600170d0dc6181a1935a/tmol/pack/_mutate.py) 用 PackerTask 表达位置身份和可采样的构象。普通打包默认采样器不足以重建侧链。单点辅助函数也无法同时表达多个目标、仅重排邻域和其余位点冻结 | 直接组合上游 PackerPalette、位置掩码、Dunbrack、FixedAAChiSampler 与 IncludeCurrentSampler。检查替换前后的身份和位置映射。明确指定采样区域，避免无意对整条蛋白重排 |
| TMOL 1.1.0 的 FoldForest、MoveMap、run_kin_min 和可微评分模块支持坐标或扭转自由度。沿骨架联动可能超出用户选区 | 开放侧链扭转掩码，恢复未选区的浮点重建误差。评分梯度在固定 pose 的同一拓扑上求导，并以中心差分抽查。未将外部优化器、表达式或随机序列搜索作为远程入口 |
| [OpenMM Modeller](https://docs.openmm.org/latest/api-python/generated/openmm.app.modeller.Modeller.html)、[PDBFixer](https://github.com/openmm/pdbfixer/blob/master/pdbfixer/pdbfixer.py) 和 [PyMOL editing](https://github.com/schrodinger/pymol-open-source/blob/f146d4c615b772e9aadf8bc65d8d8e5e2e264d67/modules/pymol/editing.py) 各自提供组分处理、模板修复及四原子交互 | 服务端使用 OpenMM 键图和坐标旋转，避免安装图形界面。检查中间键是否可独立切分。缺重原子时使用 PDBFixer 1.12 的 findMissingAtoms 与 addMissingAtoms。缺环需要额外结构证据，保持显式边界 |
| [CustomTorsionForce](https://docs.openmm.org/latest/api-python/generated/openmm.openmm.CustomTorsionForce.html) 和原生键角力支持目标几何。直接平方角差会把跨 ±180° 的小偏差当作大角度 | 用 atan2 包裹扭转角偏差。单点、局部优化、MD、续算共用力和单位，按力组与独立公式对照。绝对位置偏置配合局部自由区实现拖动后拟合 |
| [openmmforcefields](https://github.com/openmm/openmmforcefields/blob/0edd3bb8111b400db01f0a9666091bf8a9247baf/docs/userguide.md) 支持 OpenFF、GAFF 等模板生成，涉及明确的分子图、质子化、电荷方法与缓存。仅靠 HETATM 不能可靠决定这些信息 | 支持内置组合模板以及 [AmberPrmtopFile](https://docs.openmm.org/latest/api-python/generated/openmm.app.amberprmtopfile.AmberPrmtopFile.html) 载入已审核、固定拓扑。从 [openmmtools LysozymeImplicit](https://github.com/choderalab/openmmtools/blob/main/openmmtools/testsystems.py) 取独立样本。核对图只能识别部分错配，参数物理质量仍需人工审查 |
| [Mol* 结构构建器](https://github.com/molstar/molstar/blob/2eb3f1c50a4786c1c480c1e09e24c6e28231d9f4/packages/plugin/core/src/state/builder/structure.ts) 按插件节点管理模型。PyMOL 的对象和命令需要留在界面线程。MCP [Python SDK](https://github.com/modelcontextprotocol/python-sdk) 支持 stateless Streamable HTTP | 共享任务 ID 和散列，历史由客户端管理，读取几何不经过长队列。坐标编辑仍会排队，支持逐次操作，暂不提供每个鼠标事件触发的实时力反馈。远程 MCP 使用同一鉴权和 HTTP 逻辑，浏览器通过独立的同源代理 |
