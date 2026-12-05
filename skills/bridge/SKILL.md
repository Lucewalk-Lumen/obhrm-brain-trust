---
name: obhrm-bridge
version: 2.0.0
author: Xing Bu
description: 组织行为学学习伙伴（obhrm-brain-trust）— 概念桥接层（教材 + 量表双库联动中枢）。以「中英双语概念词表」把教材章节与 633 个量表按概念串联；输入任意组织行为学概念（如「情感」「领导力」），返回该概念的教材锚点与对应量表 ID 及其来源状态，只做条目定位，不给出量表选型或分析路径建议。
description_zh: 组织行为学学习伙伴的教材 + 量表双库联动检索中枢。输入任一组织行为学概念，返回教材锚点与对应量表 ID 及来源状态，不替用户选型或设计研究。
description_en: The textbook-and-scale lookup hub of obhrm-brain-trust. Given any organizational-behavior concept, it returns the textbook anchor and matching scale IDs with source status; it does not select measures or recommend an analysis path.
---

> 本文档以 `skill:<技能名>` 形式引用兄弟技能；脚本路径均为该技能内部的相对路径。

> **使用域（边界铁律）**：本技能在本包中由**主理人独占调用**于 Phase 0 路由，只取「教材锚点 + 量表 ID」。教材主讲成员只消费本技能内的教材资产文件（ch01.md…ch12.md、概念索引、章节索引），不调用检索脚本；量表认知成员凭主理人下发的 scale_id 用 `scale-library` 检索，不调用本技能。

# 概念桥接层（obhrm-bridge）— 教材 + 量表双库联动中枢

> 本 skill 是教材与量表联动的**调度中枢**。教材与量表各自独立编制，本层以概念为枢纽把二者串成可联动的知识网：**谈任何一个组织行为学概念，都能同时给出"教材怎么讲 / 这个构念怎么测"两重视角。**

---

## 一、为什么需要桥接层

教材与量表两路知识**各自独立编制**，构念标识体系并不统一——教材按章·节组织，量表侧形如 `emotional_exhaustion_scale`，两者无法按标识直接互相关联。

因此本 skill 以**中英双语概念词表**作中介：用户输入一个概念词，先由词表映射到教材章节与量表库中的真实节点，再返回教材锚点与量表 ID——这正是本 skill 的存在理由。

## 二、资产规模与结构

- **概念数**：109；其中 98 个锚定数字教材版（12 章 31 节）章节，11 个教材未覆盖概念 chapter 置空
- **目录**：
  - `knowledge/_bridge.json` — 桥接索引（概念词表唯一来源）：概念（中英双语关键词）→ 教材章节 / 量表，检索脚本读取此文件
  - `scripts/query_concept.py` — 统一检索入口
- **检索入口**：`scripts/query_concept.py`（纯标准库，零第三方依赖）

```bash
python3 scripts/query_concept.py "情感"                  # L1 概念桥接（推荐入口）
python3 scripts/query_concept.py "情感" --full           # 展开：量表维度与条目原文
python3 scripts/query_concept.py "S015"                  # L2 量表 ID 透传
python3 scripts/query_concept.py "领导力" --limit 5
python3 scripts/query_concept.py "正念"                  # L3 未收录 → 全库回退检索
python3 scripts/query_concept.py "情感" --json           # 输出 JSON（供程序消费）
```

## 三、三级检索策略

| 级别 | 触发条件 | 行为 |
|------|----------|------|
| **L1 概念桥接** | 输入命中概念词表 | 返回「教材章节 + 对应量表 ID」双库联动结果（首选路径） |
| **L2 ID 透传** | 输入 `S001` / `ch06` 等 ID | 直接定位量表条目或教材章节，`--full` 读全文 |
| **L3 全库回退** | 概念词表未收录 | 在量表库做关键词检索，如实标注为回退结果 |

## 四、匹配规则

> 检索按下列规则匹配；库内命名与题目口径可能不一致的，以检索输出为准。

- **中文**：关键词子串匹配 `name_zh` / `variable_zh`
- **英文**：关键词子串匹配 `name_en` / `variable_en` / `construct_id`（**不做词首边界限定**；下划线视为普通字符，不与空格等价）
  - `affect` 命中 `affective`、`affect-based`，**同样会命中 `disaffect`**——若需精确区分，请用更完整的关键词（如 `disaffect`）或直接用 `construct_id`
  - `self determination`（空格）与 `self_determination`（下划线）**不等价**，须按实际写法输入
- **量表库补充字段**：`query_scales.py` 的检索字段为 `scale_id / construct_id / variable_en / variable_zh / title`；桥接层 L3 全库回退采用**同一字段集**（含 `title`），两处口径一致

## 五、与双库的协同关系

```
                    ┌──────────────────────────┐
   用户概念词 ──────▶│  obhrm-bridge（本 skill） │
   （如「情感」）     │   概念词表 → 双库映射     │
                    └────────────┬─────────────┘
                 ┌───────────────┴──────────────┐
                 ▼                              ▼
          教材（本 skill 内）              scale-library
   skills/bridge/references/textbook/        （633 量表）
            ch01.md…ch12.md                 S015 情感承诺
     ch06 压力与工作压力                    S109 情绪耗竭
     【教材,第6章·2节】
```

- **`skill:scale-library`** — 桥接层给出 scale_id 后，用 `query_scales.py <id> --full` 读维度与条目
- **教材 `skills/bridge/references/textbook/ch01.md` … `ch12.md`** — 桥接层给出章节锚点后，读原文核对节号，标注【出处：教材,第X章·Y节】

## 六、注意事项

- **词表为准**：概念词表以 `_bridge.json` 为唯一来源——该文件承载概念词表（中英双语关键词）及其到教材与量表的映射，检索脚本读取此文件。
- **不臆造 ID**：所有桥接出的 `Sxxx` 均取自量表库真实节点；教材章节取自 ch01.md … ch12.md。
- **未命中如实报告**：库内无匹配时明确说明"无匹配条目"，**禁止**凭记忆补写量表条目或文献出处。
- **教材锚点须核对**：桥接层给出章级锚点（`ch06`）；节号（X.Y）须读取 `skills/bridge/references/textbook/chNN.md` 原文「### X.Y 节标题」确认后标注【出处：教材,第X章·Y节】，不得以关键词代替、不编造更细小节号。
