# HTTP v1、MCP 和交互集成

[编辑指南](editing.md) 给出完整的坐标、侧链、局部最小化、偏置和组分选择示例。

## 第一次提交

启动服务后，在装有 MolBridge 基础包的客户端设置 `MOLBRIDGE_URL` 与 `MOLBRIDGE_TOKEN`。下面在仓库根目录运行。网络等待应放到 GUI 线程之外。

```python
from pathlib import Path
from molbridge.client import Client

with Client() as c:
    pdb = Path("tests/data/1CRN.pdb").read_text()
    print(c.inspect(pdb))
    job = c.submit(
        dict(operation="tmol.score", pdb=pdb, per_residue=True, top_pairs=10)
    )
    done = c.wait(job["id"], on_update=lambda j: print(j["progress"]))
    print(done["summary"])
    c.download(job["id"], "residues.csv", "crn-residues.csv")
    child = c.submit(
        dict(
            operation="tmol.minimize",
            pdb={"job_id": job["id"]},
            movable_residues=["A:4", "A:5"],
        )
    )
    c.wait(child["id"])
    c.download(child["id"], "final.pdb", "local.pdb")
```

[完整示例](../examples/research.py) 包含 MD 和续算。SDK 的 submit 在传输错误时用同一键重试一次。要在进程重启后重发同一请求，请显式传入持久化的唯一 `key`。wait 超时不取消计算。download 验证长度和散列后替换本地目标。

## HTTP 合同

除健康检查和接口文档外，携带 `Authorization: Bearer <MOLBRIDGE_TOKEN>`。请求使用 JSON。完整模型及上下限见 [models.py](../src/molbridge/models.py) 和服务的 `/openapi.json`。

| 请求 | 行为 |
|---|---|
| GET /health | 检查控制进程和调度循环 |
| GET /v1/capabilities | 已安装包版本、操作、平台配置、并发、排队与执行总量、时限和存储预算。未探测驱动 |
| POST /v1/inspect | 传 `{"pdb":...}`。按链统计残基，检查 N、CA、C、O 及同链相邻 C–N 距离是否在 1.0–1.8 Å，列出其他残基。无化学修复 |
| POST /v1/geometry | 同步测量原子几何与邻域，支持结构引用，不占用计算队列 |
| POST /v1/jobs | 202 返回任务记录。可用请求头 Idempotency-Key，1–128 位字母、数字、点、短横或下划线。记录存在时同键同参数返回原任务，参数冲突返回 409 |
| GET /v1/jobs?limit=20 | 最近 1–100 条共享记录，按创建时间倒序 |
| GET /v1/jobs/{id} | 含 options、progress、summary、artifacts。wait_s=0–20 等待下一次更新或超时，include_result=true 附带完整 JSON 结果 |
| GET /v1/jobs/{id}/preview.pdb | MD 首次采样后可用，最多约每秒更新一次并发布末帧。只含溶质，首行记录累计步数。未就绪为 404 |
| GET /v1/jobs/{id}/artifacts/{name} | 成功后按清单文件名下载，支持 HTTP Range。清单给出 bytes 和 sha256。文件随记录到期 |
| GET /v1/jobs/{id}/tables/{table} | table 为 residues、pairs、observables、rmsf、gradients、changes 或 biases，须已生成相应 CSV。offset 从 0 起，limit 默认 20、最多 100。rows 内为 CSV 字符串，next_offset 为空表示结束 |
| DELETE /v1/jobs/{id} | 取消排队或执行中的任务，终态保持不变 |

状态由 queued 转为 running，再到 succeeded 或 failed。前两者可转为 cancelled。created、started、finished 为 Unix 秒。engine_version 在执行时记录。input_sha256 对输入 PDB 字节计算，批量时用 NUL 分隔，续算时指父检查点。parent_id 记录直接上游。成功任务有 result.json，单结构还有 final.pdb。数值基于引擎内部坐标，PDB 舍入后重新打分会有差异。请归档输入、参数、服务版本、文件和清单。

401 检查令牌，404 检查任务、文件及保留期，409 检查引用和幂等键，413 检查请求字节数和 Content-Length，422 检查输入，429 按 Retry-After 等待，503 检查引擎和调度器。化学和资源错误也可能在 202 之后以 failed 和 error 返回。

## 结构与选择

