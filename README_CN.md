# 匿名投稿代码库

当前处于双盲评审期的匿名投稿配套代码与诊断实验脚本。审稿人通过论文 PDF 中的 URL 访问本仓库。

所有可识别信息已清除。完整说明请参见 [README.md](./README.md)（英文版）。

## 目录速览

| 路径 | 说明 |
|------|------|
| `backend/src/` | 后端源码（FastAPI + 抽取与聚合管线） |
| `backend/scripts/` | 评测与基线脚本 |
| `backend/tests/` | 自动化测试 |
| `backend/data/hierarchy_validation/` | 五部古典小说 errata gold JSON（4,941 节点） |
| `paper/diagnostics/` | 论文核心诊断实验脚本与冻结汇总输出（Tables 2–4 及验证脚本） |
| `paper/data/frozen_extractions.db` | 冻结的章节级抽取快照（SQLite） |
| `paper/latex/` | 当前匿名稿件 LaTeX 源码与参考文献 |
| `frontend/src/` | 前端（React + TypeScript） |
| `LICENSE` | AGPL v3 |

## 复现核心诊断实验

```bash
# 指标盲区（99.25% 下界）与无环/根节点机制验证
python3 paper/diagnostics/verify_parent_metric_blindness.py ./backend
python3 paper/diagnostics/verify_w4_counterexamples.py .

# 受控求解器替换实验（Table 2）与语义父节点重分配诊断（Tables 3–4）
ARV2_BACKEND=$PWD/backend python3 paper/diagnostics/e1_solver_swap.py
python3 paper/diagnostics/e1_summary.py
ARV2_BACKEND=$PWD/backend python3 paper/diagnostics/a1_reassignment.py
```

冻结的实验汇总输出见 `paper/diagnostics/outputs/e1-frozen-0802/SUMMARY.md` 与 `paper/diagnostics/outputs/a1-frozen-0802/A1-SUMMARY.md`。
