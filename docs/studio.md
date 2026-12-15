# MolBridge Studio

## 原生 Mol* 工作台

在 `/studio/` 使用 Open Files 或拖入 PDB、CIF、mmCIF 文本。右侧 Structure Tools 底部的 TMOL Modeling 面板列出可用结构，输入 Core 令牌后即可提交。浏览结构无需连接 Core。原生下载功能会访问选定的外部数据源。

- 全局任务包括 Score、Relax、Minimize 和 Repack。全局 Repack 保持序列，排除二硫键位点。
- 在三维视口右键短按单个标准残基，或在面板中用键盘选择残基。点击扇区设置参数，只有 Run 提交任务。Esc、点击外部或移动相机关闭罗盘。局部 Score 仍计算全局总分，小体系还会报告目标与其余残基的相互作用。
- 邻域预览只按输入坐标估算。以结果中的实际重排名单为准。评分是 beta2016 加权分数，不能当作自由能。作业成功仅表示执行完成。
- Score 保留当前结构。编辑产物通过 SHA-256 和身份核对后切换，可以 Undo、Redo 或从旧版本继续编辑。版本列表只存在于当前页面。逐残基分解限 1024 个残基，蓝色为负值，红色为正值，零值为中性色。可选择自动或固定对称范围，超出范围时按端点色显示。
- 仅支持完整单模型非对称单元。请先处理替代构象、非标准组分及模糊编号。上游无法保留标识时作业失败。BCIF、组装体和多模型文件可在 Mol* 中查看。

### Core 格式约定

`POST /v1/inspect` 和单结构 TMOL 任务沿用 `pdb` 字段保存文本或产物引用，用 `format` 指明 `pdb`（默认）或 `cif`。例如 `{"operation":"tmol.score","format":"cif","pdb":{"job_id":"<id>","artifact":"final.cif"}}`。PDB 任务可传 `output_format: "cif"`。Studio 默认请求 CIF。原始文本保存在 `original.pdb` 或 `original.cif`，CIF 输出附带 `mapping.json`。计算结果不保留全部实验元数据。全局重排使用 `tmol.edit` 和 `repack_all: true`，不能同时指定局部选区或邻域。

输入上限为 10,000 个原子，ASCII PDB 1,000,000 字节，ASCII mmCIF 5 MiB。默认 HTTP 请求上限仍为 2,000,000 字节。较大文件可设置 `MOLBRIDGE_REQUEST_BYTES=6291456` 并同步调整反向代理，注意 JSON 转义占用的空间。

Python SDK 可通过 `Editor(client, text, format="cif")` 开始编辑，或从 PDB 输入调用 `editor.apply("tmol.edit", repack_all=True, output_format="cif")`。评分保留编辑指针，Undo 和 Redo 会还原相应的输入格式。

在隔离的 CPU 服务中设置 `MOLBRIDGE_URL` 和 `MOLBRIDGE_TOKEN`，从 studio 目录运行 `node tests/native.mjs` 检查真实浏览器交互。旧版界面保留在 `/studio/?legacy`，下文的旧版操作和截图仅适用于该入口。

## 从源码启动

