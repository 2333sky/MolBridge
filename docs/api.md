# 接口和客户端

## HTTP v1

除健康检查和接口文档外，携带 `Authorization: Bearer <MOLBRIDGE_TOKEN>`。请求使用 JSON。可将下面的命令放在启动服务后的终端运行。

```bash
base=${MOLBRIDGE_URL:-http://127.0.0.1:8787}
auth="Authorization: Bearer $MOLBRIDGE_TOKEN"
curl -fsS -H "$auth" "$base/v1/capabilities"
python -c 'import json; print(json.dumps(dict(operation="tmol.score",pdb=open("examples/gly.pdb").read())))' > task.json
id=$(curl -fsS -H "$auth" -H 'Content-Type: application/json' --data-binary @task.json "$base/v1/jobs" | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
curl -fsS -H "$auth" "$base/v1/jobs/$id"
# 完成后
curl -fsS -H "$auth" "$base/v1/jobs/$id?include_result=true"
```

| 请求 | 行为 |
|---|---|
| GET /health | 进程和队列循环是否存活 |
| GET /v1/capabilities | 已安装的包和版本、可提交操作、容量、执行时限和保留时间。未探测驱动或实际加载原生库 |
| POST /v1/jobs | 202 返回包含 id 的 queued 记录。每次提交都会新建任务 |
| GET /v1/jobs/{id} | 默认只取元数据。加 `?include_result=true` 返回 result，未成功时为 null |
| DELETE /v1/jobs/{id} | 取消排队或执行中的任务，终态保持不变。不会擦除归档 |

状态由 `queued` 转为 `running`，再到 `succeeded` 或 `failed`。前两种状态都可转为 `cancelled`。建议 1–5 秒轮询一次。失败详情见 error。created、started、finished 为 Unix 秒。options 记录默认值在内的计算参数，engine_version 是执行时的发行版版本。input_sha256 对原始 ASCII PDB 计算，批量时先以单个 NUL 分隔拼接。客户端需要自行保存原始输入、返回 JSON 和部署环境版本。

401 检查令牌，404 表示不存在或已过期，413 检查 Content-Length 和大小，422 检查参数，429 按 Retry-After 等待，503 检查引擎安装或队列进程。若提交后连接中断，自动重发可能重复计算。结构化学错误可能在 202 后由引擎报告。

## 输入与单位

必填 operation 和 pdb。传 PDB 文本，批量操作传文本数组。每个结构 1–10000 个 ATOM/HETATM，坐标单位 Å，ASCII 文本合计最多 100 万字符。请先提取单一模型并去除 MODEL/ENDMDL、选定 altLoc 后清空其标记。整个 JSON 请求最多 200 万字节，必须带 Content-Length。拒绝未知字段。完整上下限见 [类型定义](../src/molbridge/models.py) 和 OpenAPI。

OpenMM 共用 forcefield（ff14SB 或 ff19SB，默认前者）、solvent（vacuum 或 obc2，默认前者）、add_hydrogens（默认 false）、ph（加氢时默认 7）和 seed（默认 42）。Modeller.addHydrogens 会放置缺失氢并优化，已有氢的状态需自行检查。要评估原始全原子坐标，请关闭加氢。NoCutoff 按非周期全相互作用计算，大体系成本高。

| 操作 | 额外输入 | 主要 result 字段 |
|---|---|---|
| openmm.energy | forces 默认 false | potential_kj_mol，可选 forces_kj_mol_nm 为 N×3 数组，顺序对应输出 pdb |
| openmm.minimize | max_iterations 默认 200，tolerance_kj_mol_nm 默认 10 | initial_kj_mol、potential_kj_mol。迭代上限和力分量均方根阈值由原生最小化器处理 |
| openmm.md | steps 必填 1–100000，temperature_k 默认 300，timestep_fs 默认 1，friction_per_ps 默认 1 | initial_kj_mol、potential_kj_mol、time_ps。使用 HBonds 约束，按温度初始化速度，不预先最小化 |
| tmol.score | 无 | score |
| tmol.batch_score | pdb 为有序列表 | scores 和 weighted_terms。每一项对应同序数组，分项之和为总分。任一输入失败会导致整批失败 |
| tmol.minimize | max_iterations 默认 50 | initial_score、score，使用原生笛卡尔优化器 |

除批量外均返回 pdb。OpenMM 另含 platform、atoms、parameters，TMOL 含 device、torch、function。PDB 会舍入坐标，引擎也可能补原子或改变编号，重新打分时需核对映射。能量对应写文件前的内部坐标。成功仅代表调用完成，达到最大迭代数也可能返回，不能据此认定收敛。

## MCP

在 Agent 所在机器安装本项目的 mcp extra。配置支持 stdio 的 MCP 宿主，以下两个环境变量的值应由宿主的秘密管理功能注入或本地替换。路径换为客户端虚拟环境中的绝对路径。

```json
{
  "mcpServers": {
    "molbridge": {
      "command": "/opt/client/.venv/bin/molbridge-mcp",
      "env": {
        "MOLBRIDGE_URL": "http://127.0.0.1:8787",
        "MOLBRIDGE_TOKEN": "<secret>"
      }
    }
  }
}
```

先调用 capabilities，再调用 submit，参数为 `{"task":{"operation":"tmol.score","pdb":"<完整 PDB 文本>"}}`。用 status 传入 job_id，成功后再设 include_result=true。cancel 同样使用 job_id。MCP 代理在本地通过 stdio 通信，连接远端走 HTTP。项目未开放远端 MCP 会话端口。大型 PDB 和力数组容易超过模型上下文，批量工作建议直接用 HTTP。向外部 AI 传递结构前请确认数据授权。

## 科研程序

[Python 客户端](../examples/client.py) 的 compute 接收和 HTTP 相同的字典。将 examples 加入 Python 模块搜索路径并安装 httpx 后，PyMOL 内可按下例调用。该同步示例会阻塞界面，插件应把网络等待移出 UI 线程。

```python
from pymol import cmd
from client import compute

pdb = cmd.get_pdbstr("polymer.protein", state=1)
job = compute({"operation": "openmm.minimize", "pdb": pdb, "add_hydrogens": True})
cmd.read_pdbstr(job["result"]["pdb"], "minimized")
```

Mol* 可让同源应用后端保管令牌、校验用户和任务归属，并将末态 pdb 作为文本返回前端。前端用 `plugin.builders.data.rawData({data: pdb})` 创建数据，再以 `plugin.builders.structure.parseTrajectory(data, 'pdb')` 加载。服务未开启跨域通配。上述两个客户端是集成指引，未在 GUI 内测试。
