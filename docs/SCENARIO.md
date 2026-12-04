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
| 26 | `register_part` | status |
| 27 | `register_part` | status |
| 28 | `register_part` | status |
| 29 | `add_supersession` | active |
| 30 | `add_supersession` | active |
| 31 | `record_fitment` | revision |
| 32 | `record_fitment` | revision |
| 33 | `record_fitment` | revision |
| 34 | `open_experiment` | pool_size, evidence_order, distance_order |
| 35 | `fetch_experiment_page` | page_index, has_more |
| 36 | `update_part_status` | status |
| 37 | `fetch_experiment_page` | page_index, has_more |
| 38 | `confirm_selection` | pair_index, side, scored |
| 39 | `update_part_status` | status |
| 40 | `fetch_experiment_page` | page_index, has_more |
| 41 | `update_part_status` | status |
| 42 | `experiment_results` | sides |

步骤 34–42 演示排名对比试验：两种排序共用同一次召回快照；ROLLER-F 停供使第二对只剩 distance 一侧，其确认先挂起；ROLLER-F 恢复供货后该对补齐，确认计入比分；ROLLER-D 之后停供不影响已记的确认。
