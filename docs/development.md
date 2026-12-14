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
