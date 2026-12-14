# 选型调研与决策记录

调研日期为 2026-12-14。目标场景是一个小组在内网共享一台配置好科学软件的服务器。研究者关心结构是否按预期处理、能否拿回分值和坐标、脚本能否批量调用，以及计算失败是否影响后续任务。

## 方法与证据范围

使用 GitHub 仓库检索，查询包括 `openmm mcp`、`molecular dynamics server`、`molecular simulation REST API`、`tmol molecular`、`openmm remote`、`qcfractal`、`biosimspace` 和 `molecular dynamics workflow`。按是否能执行真实分子计算、是否提供服务或可复用计算层筛选，并沿依赖补查上游项目。例如 [QBT-Labs/openmm-mcp](https://github.com/QBT-Labs/openmm-mcp) 的 OpenMM 指交易工具，已排除。未在抽查结果中找到同时覆盖这两套引擎及目标调用方式的现成项目。搜索不保证穷尽。

核心引擎按已安装 wheel 读源码并运行。外围项目核对仓库说明和许可证，另抽查 QCEngine 与 QCFractal 实现。成熟度判断依据为发布方式、可见测试、文档、已有客户端和职责范围，未对第三方服务做负载测试或安全审计。下列 GitHub 链接可继续查阅当前上游，默认分支可能变化。

## 引擎边界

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

许可证列指所查仓库代码。此项目通过依赖直接使用 OpenMM、TMOL 和 [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 等，未复制上述对比项目的代码。没有代仓库所有者指定 MolBridge 自身的开源许可证。

## 架构取舍与路线

1. 复用两套引擎的 Python API，选择 FastAPI/Pydantic 做 HTTP、校验与 OpenAPI。MCP 官方 SDK 在客户端通过 stdio 提供四个工具。仅维护一个版本化计算入口，HTTP 也可服务非 Python 应用。MCP 客户端与服务端宜用同一版模型。
2. 单进程控制队列，SQLite 持久化，单次启动一个本地工作子进程。与直接在 Web 线程内计算相比，原生崩溃、超时和强制取消可局限在任务内。代价为重复导入和初始化。单机小组无需配置外部消息代理。高并发和低延迟交互场景需重新测量。
3. 下一步收集实际体系的等待时间、冷启动占比、内存和失败类型。若初始化占主要成本，先评估每设备常驻进程和有界拓扑缓存，验证取消后可回收 GPU。若瓶颈是结构交换，优先增加 mmCIF、原子映射和独立文件存储。
4. 长模拟应先支持可验证的检查点、轨迹、版本化参数和存储配额。跨用户部署需实现身份与结果归属、审计和资源隔离。跨机规模再比较已有调度器与 QCFractal 的接入成本。PyMOL 和 Mol* 插件以稳定的 HTTP 合同为基础独立演进。