单结构传 PDB 文本或 `{"job_id":"32位小写十六进制ID"}` 引用成功任务的 final.pdb。可在引用中用 artifact 选择该任务已发布的 original.pdb 或 preview.pdb。服务校验散列并复制输入。批量传文本列表，1–16 项。每个结构 1–10000 个 ATOM/HETATM，坐标单位 Å，ASCII 合计不超过 100 万字符。整份请求带 Content-Length，最多 200 万字节。先提取单模型，去掉 MODEL/ENDMDL，选定 altLoc 并清空其标记，保证链、残基号、插入码和原子名组合唯一。

选择使用 `链:残基号[插入码]`，例如 `A:42`、`B:13A`、`:1`。检查引擎输出的标识。未知或重复选择会失败。预检无法判断侧链、价态或质子化是否合理。可疑链断点应先人工确认，分开断链并处理端基，避免引擎跨缺口建键。

## OpenMM

能量、最小化和 MD 的 forcefield 可选 ff14SB、ff19SB、amber14-all、amber19-all 或已备案的非周期 Amber 拓扑，solvent 为 vacuum、obc2、gbn2 或 tip3p，默认 ff14SB 真空。add_hydrogens 默认 false，启用时使用 ph（默认 7），报告 variants 和二硫键。已有氢需要人工复核。seed 默认 42，平台归约和加氢最小化可能引入差异。前三种环境为 NoCutoff，忽略晶胞。TIP3P 要求仅含溶质，使用立方盒、PME、Na⁺/Cl⁻ 中和。water 接受 padding_nm=1、cutoff_nm=0.9、salt_molar=0，盐浓度为额外盐的目标值。padding 遵循 OpenMM 的最小镜像间距语义。盒边长上限 8 nm，建系后上限 60000 原子。

- `openmm.edit` 按拓扑编辑或修复，无需力场。其他计算可通过 protonation 指定加氢形式，通过 biases 和 anchors 加入谐和偏置，局部最小化用 movable_residues。单位和限制见[编辑指南](editing.md)。
- `openmm.energy` 返回 potential_kj_mol。forces=true 返回与 final.pdb 顺序一致的 forces_kj_mol_nm，components=true 返回按系统 Force 索引和名称分组的势能。NonbondedForce 同时含多种相互作用。
- `openmm.minimize` 的 max_iterations 默认 200，tolerance_kj_mol_nm 默认 10。返回 initial_kj_mol 和末态势能。达到迭代上限也可能返回成功。最小化和 NVT 可用 `"ca_restraint":{"k_kj_mol_nm2":500,"residues":["A:1"]}`，省略 residues 时作用于全部 Cα。势能含相对初始位置的 kΔr²/2。
- `openmm.md` 使用 LangevinMiddle、HBonds，temperature_k=300，friction_per_ps=1，timestep_fs=1（最多 2）。minimize_iterations 默认 0，显式水必须指定正数。加压设 pressure_bar，仅允许无位置约束的显式水，使用 MonteCarloBarostat。先最小化再初始化速度。显式水应结合体系安排充分平衡。
- `openmm.resume` 只传 parent_job_id、steps 和可选 report_interval。父任务为本服务成功的 MD 或续算。核验系统、积分器、协议、PDB 和二进制检查点，保留速度、累计步数和时间。版本、平台、硬件不兼容时可能失败。不会重新加水或赋速。中断分段没有可用的中间检查点，建议分段并及时归档。

每段 1–1000 万步，仍受执行超时限制。显式 report_interval 必须整除 steps，最多 5000 帧，DCD 上限 256 MiB。省略时步距为 ceil(steps/100)，从末步向前排布，首帧步号为 first_report_step。trajectory.dcd 保持完整拓扑顺序，周期盒逐帧写入，未做重新成像。用 **final.pdb** 作为拓扑，不能用去水预览替代。observables.csv 列出步号、时间、势能、动能、温度、周期体积。至少三个 Cα 时还会对每帧全部 Cα 做 Kabsch 刚体配准，以本段起点为参考计算 RMSD，以采样帧均值计算逐位点总体 RMSF（rmsf.csv），均为 nm。多链跨周期边界需自行复核，续算会重置分析参考。system.xml、integrator.xml、state.xml、protocol.json 和 restart.chk 可供本地归档，服务不接受客户端上传的序列化对象。

## TMOL

