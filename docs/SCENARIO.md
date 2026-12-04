# 办公打印机备件型号操作演示

在新数据库中运行 `python3 -m service --db state/demo.sqlite3 demo`。输出包含逐步的动作名和结构化结果。下表按顺序列出动作与每步预期响应。

| 步骤 | 动作 | 预期响应字段 |
| --- | --- | --- |
| 1 | `register_printer` | model_code |
| 2 | `register_printer` | model_code |
| 3 | `resolve_printer` | matched_alias |
| 4 | `register_part` | status |
| 5 | `register_part` | status |
| 6 | `register_part` | status |
| 7 | `register_part` | region |
| 8 | `add_supersession` | active |
| 9 | `add_supersession` | active |
| 10 | `supersession_paths` | path_count |
| 11 | `recall_parts` | candidate_count |
| 12 | `record_fitment` | revision |
| 13 | `record_fitment` | revision, maximum_generation |
| 14 | `record_fitment` | revision |
| 15 | `recall_parts` | candidate_codes, counts |
| 16 | `inspect_exclusions` | excluded_codes, reason_counts |
| 17 | `explain_fitment` | decision, confidence |
| 18 | `compare_printers` | compatible_models |
| 19 | `record_fitment` | revision |
| 20 | `fitment_history` | next_after_revision |
| 21 | `recall_parts` | candidate_codes |
| 22 | `update_supersession` | route_revision, active |
| 23 | `recall_parts` | candidate_count |
| 24 | `recall_parts` | candidate_codes |
| 25 | `affected_printers` | covered_models |
