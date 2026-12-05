---
name: scale-library
version: 2.0.0
author: Xing Bu
description: 组织行为学学习伙伴（obhrm-brain-trust）— 量表条目知识库。633 个组织行为/人力资源管理量表（中英变量名 + 构念 + 维度 + 条目 + 计分方式 + 取用文献，条目带 verified/draft 生命周期），支持按 construct_id / 关键词 / scale_id 精确检索，只呈现库内条目、原文与来源状态，不提供问卷设计、变量操作化或量表选型建议。面向本科生、研究生与学者，检索到的内容完整呈现。
description_zh: 组织行为学学习伙伴的量表条目知识库。633 个组织行为与人力资源管理量表，含维度、条目、计分方式与出处，只做条目查阅与来源状态标注。
description_en: The scale-entry library of obhrm-brain-trust. 633 organizational-behavior and HRM scale entries with dimensions, items, scoring rules and sources, for entry lookup and source-status display only.
---

# 量表知识库（scale-library）

> 本 skill 是 组织行为学学习伙伴（obhrm-brain-trust）的**量表条目资产**：633 个量表条目，其中 587 条 `verified`、46 条 `draft`。每条含 `variable_en/variable_zh`（中英变量名）、`construct_id`（构念归一化标识）、`dimensions`（维度+题数+计分）、`items`（完整条目文本）、`reference_used`（**条目文本的取用文献**，即本库从哪篇文献录入，**不是量表的原始出处**）。`draft` 表示核验未完成或存在未解决差异，输出须显著标记「来源未确证」，严禁编造。本 skill 只返回库内条目与状态，不替用户选择量表或设计问卷。

---

## 一、资产规模与结构

- **量表数**：633（当前 587 条 `verified`、46 条 `draft`；检索脚本每次输出均现算并附带覆盖率）
- **目录**：`knowledge/scales/entities.json`（633 条合并存储，按 `scale_id` 为键的单一文件）+ `knowledge/_scale_index.json`（索引：`nodes` 含 scale_id/construct_id/variable_en/variable_zh/n_dims/n_items/reference_used/status/note）
- **存储口径**：合并存储 `entities.json` 是量表条目的**唯一来源**；检索脚本与 agent 均自合并存储按 `scale_id` 取正文。
- **检索入口**：`scripts/query_scales.py`（纯标准库，零第三方依赖）

```bash
python3 scripts/query_scales.py "trust"              # 关键词(中/英/构念)检索
python3 scripts/query_scales.py "S001" --full        # scale_id 精确 + 完整条目(含 items)
python3 scripts/query_scales.py "self determination" # 英文构念词
python3 scripts/query_scales.py "S001" --json        # 输出原始 JSON
```

> **查询铁律**：633 条量表正文不可一次载入上下文。任何"找量表/查量表条目"需求**必须先经 `query_scales.py` 检索索引**，按返回的 `scale_id` 再按需从合并存储取该条正文。禁止凭记忆编造量表名/条目/计分方式。

## 二、单条量表记录结构

| 字段 | 含义 |
|------|------|
| `construct_id` | 构念归一化 slug（量表侧带 `_scale` / `_questionnaire` 后缀） |
| `dimensions` | 维度列表，每项含 `name_zh/name_en/item_count/item_range/scoring` |
| `items` | 条目列表，每项含 `no/text/dimension/reverse` |
| `reference_used` | **条目文本的取用文献**（作者, 年, 期刊，本库录入所据），**不是量表的原始文献出处**；`background` 是可能来自二次整理页的背景简介，不是原始论文引文。**正式引用须核对原始文献，不得以这两个字段代替** |
| `status` | 条目生命周期状态：`verified`（已有当前版本原文及题项、维度、计分等核验记录）/ `draft`（核验未完成或存在未解决差异，输出须显著标记「来源未确证」）/ `deprecated`（保留但不再推荐）。状态不证明第三方再分发许可 |

## 三、跨域联动

- **条目查阅 → 本库**：需要查看已有量表的维度、题项、计分与出处时，先 `query_scales.py` 定位条目，再按需读取完整正文；不替用户设计问卷、选择量表或操作化变量。
- **计分原文 → 本库**：转写库内计分与反向题标记；`draft` 条目须回原文核对，不把 `reverse=false` 当成无需反向计分。
- **取用文献 → 本库**：涉及构念测量时，引用本库对应条目的取用文献，并提示正式引用须核对原始文献。
- **跨库桥接**：经 `skill:obhrm-bridge` 的概念词表串联「教材↔量表」；某构念有哪些库内量表条目，统一经 `query_concept.py` 查询。只返回条目，不给出选型或分析建议。

## 四、注意事项

- **`reference_used` 是取用来源，不是原始文献出处**：它记录条目文本的载体及关联文献；`background` 是背景简介，可能来自二次整理页，二者均不等于原始论文。**正式引用前须核对原始文献，不得以这两个字段替代。**
- 来源信息须原样保留（四铁律·不编引用）；关联文献的归属、版本、题项和计分须分别核验。
- **计分方式缺失时显式标注，不臆造**：部分量表的各维度 `scoring` 在原始资料中即缺失，索引中以 `has_scoring: false` 标记，检索输出会显式标注「计分方式:（原文未覆盖）…使用前须回原始文献核对」。**不得据量表惯例推测或补写计分规则**——同名量表未必同源，计分方式也不可直接套用其他条目。
- **反向计分须按证据解释**：除明确标记者外，`reverse=false` 仅表示整理页未载明反向计分，不表示原始论文已确认无需反向计分。`draft` 条目的计分状态不得被表述为已确证。
- 量表条目受原量表版权约束，仅供学术研究引用与条目查阅，商用再分发须获原作者授权。
