# 交互编辑与局部优化

在服务器启动 [MolBridge](../README.md)，客户端安装基础包并设置 MOLBRIDGE_URL 和 MOLBRIDGE_TOKEN。下面从仓库根目录运行。编辑、优化和模拟都是独立任务，服务端保留每个成功结果。测量直接在 HTTP 进程执行，无需等待计算进程空闲。

## 对同一份输入比较两个分支

```python
from pathlib import Path
from molbridge.client import Client, Editor

with Client() as client:
    editor = Editor(client, Path("tests/data/1UBQ.pdb").read_text())
    chi = ["A:6:N", "A:6:CA", "A:6:CB", "A:6:CG"]
    print(
        editor.measure(measurements=[chi], center="A:6:CA", radius_angstrom=4, limit=8)
    )
    turn = editor.apply(moves=[dict(kind="torsion", atoms=chi, degrees=60)])
    print(editor.measure(measurements=[chi]))
    print(client.table(turn["id"], "changes"))
    editor.undo()
    edit = editor.apply(
        "tmol.edit",
        replacements=[dict(residue="A:6", expected="LYS", identity="SER")],
        shell_angstrom=3,
        chi_iterations=8,
    )
    print(edit["summary"]["packed_residues"])
    local = editor.apply(
        "openmm.minimize",
        movable_residues=["A:5", "A:6", "A:7"],
        solvent="gbn2",
        max_iterations=100,
    )
    client.download(local["id"], "final.pdb", "local.pdb")
    print(editor.undo(), editor.redo())
```

Editor 只在成功后推进本地指针。撤销后再提交会截断当前重做列表，之前的成功任务仍可以 ID 访问。首次编辑上传原文，之后可跨客户端把 `{"job_id":"…","artifact":"original.pdb"}` 传给 pdb 回到输入，省略 artifact 则复用 final.pdb。parent_id 和 options.source_artifact 记录来源。恢复 MD 必须走 openmm.resume。任务有保留期，编辑历史不会自动延长其寿命。请下载需要长期保存的版本。

每次 openmm.edit 或 tmol.edit 生成 original.pdb、final.pdb 和 changes.csv。按链、残基号、插入码及原子名匹配，记录新增、删除、残基改名或移动，位移和末态坐标为 Å。比较原始输入和序列化输出，未做配准，TMOL 建模时补的氢也计入变化。同一原子名跨残基类型不保证化学等价。

## 测量与直接操作

- `POST /v1/geometry`、`Client.geometry(pdb, **query)` 和 MCP 的 measure_geometry 共用模型。measurements 最多 64 组，每组按顺序传 2、3、4 个原子标识，分别返回距离（Å）、夹角和有符号二面角（度）。center 可单独使用，半径默认 5 Å，按距离返回最近 40 个原子，可设 limit 至 200。按当前 PDB 坐标直接计算，未做周期成像。空链写作 `:1:CA`，插入码示例为 `B:13A:CB`。
- `openmm.edit` 先保留 keep_chains，按 remove_residues 删除独立组分，按 delete_water 去水，再执行 repair_missing_heavy。省略的步骤会跳过。相同链名下被 TER 分开的组分一起保留，例如 4HHB 的 A 链和血红素。跨选择的已知共价键会阻止提取或单独删除残基。PDBFixer 使用本地模板补缺失重原子，可能补末端 OXT。遇未知模板拒绝，不联网下载、不插入缺失残基。
- moves 按顺序执行，最多 64 条。除上述 torsion 还支持 `{"kind":"position","atom":"A:6:CA","xyz_angstrom":[25,39,14]}` 和 `{"kind":"translate","chain":"B","delta_angstrom":[1,2,3]}`。旋转设定绝对角度，在 OpenMM 键图切断中间键后，转动第四个原子所在的整个连通分量。环和交联造成的不可分割键会被拒绝。主链旋转可能移动很大一段结构。先检查断链、配体 CONECT 与键级，PDB 不能完整表达所有化学键。
- 纯坐标编辑保留原始记录，仅重写发生变化的 XYZ。拓扑编辑会通过 OpenMM 重写 PDB，标识、序号和实验注释可能变化。坐标编辑不会自动消除碰撞、保持手性或最小化能量。检查新几何后再决定放开哪些原子。

## TMOL 建模与评分

`tmol.edit` 的 replacements 要求原身份 expected 与输入相符，目标为标准氨基酸三字码。repack 指定只重排的残基，例如 `editor.apply("tmol.edit", repack=["A:5","A:6"])`。两者可组合。shell_angstrom 默认 0，最大 12，按编辑前建模后任一原子（含氢）到选区的最小距离扩展一次。二硫键位点从邻域排除，显式替换或单独重排这类位点会失败。packed_residues 是允许重排的集合。

原生 PackerTask 使用 Dunbrack、固定侧链和当前构象采样器。chi_iterations 默认 0，可选打包后局部侧链扭转优化。独立调用 `tmol.minimize` 时用 `space="chi"` 只开放所选残基的侧链扭转，自由度由 TMOL 的 MoveMap 定义。笛卡尔模式使用坐标掩码。固定以 TMOL 装配后的结构为准。对含金属、配体、非标准组分的输入，请先确定引擎和参数的适用性。

