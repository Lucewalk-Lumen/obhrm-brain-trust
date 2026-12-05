#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
组织行为学学习伙伴 · 概念桥接检索（教材 + 量表两库，纯标准库零依赖）

三级检索策略:
  L1 概念桥接  —— 命中 _bridge.json 概念词表，一次返回「教材章节 + 量表」结果
  L2 ID 透传   —— 输入 S001 / ch06，直接定位单条记录
  L3 量表回退  —— 未收录概念，在量表库做关键词检索

用法:
  python3 query_concept.py "情感"                 # L1 概念桥接（推荐入口）
  python3 query_concept.py "情感" --full          # 展开量表维度与条目
  python3 query_concept.py "S015"                 # L2 量表 ID 透传
  python3 query_concept.py "ch06"                 # L2 教材章节直达
  python3 query_concept.py "领导力" --limit 5
  python3 query_concept.py "情感" --json          # 输出原始 JSON（供程序消费）
  python3 query_concept.py "情感" --root <包根>   # 显式指定根目录（等价环境变量 OBHRM_ROOT）

安全边界:
  - 数据文件派生的相对路径一律做包含性校验，禁止越界读取
  - 规模自证：概念词表 / 教材章数 / 量表索引三口径必须对账，否则停止输出结论
  - 未命中如实报告；存储故障与「库内无此条目」严格区分
  - 一切截断显式告知总数与展示数，不静默