在 Linux x86-64 仓库根目录使用 Python 3.12、uv、Node 24、npm。前端也可以在其他机器构建后只把 `studio/dist` 同步到计算服务器。

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install --torch-backend cpu -c constraints-cpu.txt '.[server,openmm,tmol,mcp]'
npm --prefix studio ci
npm --prefix studio run build
umask 077
export MOLBRIDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export MOLBRIDGE_STUDIO_DIR="$PWD/studio/dist"
export OPENMM_CPU_THREADS=2 OMP_NUM_THREADS=2
export MOLBRIDGE_MCP=1
molbridge
```

打开 <http://127.0.0.1:8787/studio/>。首次使用可在启动服务前用 `printf '%s\n' "$MOLBRIDGE_TOKEN"` 在私有终端查看令牌。点击「连接 Core」输入原值，无需 Bearer 前缀。令牌只在当前页面内存中保存。未连接时也能查看和测量。要复用既有部署，保留原有令牌、数据库路径和设备设置，只增加静态目录配置，重启服务即可。不要对同一个数据库启动多个进程。

不设置 `MOLBRIDGE_STUDIO_DIR` 时 Core 按原方式独立运行。目录必须只包含可公开读取的构建文件，切勿指向仓库、数据卷或上级目录。前端开发可让 Core 监听 8787，另开终端运行 `npm --prefix studio run dev`，访问 Vite 输出的地址加 `/studio/`。开发服务器代理同源的 /v1 与 /health，仅供本机开发。

## 私有服务器部署

少数用户可通过 SSH 转发，客户端执行 `ssh -N -L 8787:127.0.0.1:8787 user@server`，浏览器仍访问本机地址。内网多人使用时，在受控子网通过 HTTPS 反代整个站点，保留路径和 Authorization。使用受信证书。Web Crypto 校验需要 HTTPS 或 localhost。以下是 Caddy 配置片段。

```caddy
molbridge.lab.example {
    encode zstd gzip
    header X-Content-Type-Options nosniff
    header Referrer-Policy no-referrer
    header X-Frame-Options DENY
    reverse_proxy 127.0.0.1:8787
}
```

- 不要将令牌编入前端、URL 或日志。共享令牌允许访问同一队列中的其他任务，限互信小组。不同安全域应分别部署。只给受信任客户端开放入口。
- 生产环境从密钥管理系统提供固定令牌，保护 SQLite 与产物目录，设置超时、容量和保留期。默认保留 86400 秒。任务引用过期后可导出当前 PDB 再导入，建立新历史。
- /health 只检查调度器。连接后 /v1/capabilities 返回可用操作。请结合 [部署指南](deploy.md) 和 [API](api.md) 验证设备、资源限制、备份和 MCP Host 白名单。反向代理对请求体的限制应允许 Core 的 2 MB 上限。
- 也可以独立托管 dist 到同一域名的 /studio/ 目录，并只将 /health 和 /v1/* 转给 Core。使用 /mcp 时另行转发该路径。不需要给 Core 开放跨域访问。

### 容器方式

使用 Docker BuildKit、Compose v2，在仓库根目录安全设置 `MOLBRIDGE_TOKEN` 后执行。预留充足空间用于 PyTorch、原生引擎与镜像构建缓存，优先使用 overlay 文件系统。VFS 会逐层复制依赖。

```bash
docker compose -f compose.yaml -f compose.studio.yaml config -q
docker compose -f compose.yaml -f compose.studio.yaml up --build -d --wait
curl -fsS http://127.0.0.1:8787/health
curl -fsS http://127.0.0.1:8787/studio/ | grep 'MolBridge Studio'
```

覆盖文件只选择 studio 构建目标，复用原有数据卷、端口和 CPU 配置。单独使用 compose.yaml 保持无界面服务。生产升级前停写并备份数据卷，使用相同的两个 `-f` 参数执行 `down` 可停止服务并保留卷。只需静态站点时可用 `docker build --target studio-static --output type=local,dest=studio/dist .`，再配合独立的 Core。

## 旧版工作台的第一次编辑

1. 默认载入仓库的 1UBQ，或拖放本地 PDB。点选丝带或序列上的残基，Shift 或「+」追加与移除，点链标识选择整链。邻域模式先设半径，再点击中心，包含当前坐标中任一原子进入球体的整残基。丝带的拾取位置来自代表原子，精确选点请用球棍视图。
2. 在「建模」查看选区和参数。Mutate 将所选位点替换为相同目标，最多 32 个。Repack 保留身份。重排半径按 TMOL 建模后的任一原子扩展，包含氢，与前端选区的坐标可能不同。检查结果中的允许重排集合。
3. Minimize 默认只放开所选残基，可切换全结构或 TMOL 侧链 χ 空间。Relax 始终是全局 FastRelax。Score 计算全结构和分项，至多 1024 残基时生成残基表和前 50 个残基对。选区及补集均非空且交叉对数不超过 8192 时额外计算组间评分。
4. 原子模式按点击顺序累加，2、3、4 点分别给出距离、夹角、有符号二面角。OpenMM Torsion 以四个成键原子指定绝对角度，可能转动整个连通分量。Prepare 可以去水和修复缺失重原子，Energy 和 Minimize 使用 ff14SB，可设置补氢、pH 与溶剂。重点检查可移动原子残余力，原生优化器退出并不保证这组原子达到指定容差。
5. 「分析」中点击原子接触或残基对可回选，展开任务查看参数并下载表格。接触取整残基选区到各外部残基的最小重原子距离，包含共价键，阈值 4.5 Å。比较时两步可能由不同原子对给出最小值。距离不能独立证明氢键。所有几何量均在当前 PDB 坐标中计算，不做周期成像。
6. 坐标任务成功且 SHA-256 校验通过后切换版本，自动叠合上一步。也可从历史或本地 PDB 指定参考。粉色参考只用于显示，按链、编号及插入码相同的标准氨基酸 Cα 刚体拟合，至少需要 3 点。用户应确认两边编号确实对应且点集非共线。几何与接触数字仍以相邻版本为准。相同原子名跨突变不一定化学等价。
7. Score 和 Energy 记录分析结果，保留输入坐标和父引用，避免补氢等建模步骤改变后续输入。失败或取消不推进指针。撤销后执行新任务会截断重做栈。刷新或打开其他结构会清空会话，请及时导出 PDB 和结果文件。

目前采用 Core 的单模型 ASCII PDB 契约，最多 1 MB、10000 个原子，排除 MODEL 记录、歧义编号及未处理的 altLoc。以 [示例来源](../tests/data/README.md) 为准，示例只含 ATOM 行。任意配体、金属位点、共价修饰、缺失片段和质子化状态需要独立审查。平台不会自动为任意化学组分赋参。避免将不同引擎或不同序列的分数直接解释为自由能、稳定性或活性变化。

## 旧版工作台的实现与调研

| 资料 | 对 Studio 的具体影响 |
| --- | --- |
| [Mol* PluginContext](https://molstar.org/docs/v5/plugin/instance/) 与 [Selections](https://molstar.org/docs/v5/plugin/selections/) | 直接挂载原生 WebGL，上层只实现工作台控件。拾取事件转为作者原子标识，用 Query、Loci 和 Bundle 映射回视图，避免依赖重排后的数组下标。复用原生测量和相机管理器。 |
| [Mol* Superposition](https://molstar.org/docs/v5/plugin/superposition/) 与 [Interactions](https://molstar.org/docs/v5/extensions/interactions/) | 用 MinimizeRmsd 和原生变换仅移动参考。对连续版本使用已知的对应关系。扩展支持多选区相互作用，但此处将几何接触和引擎评分单独报告，避免混用分类。 |
| [PyMOL Mutagenesis](https://pymolwiki.org/index.php/Mutagenesis) | 沿用点选、预览身份、明确执行的次序。由 Core 负责采样，未实现逐 rotamer 浏览。 |
| [ChimeraX Selection](https://www.cgl.ucsf.edu/chimerax/docs/user/selection.html) | 一致的替换、追加和反选规则，视图与序列联动，当前选区决定局部任务范围。 |
| [ISOLDE 论文](https://doi.org/10.1107/S2059798318002425) | 借鉴局部几何反馈和检查点回退。这里是异步离散任务，未实现实时受力拖拽或电子密度拟合。 |
| [Rosetta TaskOperations](https://docs.rosettacommons.org/docs/latest/scripting_documentation/RosettaScripts/TaskOperations/TaskOperations-RosettaScripts) 与 [FastRelax](https://docs.rosettacommons.org/docs/latest/scripting_documentation/RosettaScripts/Movers/movers_pages/FastRelaxMover) | 区分身份替换、允许重排区域、最小化自由度和全局松弛。数值来自 TMOL 自身，未假设与其他实现数值相同。 |

`studio/src/scene.ts` 封装 Mol*，`model.ts` 管理标识、几何和拟合，`core.ts` 管理传输及完整性，`protocols.ts` 负责参数映射，`Editor.tsx` 与 `Analysis.tsx` 提供操作与结果面板。扩展计算引擎时在 Core 增加校验模型、引擎适配器及能力注册，再补充前端操作映射、参数界面和结果单位。任务状态和产物契约保持共用。独立 REST、Python、MCP 与 PyMOL 入口保持可用。

## 验证和复现

在一次性数据库上运行前述服务。第二个终端设置相同的 MOLBRIDGE_TOKEN。实时测试会创建真实任务，需安装 Chromium 并支持 WebGL。

```bash
source .venv/bin/activate
OPENMM_CPU_THREADS=2 OMP_NUM_THREADS=2 pytest -q
npm --prefix studio test
npm --prefix studio run build
MOLBRIDGE_URL=http://127.0.0.1:8787 CHROMIUM=/usr/bin/chromium npm --prefix studio run test:live
```

一次 Linux CPU 验证使用 1UBQ、TMOL 1.1.0、OpenMM 8.6.1 和种子 42。浏览器点选画布后用序列定位 A:6，执行突变、撤销重做、连续编辑及导出。下表为一次实测，不作为跨平台精确断言。

| 任务 | 初始 | 最终 | 条件 |
| --- | ---: | ---: | --- |
| Mutate | 194.819 | 145.245 | LYS 6 → SER，重排 4 Å，χ 优化 8 步 |
| Repack | 145.253 | 144.435 | 同一位点和半径 |
| TMOL Minimize | 144.468 | 143.172 | A:6 笛卡尔，最多 50 步 |
| Score | — | 143.174 | A:6 与其余 75 个残基交叉评分 −7.602 |
| Relax | 143.174 | −252.107 | 全局 1 轮，每阶段最多 30 步 |
| OpenMM Minimize | −11743.969 | −11747.126 | kJ/mol，A:6，GBn2，pH 7，最多 50 步 |

前五行均为 beta2016 评分单位。重新读入 PDB 的坐标精度和建模步骤可能造成相邻任务分数差。末行的 11 个可移动粒子残余力 RMS 分量约 53.99 kJ/mol/nm，超过设置的 10，不能宣称局部收敛。进一步收紧原生容差至 0.5 并把迭代上限增至 250 的独立复核得到约 1.75，仍高于更严格的目标。表中没有 GPU、远程 TLS、多人并发或实验预测准确性结论。