`tmol.score` 设置 gradients=true 产生 gradients.csv，给出 beta2016 对每个建模原子的三个坐标偏导，单位为评分单位/Å。它和 OpenMM 的负势能梯度具有不同的符号约定和单位。不可用两条不同序列的总分差推断 ΔΔG、活性或稳定性。

## OpenMM 的局部模型和偏置

`openmm.energy`、`openmm.minimize`、`openmm.md` 均支持以下参数。使用几何偏置会改变势能面。比较能量时务必采用同一偏置和建系条件。

```json
{
  "add_hydrogens": true,
  "protonation": {"A:68": "HIP"},
  "biases": [
    {"atoms": ["A:5:CA", "A:6:CA"], "target": 4.0, "k": 100},
    {"atoms": ["A:6:N", "A:6:CA", "A:6:CB"], "target": 113, "k": 100},
    {"atoms": ["A:6:N", "A:6:CA", "A:6:CB", "A:6:CG"], "target": 60, "k": 100}
  ],
  "anchors": [{"atom": "A:6:CG", "xyz_angstrom": [26,39,14], "k_kj_mol_nm2": 500}]
}
```

- protonation 仅随加氢使用，可显式指定 HID、HIE、HIP、ASH、ASP、GLH、GLU、LYN、LYS。检查完整结果中的 variants，结合实验条件复核。其余位点沿用 Modeller 的 pH 规则。
- 按原子数区分距离、角度和二面角。target 用 Å 或度，计算时换算为 nm 或弧度，二面角差取最短有符号角。能量为 kΔ²/2，k 用 kJ/mol/nm² 或 kJ/mol/rad²。anchors 为固定笛卡尔参考位置，和 ca_restraint 一样不允许用于 NPT。软约束允许偏离目标。
- initial_geometry 与 final_geometry 按 biases 顺序返回，显式水体系按最小镜像测量，MD 及其续算还写出 biases.csv。MD 起点在预最小化之前。续算继承父段偏置。anchors 不计入此几何表。
- 最小化的 movable_residues 将选区外的质量置零，去掉两端都固定的约束，跨边界约束会报错。加氢和溶剂化发生在固定之前，显式水也会被选区冻结。若环境要随动，应扩大选区或改用软约束。不要把受限最小化当作平衡采样。

## 复杂体系

`forcefield="amber14-all"` 或 `"amber19-all"` 选取 OpenMM 内置组合模板。1BNA 的双链 DNA 已用前者加氢并验证单点。4HHB 已验证保留血红素的拓扑提取，未给铁或血红素赋予力场。

对已参数化的非周期复合物，管理员审核整套系统的 Amber prmtop，按 SHA-256 小写十六进制命名为 `<digest>.prmtop` 存入 MOLBRIDGE_AMBER_DIR。客户端提供 `forcefield={"amber_sha256": digest}` 和严格匹配的完整 PDB。服务比较散列、原子顺序、元素、名称、残基划分和键集合。PDB 编号可与 Amber 内部序号不同，选择仍按 PDB 标识。必须包含全部氢和必要的 CONECT，不能再次加氢或溶剂化。可选 vacuum、obc2 或 gbn2，须另行确认拓扑参数和半径适用。服务器不从坐标猜测小分子电荷或键级。见[复合物复现](development.md)。

## 交互式软件

在安装了基础包的 PyMOL Python 环境里启动程序并继承客户端环境变量。在 PyMOL 中逐行执行命令。每个异步操作后调用 mb_poll，如仍在等待则稍后再次调用。

```text
run examples/pymol_editor.py
load tests/data/1UBQ.pdb, ubq
mb_start ubq
disable ubq
mb_turn A:6:N A:6:CA A:6:CB A:6:CG, 60
mb_poll
mb_undo
mb_redo
mb_replace A:6, LYS, SER, 3
mb_poll
mb_repack A:5 A:6 A:7
mb_poll
mb_minimize A:5 A:6 A:7
mb_poll
```

若手动拖动当前预览中的 OG，再执行 `mb_fit A:6:OG, A:5 A:6 A:7, 3000` 和 mb_poll。只把该原子的坐标作为软目标发送给远端，其余坐标取历史版本。后台线程处理网络，界面命令创建新对象并隐藏上个预览。源对象和历次对象均保留。

[Mol* 模块](../examples/molstar.mjs) 使用 HTTPS 同源代理 /molbridge/v1/。由代理鉴权、检查任务归属和防止跨站伪造请求。传入已初始化的 Mol* plugin 和编辑 task，使用 `const rev = await editStructure(task, {signal, onUpdate})`，接着 `await loadRevision(plugin, rev)`。下一次提交或 measureGeometry 可用 rev.reference。中止等待不会取消远程任务。适配器返回新增数据节点的 ref，宿主程序自行管理视图和旧节点。
