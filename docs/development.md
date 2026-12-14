# 开发与验收

按 README 安装全部 extra。开发时将安装命令中的项目参数换成 `-e '.[server,openmm,tmol,mcp,test]'`。在仓库根目录执行以下命令。

```bash
uv pip check
ruff check .
ruff format --check .
pytest -q --durations=7
```

`pytest -m 'not native'` 可跳过计算，但测试收集仍需要 server、test 和 mcp。原生测试需要两个引擎。测试创建独立临时数据库，MCP 集成测试启动本机临时端口、真实服务与 stdio 子进程。不要指向生产库。

## 本次记录

Linux x86-64、Python 3.12.14、OpenMM 8.6.1、TMOL 1.1.0、torch 2.15.0+cpu、MCP SDK 1.30.0。使用 constraints-cpu.txt 在新环境构建安装后，11 项测试通过，耗时 54.23 秒。Starlette TestClient 对 httpx 发出一条弃用警告，后续升级需关注其客户端依赖。基准输入 examples/gly.pdb 为手工构造的 13 个重原子的三甘氨酸，仅用于回归。

- 六种运算覆盖力向量数、势能下降、MD 模拟时间、TMOL 总分约 7.46、最小化下降，以及两个不同构象批量分项求和。
- HTTP 检查鉴权、非法字段、体积约束、未知 ID、计算失败恢复、容量、取消和超时。数据库重开测试模拟中断，核对运行中任务失败、等待任务保留。
- 官方 MCP ClientSession 经 stdio 和 TCP 提交 OpenMM 能量任务并取回 24 原子结果。另用示例客户端实际跑通 HTTP 最小化。某次 ff14SB 真空结果约为 −223.79 到 −495.90 kJ/mol。不要将末位数值当作跨平台验收标准。
- 单次测试中 TMOL 打分、最小化和批量操作分别约 22、16、11 秒，包含进程冷启动。小样本受文件缓存和负载影响，不能推算大体系吞吐量。

尚未验收 GPU、多主机传输、systemd、GUI、生产规模负载和非标准残基。计算链路测试不替代科学方法验证。

## 增加引擎

1. 在 pyproject.toml 声明可选依赖。为操作建立继承 RequestModel 的模型，使用唯一的 `引擎名.操作名` 字面量，加入 models.Task 联合。当前队列要求 pdb 为文本或文本列表，其他格式应同时扩展输入摘要和脱敏逻辑。
2. 在 engines.py 注册同步函数，内部延迟导入原生库。键默认对应 Python 发行包名，若名称不同请修改 queue.available。仅接受受约束参数，返回含单位、方法和设备信息的 JSON 兼容结果。不要将令牌、用户路径、任意代码或反序列化对象传给计算引擎。
3. worker 通过标准输入读任务，向临时文件写结果，避免引擎标准输出破坏协议。queue 以条件更新防止完成事件覆盖 cancelled。新增操作自动出现在 OpenAPI、能力列表与同版 MCP 输入 schema 中。
4. 加入真实数值参照、非法输入、失败恢复和端到端测试。更新依赖约束、部署文档、许可证调查和适用体系说明。