- `tmol.score` 返回 score 与 weighted_terms。per_residue=true 以原生 block-pair 矩阵分摊贡献，保留对角项，每个非对角项在两端均分。top_pairs=1–500 会同时生成残基表及按绝对值排序的非零残基对，合并两个方向，包含相邻残基。分解最多 1024 个残基。总分不一致时拒绝返回。分解是归因约定，不能解释为结合自由能。
- `tmol.batch_score` 将输入按原子数分组，利用 PoseStack 并行打分，scores 和 weighted_terms 按原始顺序返回。任一输入失败会导致整批失败。跨不同蛋白比较总分无直接物理意义。
- `tmol.edit` 支持指定替换和侧链重排。评分时可给 `tmol.score` 设置 gradients=true 生成 gradients.csv。
- `tmol.minimize` 支持 space=cartesian（默认）或 chi 的扭转空间优化，max_iterations 默认 50，movable_residues 可限制移动的残基。其余原子固定在 TMOL 建模后的坐标。
- `tmol.relax` 调用上游 FastRelax 默认排斥项渐进方案、固定序列侧链重排和笛卡尔最小化。repeats 默认 1，iterations_per_stage 默认 30，分别最多 3 和 200。两种优化均返回 initial_score 和 score。

共用 seed=42 和 optimize_hydrogens=true。分项来自 beta2016 的原生加权结果。结构读入可能构建原子或优化氢，关闭氢优化也不会阻止补建缺失原子。引擎输出应与输入核对。

## MCP 和交互界面

在 Agent 机器安装 `.[mcp]`，stdio 宿主启动 `molbridge-mcp` 并注入 MOLBRIDGE_URL、MOLBRIDGE_TOKEN。工具包括 capabilities、inspect_structure、measure_geometry、submit、status、recent、read_table、cancel。用 `{"task":{"operation":"tmol.score","pdb":{"job_id":"<id>"},"per_residue":true}}` 复用已准备结构。status 默认仅返回摘要和清单，read_table 可读取局部数据。服务也可在同一端口启用 [Streamable HTTP](deploy.md)，两种传输共享工具和参数。向外部 AI 发送数据前确认授权。

PyMOL 可取 `cmd.get_pdbstr("polymer.protein", state=1)` 提交。后台用 `Client.preview(job_id)` 获取快照，在界面线程使用 `cmd.read_pdbstr(pdb, "mb_preview", state=1)` 更新专用对象。完整轨迹先下载两个文件，然后执行 `cmd.load("final.pdb", "mb_run")` 和 `cmd.load_traj("trajectory.dcd", "mb_run", state=1)`。

[浏览器示例](../examples/viewer.mjs) 通过同源代理 `/molbridge/v1/` 订阅最新预览，代理应鉴权、限制任务归属并保管服务令牌。Mol* 的 onFrame 回调可用 `plugin.builders.data.rawData({data: pdb})`、`plugin.builders.structure.parseTrajectory(data, "pdb")` 加载，替换旧对象并保留视角。用 AbortSignal 停止查看，不会取消任务。[编辑扩展](editing.md) 已用无界面 PyMOL 和 Mol* 解析器独立验收。

## 0.4 新增接口

- `openmm.minimize` 可传 `"trace_minimization":true`。下载 minimization.csv 或查询 `GET /v1/jobs/{id}/tables/minimization?offset=0&limit=20`。report 从 1 累计，iteration 是 OpenMM 原始编号。system_kj_mol 已包含用户偏置，penalty_kj_mol 是优化器为距离约束临时引入的罚能，penalty_kj_mol_nm2 是相应力常数，max_relative_constraint_error 无量纲。返回 minimization_reports。初态已满足要求时可能只有表头。详见[解读限制](v0.4.md)。
- `openmm.md` 可用 `"measurements":[["A:1:CA","A:2:CA"]]` 被动记录距离（Å）、角度或有符号二面角（度），每组 2–4 个不同原子。续算继承同一选择，读 measurements.csv 或 measurements 表。biases 会施力，单独记录。
- `{"operation":"openmm.frame","parent_job_id":"<32位任务ID>","frame_index":0}` 读取成功 MD 或续算段的首个采样帧。以 observables.csv 为准，返回绝对 step、time_ps 和溶质 PDB。选帧丢弃溶剂盒、速度与积分器状态，继续动力学请用 openmm.resume。
- `tmol.score` 可传 `"interaction":{"left":["A:1"],"right":["A:2"]}`。两组内外均不得重复，最多 8192 个跨组对，体系最多 1024 个残基。返回双向加权项和总分，单位为 TMOL 评分单位。