"""
import argparse
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
KNOW = os.path.join(SKILL, "knowledge")
BRIDGE = os.path.join(KNOW, "_bridge.json")

# ---------------------------------------------------------------- 路径解析
_LIB_MARK = os.path.join("scale", "knowledge", "_scale_index.json")
_REF_MARK = os.path.join("references", "textbook")
_LEVELS = 6


def _find_up(start, rel_marker, levels=_LEVELS):
    """从 start 起逐级向父目录查找「含 rel_marker 的目录」，命中返回绝对路径。"""
    cur = os.path.abspath(start)
    for _ in range(levels + 1):
        if os.path.exists(os.path.join(cur, rel_marker)):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _under(path, root):
    """path 是否位于 root 之下（含自身）。"""
    if not path or not root:
        return False
    p, r = os.path.abspath(path), os.path.abspath(root)
    return p == r or p.startswith(r + os.sep)


def _safe_join(root, rel, suffix=""):
    """把数据文件派生的相对路径拼到 root 下并做包含性校验。

    索引与桥接词表属包内数据，但用户可自行编辑，其中的值不可信：
    os.path.join 允许 ../../../ 逃出包根，导致任意文件读取。
    越界时返回 ""，调用方按「文件缺失」处理，既不崩溃也不静默通过。
    """
    if not root or not rel:
        return ""
    fp = os.path.join(root, rel + suffix)
    return fp if _under(fp, root) else ""


# 模块级兼容别名：由 _bootstrap() 惰性赋值，避免 import 期就 sys.exit。
LIB_ROOT = REF_ROOT = ROOT = BASE = None
S_DIR = S_IDX = S_STORE = TEXTBOOK = None


def _resolve_roots(root=None):
    """解析并返回 (ROOT, LIB_ROOT, REF_ROOT)。量表库根缺失为致命；教材缺失仅降级。"""
    if root:
        root = os.path.abspath(root)
        skills_dir = os.path.join(root, "skills")
        lib_root = skills_dir if os.path.isdir(skills_dir) else root
        ref_root = _find_up(root, _REF_MARK, _LEVELS)
        if ref_root is not None and not _under(ref_root, root):
            ref_root = None
        if ref_root is None:
            for cand in (os.path.join(root, "references", "textbook"),
                         os.path.join(root, "skills", "bridge", "references", "textbook")):
                if os.path.isdir(cand):
                    ref_root = os.path.dirname(os.path.dirname(cand))
                    break
        return root, lib_root, ref_root
    lib_root = _find_up(SKILL, _LIB_MARK, _LEVELS)
    ref_root = _find_up(HERE, _REF_MARK, _LEVELS)
    if lib_root is not None and os.path.basename(lib_root) == "skills":
        out_root = os.path.dirname(lib_root)
    elif lib_root is not None:
        out_root = lib_root
    else:
        out_root = ref_root or HERE
    return out_root, lib_root, ref_root


def _bootstrap(root=None):
    global LIB_ROOT, REF_ROOT, ROOT, BASE, S_DIR, S_IDX, S_STORE, TEXTBOOK
    out_root, lib_root, ref_root = _resolve_roots(root)
    if lib_root is not None and not os.path.exists(os.path.join(lib_root, _LIB_MARK)):
        lib_root = None
    ROOT, BASE = out_root, out_root
    LIB_ROOT, REF_ROOT = lib_root, ref_root
    if lib_root is not None:
        S_DIR = os.path.join(lib_root, "scale/knowledge/scales")
        S_IDX = os.path.join(lib_root, "scale/knowledge/_scale_index.json")
        S_STORE = os.path.join(S_DIR, "entities.json")
    if ref_root is not None:
        TEXTBOOK = os.path.join(ref_root, "references", "textbook")
    if lib_root is None:
        return ("[错误] 无法定位量表知识库（scale）。\n"
                f"  搜索起点: 本技能目录（向上 {_LEVELS} 级）\n"
                "  请用 --root <包根> 或环境变量 OBHRM_ROOT 显式指定。")
    return None


# ---------------------------------------------------------------- 基础工具
RE_SCALE_ID = re.compile(r"^[sS]\d+$")
RE_CHAPTER_ID = re.compile(r"^ch\d{2}$", re.I)


def load_json(p, fatal=True):
    """加载 JSON。顶层索引损坏即退出；记录级损坏返回 None 由调用方降级。"""
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        print(f"[错误] JSON 解析失败: {os.path.basename(p)}", file=sys.stderr)
    except UnicodeDecodeError:
        print(f"[错误] 文件非 UTF-8 编码: {os.path.basename(p)}", file=sys.stderr)
    except OSError as e:
        print(f"[错误] 文件不可读: {os.path.basename(p)} ({type(e).__name__})", file=sys.stderr)
    if fatal:
        sys.exit(1)
    return None


def norm(s):
    """NFKC 归一：全角 Ｓ００１ 与半角等价；ASCII 输入不变。"""
    return unicodedata.normalize("NFKC", s or "").lower().strip()


_STORE_CACHE = {}


def _load_store(path):
    """载入合并存储；不存在/损坏返回 None。降级须显式告警，不吞掉故障。"""
    if path in _STORE_CACHE:
        return _STORE_CACHE[path]
    store = None
    if os.path.isfile(path):
        store = load_json(path, fatal=False)
    if store is None:
        print(f"[错误] 合并存储不可用（{os.path.basename(path)}），"
              f"相关条目的正文字段不可用；本结果仅为索引摘要", file=sys.stderr)
    _STORE_CACHE[path] = store
    return store


def _store_lookup(store_path, rec_id, warn=True):
    """按 id 从合并存储取记录；找不到返回 None。"""
    if not store_path or not rec_id:
        return None
    store = _load_store(store_path)
    if not isinstance(store, dict):
        return None
    rec = store.get(rec_id)
    if rec is None and str(rec_id).isdigit():
        rec = store.get(int(rec_id))
    if rec is None and warn:
        print(f"[错误] 合并存储中缺少条目 {rec_id}，该条正文字段不可用", file=sys.stderr)
    return rec


_IDX_CACHE = {}


def load_index(key, path):
    if key not in _IDX_CACHE:
        _IDX_CACHE[key] = load_json(path)["nodes"]
    return _IDX_CACHE[key]


def _rel(path):
    if path is None:
        return ""
    return os.path.relpath(path, BASE).replace(os.sep, "/")


def lib_path(*parts):
    return _rel(os.path.join(LIB_ROOT, *parts))


def ref_path(*parts):
    if REF_ROOT is None:
        return "（教材目录未定位）"
    return _rel(os.path.join(REF_ROOT, *parts))


PATH_HINT = "下列相对路径以包根目录为起点"
REF_MISSING_HINT = "教材锚点: 教材目录未随包分发，教材锚点不可用（量表检索不受影响）"

CONCEPT_CAP = 3
TRUNC_HINT = ("[截断] 概念词表命中 {total} 个概念，此处按上下文预算仅展示前 {shown} 个"
              "（--json 的 total_matched/shown 字段同样给出计数）。"
              "如需定位其余概念，请用更具体的构念词，或直接查量表库。")


# ---------------------------------------------------------------- L2: ID 透传
def by_id(q):
    q = norm(q)
    if RE_SCALE_ID.match(q):
        rec = _store_lookup(S_STORE, q.upper())
        if rec is not None:
            return {"mode": "id", "kind": "scale", "id": q.upper(),
                    "path": lib_path("scale/knowledge/scales", "entities.json"), "record": rec}
        if _load_store(S_STORE) is None:
            return {"mode": "degraded", "kind": "scale", "id": q.upper(),
                    "path": lib_path("scale/knowledge/scales", "entities.json"), "record": None}
    if RE_CHAPTER_ID.match(q):
        ch = q.lower()
        fp = _safe_join(TEXTBOOK or "", ch + ".md")
        exists = bool(fp) and os.path.exists(fp)
        return {"mode": "id", "kind": "chapter", "id": ch,
                "path": ref_path("references", "textbook", ch + ".md"), "exists": exists}
    return None


# ---------------------------------------------------------------- L1: 概念词表
PARTIAL_TAIL = 2
VARIANT_MIN_LEN = 2
VARIANT_MIN_COVER = 0.5


def _covered_ratio(variant, query):
    vs = set(variant)
    if not vs:
        return 0.0
    return sum(1 for ch in vs if ch in query) / len(vs)


def _variant_hits(bridge, q):
    """反向匹配：查询包含词表变体时命中该概念（仅中文变体，避免英文短词误命中）。"""
    ql = norm(q)
    out = []
    for cid, b in bridge.items():
        best = None
        for v in b.get("zh", []) or []:
            vl = norm(v)
            if len(vl) < VARIANT_MIN_LEN or vl == ql or vl not in ql:
                continue
            cov = _covered_ratio(vl, ql)
            if cov < VARIANT_MIN_COVER:
                continue
            if best is None or len(vl) > len(best[0]):
                best = (vl, cov)
        if best is not None:
            out.append((b, best[0], best[1]))
    out.sort(key=lambda x: -len(x[1]))
    return out


def by_concept(bridge, q):
    ql = norm(q)
    if not ql:
        return []
    exact, partial = [], []
    for cid, b in bridge.items():
        labels = [cid, b.get("label_zh", "")] + b.get("zh", []) + b.get("en", [])
        if ql in [norm(x) for x in labels]:
            exact.append(b)
        elif any(ql in norm(x) for x in labels):
            partial.append(b)
    if exact:
        return exact + partial[:PARTIAL_TAIL]
    if partial:
        return partial + [b for b, _, _ in _variant_hits(bridge, q)][:PARTIAL_TAIL]
    return [b for b, _, _ in _variant_hits(bridge, q)][:PARTIAL_TAIL]


# ---------------------------------------------------------------- L3: 量表回退
def fallback(q, limit):
    """量表关键词回退；真实总数写入 _total_scales，截断可见。"""
    ql = norm(q)
    out = {"scales": []}
    for n in load_index("s", S_IDX):
        if (ql in norm(n.get("variable_zh")) or ql in norm(n.get("variable_en"))
                or ql in norm(n.get("construct_id")) or ql in norm(n.get("title"))):
            out["scales"].append({"id": n["scale_id"], "zh": n.get("variable_zh", ""),
                                  "en": n.get("variable_en", ""), "by": ["fallback"]})
    out["_total_scales"] = len(out["scales"])
    if limit:
        out["scales"] = out["scales"][:limit]
    return out


# ---------------------------------------------------------------- 富化 / 正文
def enrich(b, limit=None):
    """为量表条目补元信息；按上限截断并保留真实总数 _total_scales。"""
    smeta = {n["scale_id"]: n for n in load_index("s", S_IDX)}
    for s in b.get("scales", []):
        m = smeta.get(s["id"], {})
        s.update(n_dims=m.get("n_dims", 0), n_items=m.get("n_items", 0),
                 status=m.get("status", ""), has_scoring=m.get("has_scoring"),
                 path=lib_path("scale/knowledge/scales", "entities.json"))
    if limit:
        items = b.get("scales", []) or []
        prev = b.get("_total_scales")
        b["_total_scales"] = prev if isinstance(prev, int) and prev >= len(items) else len(items)
        if len(items) > limit:
            b["scales"] = items[:limit]
    return b


def _clip(text, n, path):
    """按 n 截断并显式标注原文长度与出处，消除静默截断。"""
    text = text or ""
    if len(text) <= n:
        return text
    return text[:n] + f"…（已截断，原文 {len(text)} 字符，完整内容见 {path}）"


def read_full(b, limit):
    """--full：从合并存储读量表维度与条目；读取故障与原文未覆盖严格区分。"""
    store_down = False
    for s in b.get("scales", [])[:limit]:
        r = _store_lookup(S_STORE, s.get("id", ""))
        if r is None:
            if _load_store(S_STORE) is None:
                store_down = True
            continue
        s["dimensions"] = r.get("dimensions", [])
        s["items"] = r.get("items", [])
        s["reference_used"] = r.get("reference_used", "")
        s["background"] = r.get("background", "")
    b["_store_down"] = store_down
    return b


# ---------------------------------------------------------------- 输出
def fmt(b, q, full, limit):
    L = []
    is_fb = b["concept_id"].startswith("fallback:")
    if not is_fb:
        L.append(f"=== 概念桥接命中: {b.get('label_zh','')} ({b['concept_id']}) ===")
    if REF_ROOT is None:
        L.append(REF_MISSING_HINT)
    elif b.get("chapter"):
        ch = b["chapter"]
        ch_no = ch[2:].lstrip("0") if isinstance(ch, str) and len(ch) >= 2 else str(ch)
        L.append(f"教材锚点: 第{ch_no}章 {b.get('chapter_title','')}"
                 f"  → {ref_path('references', 'textbook', (ch if isinstance(ch, str) else '') + '.md')}"
                 f"  引用格式【出处：教材,第X章·Y节】")
    else:
        L.append("教材锚点: 本教材未覆盖该概念")
    cnote = (b.get("note") or "").strip()
    if cnote:
        L.append(f"挂载说明: {cnote}")
    L.append("")
    items = b.get("scales", []) or []
    total = b.get("_total_scales", len(items))
    shown = items[:limit]
    L.append(f"【量表 {len(shown)}】")
    if not items:
        L.append("  （本概念在库中无匹配条目）")
    elif total > len(shown):
        L.append(f"  [截断] 本概念下共 {total} 条量表，受 --limit {limit} "
                 f"限制仅展示 {len(shown)} 条；展示上限封顶为 "
                 f"{ABSORBED_CONTRACT['maximum_recommendations']}，超出部分不再生效；"
                 f"请用更精确的关键词收窄")
    for it in shown:
        L.append(f"  {it['id']}  {it['zh']} / {it['en']}")
        L.append(f"       {it.get('n_dims',0)} 维度 / {it.get('n_items',0)} 题  状态 {it.get('status','')}  → {it['path']}")
        if it.get("has_scoring") is False:
            L.append("       计分方式: （原文未覆盖）该量表各维度的计分方式在原始资料中未载明，"
                     "使用前须回原始文献核对，不臆造计分规则。")
        if full:
            if b.get("_store_down") and not it.get("dimensions") and not it.get("items"):
                L.append("       （读取故障：合并存储不可用，量表维度与条目未能读出——须先修复存储资产）")
            for d in it.get("dimensions", [])[:6]:
                sc = d.get("scoring") or "（计分方式未载明）"
                L.append(f"       维度: {d.get('name_zh','')} ({d.get('item_count',0)}题, {sc})")
            for itx in it.get("items", [])[:5]:
                rv = " [反向]" if itx.get("reverse") else ""
                L.append(f"         {itx.get('no','')}. {itx.get('text','')}{rv}")
            if it.get("reference_used"):
                L.append(f"       取用文献: {_clip(it['reference_used'], 110, it['path'])}")
            bg = (it.get("background") or "").strip()
            if bg:
                L.append(f"       原始出处: {_clip(bg, 200, it['path'])}")
            else:
                L.append("       原始出处: （原文未覆盖）——正式引用前须回原始文献核对，"
                         "不得以取用文献替代")
        L.append("")
    return "\n".join(L)


def _positive_int(s):
    try:
        v = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"必须是正整数，收到: {s!r}")
    if v < 1:
        raise argparse.ArgumentTypeError(f"必须是 >=1 的整数，收到: {v}")
    return v


def _shorten(q, n=60):
    q = (q or "").strip()
    return q if len(q) <= n else q[:n] + f"…（共 {len(q)} 字符）"


def _chapter_count():
    if not TEXTBOOK or not os.path.isdir(TEXTBOOK):
        return 0
    return len([f for f in os.listdir(TEXTBOOK) if re.fullmatch(r"ch\d{2}\.md", f)])


# --- 规模自证：确定性校验契约（零出站、纯本地索引） ---
ABSORBED_CONTRACT = {
    "maximum_recommendations": 5,
    "sort_is_semantic_relevance": False,
}
_SELF_EVIDENCE_LIBS = (
    ("concepts", "概念词表"),
    ("textbook", "教材章节"),
    ("scales", "量表"),
)


def library_self_evidence():
    """三口径规模自证：概念词表 / 教材章数 / 量表索引，对账失败返回 ok=False。

    判据是「索引自述数 == 实际数且 > 0」：索引被截断或合并出错时，
    规模声明与真实库容量会一起漂移，只有拿 _meta.count 对账才暴露得出来。
    桥接词表的 source_libs 同样对账——单库自洽不等于桥接没有虚标。
    """
    evidence, ok_all = {}, True
    bd = load_json(BRIDGE, fatal=False)
    # 概念词表
    if isinstance(bd, dict):
        actual = len(bd.get("concepts", {}))
        try:
            expected = int((bd.get("_meta") or {}).get("source_concepts", -1))
        except (TypeError, ValueError):
            expected = -1
        ok = expected == actual and actual > 0
        evidence["concepts"] = {"label": "概念词表", "expected": expected, "actual": actual, "ok": ok}
    else:
        evidence["concepts"] = {"label": "概念词表", "expected": None, "actual": None,
                                "ok": False, "error": "桥接索引不可解析"}
    ok_all = ok_all and evidence["concepts"]["ok"]
    # 教材章节（固定期望 12 章）
    actual = _chapter_count()
    ok = actual == 12
    evidence["textbook"] = {"label": "教材章节", "expected": 12, "actual": actual, "ok": ok}
    ok_all = ok_all and ok
    # 量表索引
    sd = load_json(S_IDX, fatal=False) if S_IDX else None
    if isinstance(sd, dict):
        actual = len(sd.get("nodes", []))
        try:
            expected = int((sd.get("_meta") or {}).get("count", -1))
        except (TypeError, ValueError):
            expected = -1
        ok = expected == actual and actual > 0
        evidence["scales"] = {"label": "量表", "expected": expected, "actual": actual, "ok": ok}
    else:
        evidence["scales"] = {"label": "量表", "expected": None, "actual": None,
                              "ok": False, "error": "量表索引不可解析或路径未就绪"}
    ok_all = ok_all and evidence["scales"]["ok"]
    # 桥接声明的量表数跨库对账
    declared = ((bd or {}).get("_meta") or {}).get("source_libs") or {}
    if "scales" in declared:
        ok = declared["scales"] == evidence["scales"].get("actual")
        evidence["bridge_scales"] = {"label": "桥接声明 量表", "expected": declared["scales"],
                                     "actual": evidence["scales"].get("actual"), "ok": ok}
        ok_all = ok_all and ok
    return evidence, ok_all


def _evidence_brief(evidence):
    parts = []
    for key, label in _SELF_EVIDENCE_LIBS:
        e = evidence.get(key, {})
        parts.append("%s %s/%s" % (label, e.get("actual"), e.get("expected")))
    return "、".join(parts) + "（实际/自证）"


def enforce_absorbed_contract(limit):
    """返回 (有效条数, 规模自证, 口径行)；自证失败返回 (None, None, 失败行)。"""
    evidence, ok = library_self_evidence()
    if not ok:
        bad = ["%s expected=%r actual=%r" % (k, v.get("expected"), v.get("actual"))
               for k, v in evidence.items() if not v.get("ok")]
        return None, None, "[FAIL] 规模自证失败：%s；停止输出检索结论" % "；".join(bad)
    cap = ABSORBED_CONTRACT["maximum_recommendations"]
    effective = min(int(limit), cap)
    note = ("[口径声明] 范围=教材定位与量表条目；排序依据=库内编号/命中顺序（非语义相关性）；"
            "单类展示上限=%d；资产自证=%s" % (cap, _evidence_brief(evidence)))
    if effective != int(limit):
        note += "；[截断] 原请求 --limit %d → 上限 %d（吸收规则封顶）" % (int(limit), effective)
    return effective, evidence, note


def main():
    ap = argparse.ArgumentParser(description="组织行为学学习伙伴 · 概念检索（教材定位与量表条目）")
    ap.add_argument("query", help="概念词(如 情感/领导力) 或 ID(如 S001/ch06)")
    ap.add_argument("--full", action="store_true", help="展开量表维度与条目")
    ap.add_argument("--limit", type=_positive_int, default=5,
                    help="每类结果展示条数（正整数，默认 5）。展示上限封顶为 5，"
                         "超过部分截断并在结果中显式提示")
    ap.add_argument("--json", action="store_true", help="输出原始 JSON")
    ap.add_argument("--root", default=None,
                    help="包根目录（覆盖自动定位；等价环境变量 OBHRM_ROOT）")
    args = ap.parse_args()
    if not args.query.strip():
        ap.error("查询词不能为空（空查询会命中全部概念，结果无意义）")

    root = args.root or os.environ.get("OBHRM_ROOT") or None
    boot_err = _bootstrap(root)
    if not boot_err:
        args.limit, self_evidence, contract_note = enforce_absorbed_contract(args.limit)
        if args.limit is None:
            print(contract_note, file=sys.stderr)
            return 2
        print(contract_note, file=sys.stderr)
    if boot_err:
        print(boot_err, file=sys.stderr)
        return 1
    if not os.path.exists(BRIDGE):
        print(f"[错误] 桥接索引缺失：{os.path.basename(BRIDGE)}", file=sys.stderr)
        return 1
    bridge = load_json(BRIDGE).get("concepts", {})

    # L2
    hit = by_id(args.query)
    if hit and hit.get("mode") == "degraded":
        print(f"[错误] 合并存储不可用，无法读取条目 {hit['id']} 的正文"
              f"（{hit['path']}）；这不是「库内无此条目」，而是资产读取故障。", file=sys.stderr)
        print(f"=== ID 精确命中: {hit['id']} ({hit['kind']}) —— 但正文不可用 ===")
        print(f"路径: {hit['path']}")
        return 2
    if hit:
        if args.json:
            print(json.dumps(hit, ensure_ascii=False, indent=2))
        else:
            print(f"=== ID 精确命中: {hit['id']} ({hit['kind']}) ===")
            print(f"路径: {hit['path']}")
            if hit["kind"] == "scale" and not args.full:
                print("（加 --full 读取完整记录）")
            if hit["kind"] == "chapter":
                print("（教材章节：加 --full 或读取该文件核对节号）")
            if args.full and hit.get("record"):
                rec = json.dumps(hit["record"], ensure_ascii=False, indent=2)
                print(_clip(rec, 4000, hit["path"]))
        return 0

    # L1
    hits = by_concept(bridge, args.query)
    if hits:
        shown_n = min(len(hits), CONCEPT_CAP)
        relaxed_by = [v for _, v, _ in _variant_hits(bridge, args.query)]
        relaxed_note = ""
        if relaxed_by and not any(
                norm(args.query) in [norm(x) for x in
                                     ([b.get("concept_id", ""), b.get("label_zh", "")]
                                      + (b.get("zh", []) or []) + (b.get("en", []) or []))]
                for b in hits):
            relaxed_note = ("（本结果含变体匹配：查询词与词表变体不完全相同，"
                            "已按构念变体放宽，如「%s」→「%s」；非精确匹配）"
                            % (args.query, " / ".join(relaxed_by[:3])))
        if args.json:
            out = [read_full(enrich(dict(h), args.limit), args.limit) if args.full
                   else enrich(dict(h), args.limit) for h in hits[:CONCEPT_CAP]]
            payload = {"mode": "concept", "query": args.query,
                       "total_matched": len(hits), "shown": shown_n, "concepts": out,
                       "scale_self_evidence": self_evidence}
            if relaxed_note:
                payload["relaxed_match"] = True
                payload["relaxed_note"] = relaxed_note
            item_trunc = []
            degraded = False
            for b in out:
                items = b.get("scales", []) or []
                total = b.get("_total_scales", len(items))
                if total > len(items):
                    item_trunc.append({"concept_id": b.get("concept_id", ""),
                                       "kind": "量表", "total": total, "shown": len(items)})
                b.pop("_total_scales", None)
                if b.pop("_store_down", None):
                    degraded = True
            if item_trunc:
                payload["item_truncated"] = item_trunc
            if degraded:
                payload["degraded"] = True
                payload["degraded_reason"] = (
                    "合并存储不可用，条目的正文字段未能读出；本结果仅为索引摘要。"
                    "这不是「库内无匹配」，而是资产读取故障。")
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 2 if degraded else 0
        blocks, degraded = [], False
        for h in hits[:CONCEPT_CAP]:
            b = enrich(dict(h), args.limit)
            if args.full:
                b = read_full(b, args.limit)
                if b.get("_store_down"):
                    degraded = True
            blocks.append(fmt(b, args.query, args.full, args.limit))
        print(PATH_HINT)
        if relaxed_note:
            print(relaxed_note)
        if len(hits) > CONCEPT_CAP:
            print(TRUNC_HINT.format(total=len(hits), shown=shown_n))
        print(("─" * 70 + "\n").join(blocks))
        if degraded:
            print("[错误] 合并存储不可用，部分条目的正文字段未能读出；"
                  "以上仅为索引摘要，须先修复存储资产。", file=sys.stderr)
            return 2
        return 0

    # L3
    fb = fallback(args.query, args.limit)
    total = fb.get("_total_scales", 0)
    if total == 0:
        ns = len(load_index("s", S_IDX))
        nc = len(bridge)
        hint = (f"[未命中] 概念词表({nc} 个概念)与量表库({ns} 个量表)均无匹配: "
                f"{_shorten(args.query)}")
        if args.json:
            print(json.dumps({"mode": "miss", "query": args.query, "scales": [],
                              "lib_sizes": {"concepts": nc, "scales": ns},
                              "scale_self_evidence": self_evidence},
                             ensure_ascii=False, indent=2))
            print(hint, file=sys.stderr)
            print("建议：更换更通用的构念词（如「领导」「绩效」「信任」），或用英文原词重试。",
                  file=sys.stderr)
            return 0
        print(hint)
        print("建议：更换更通用的构念词（如「领导」「绩效」「信任」），或用英文原词重试。")
        return 0
    if args.json:
        fb_json = enrich({"concept_id": "fallback:" + args.query, "label_zh": args.query,
                          "zh": [args.query], "en": [args.query],
                          "note": "全库回退检索结果", **fb}, None)
        payload = {"mode": "fallback", "query": args.query,
                   "scales": fb_json.get("scales", []), "scale_self_evidence": self_evidence}
        items = payload["scales"]
        t = fb.get("_total_scales", len(items))
        if t > len(items):
            payload["item_truncated"] = [{"kind": "量表", "total": t, "shown": len(items)}]
        if args.full:
            fb_full = read_full(dict(fb_json), args.limit)
            degraded_l3 = bool(fb_full.get("_store_down"))
            if degraded_l3:
                payload["degraded"] = True
                payload["degraded_reason"] = (
                    "合并存储不可用，条目的正文字段未能读出；本结果仅为索引摘要。"
                    "这不是「库内无匹配」，而是资产读取故障。")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2 if payload.get("degraded") else 0
    print(f"=== 概念词表未收录「{_shorten(args.query)}」，已回退量表库检索（命中 {total} 条）===")
    print("提示：若该概念高频使用，可在 knowledge/_bridge.json 的概念词表中补录。\n")
    block = enrich({"concept_id": "fallback:" + args.query, "label_zh": args.query,
                    "zh": [args.query], "en": [args.query],
                    "note": "全库回退检索结果", **fb}, args.limit)
    degraded = False
    if args.full:
        block = read_full(block, args.limit)
        degraded = bool(block.get("_store_down"))
    print(PATH_HINT)
    print(fmt(block, args.query, args.full, args.limit))
    if degraded:
        print("[错误] 合并存储不可用，部分条目的正文字段未能读出；"
              "以上仅为索引摘要，须先修复存储资产。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
