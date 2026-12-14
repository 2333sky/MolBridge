# 实验结构

数据来自 [RCSB PDB](https://www.rcsb.org/pages/policies) 的 PDB 归档（CC0）。请引用原始结构与论文。以下固定输入只保留蛋白 ATOM 行，去掉末尾空格，每行一个 LF。保留原始链、残基号、占有率、B 因子和坐标。未补原子、未做能量优化。去掉了晶胞、晶水、连接记录等，不能当作完整晶体模型。OpenMM 依据几何重建 1CRN 的二硫键，测试检查三个连接。

| 条目 | 内容 | SHA-256 |
|---|---|---|
| [1CRN](https://doi.org/10.2210/pdb1CRN/pdb) | Crambin，A 链 46 残基，327 个重原子 | 7cb9dca3f79ffd6260e3e2d3f6453bbc900942c92cbcd8919ff4440d1ffefbd2 |
| [1UBQ](https://doi.org/10.2210/pdb1UBQ/pdb) | Ubiquitin，A 链 76 残基，602 个重原子 | aaf67e19cd9e8e53fcca706431414fd87dd94cf1cca8d53de0755018c9406e55 |

在空目录复核，归档后续修订可能改变散列。

```bash
for id in 1CRN 1UBQ; do
    curl -fsSL "https://files.rcsb.org/download/$id.pdb" | grep '^ATOM' | sed 's/ *$//' > "$id.pdb"
    sha256sum "$id.pdb"
done
```
