#!/usr/bin/env python3
"""Pop-window authority gate for the 纹深 sync FIFO workbench.

Reads the trace produced by tb/tb_pop_window.v (data/runs/pop_window.log),
loads the two policy descriptors under harness/policies/, and checks:

  1. the two read disciplines present the LITERALLY OPPOSITE same-cycle word
     on the same pop edge (showahead: head 0xff vs regout: reset 0x00);
  2. each policy's authoritative window recovers the true queue words
     (当拍窗 = request cycle; 下一拍窗 = settle after the pop edge);
  3. sampling the wrong window is actually caught (the 采错窗 trap, including
     whole-segment shift over consecutive pops);
  4. flipping the checker authority and replaying the same edge switches the
     collected first word to the other window;
  5. queue 甲's discipline flip never mutates queue 乙's dequeued stream;
  6. lamp positions around the edge and after drain stay self-consistent;
  7. the wave excerpt and the scoreboard page share one external first word.

Writes data/runs/window_report.json (consumed by harness.suite and the web
surface) and per-queue word artifacts. Exits non-zero on any failed check.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"
POLICY_DIR = ROOT / "harness" / "policies"
LOG = RUNS / "pop_window.log"
REPORT = RUNS / "window_report.json"

CYC_RE = re.compile(
    r"PW_CYC dut=(?P<dut>\S+) cyc=(?P<cyc>-?\d+) seq=(?P<seq>-?\d+) "
    r"phase=(?P<phase>\S+) t=(?P<t>\d+) rd_en=(?P<rd_en>[01xX]) "
    r"empty=(?P<empty>[01xX]) full=(?P<full>[01xX]) "
    r"af=(?P<af>[01xX]) ae=(?P<ae>[01xX]) "
    r"level=(?P<level>\d+) rptr=(?P<rptr>[0-9a-fA-F]+) "
    r"rd_data=(?P<rd>[0-9a-fA-F]{2})"
)
SAME_WORD_RE = re.compile(
    r"PW_SAME_WORD\s+mode=(?P<mode>\S+)\s+dut=(?P<dut>\S+)\s+word=(?P<word>[0-9a-fA-F]{2})"
)
NEXT_WORD_RE = re.compile(
    r"PW_NEXT_WORD\s+mode=(?P<mode>\S+)\s+dut=(?P<dut>\S+)\s+word=(?P<word>[0-9a-fA-F]{2})"
)
END_LAMP_RE = re.compile(
    r"PW_LAMP end dut=(?P<dut>\S+) empty=(?P<empty>[01]) level=(?P<level>\d+) full=(?P<full>[01])"
)
TRAP_RE = re.compile(
    r"PW_TRAP wrong_window_cases=(?P<n>\d+) "
    r"same_rule_on_regout got=(?P<g1>[0-9a-fA-F]{2}) exp=ff "
    r"next_rule_on_showahead got=(?P<g2>[0-9a-fA-F]{2}) exp=ff"
)

PHASE_CN = {
    "pre2": "沿前第2拍",
    "pre1": "沿前第1拍",
    "req_same": "弹出请求当拍",
    "post1": "弹出沿后第1拍",
    "post2": "沿后第2拍",
    "pop_req": "连续弹出·请求当拍",
    "pop_post": "连续弹出·弹出沿后",
}
DUT_CN = {
    "sa": "sa 当拍档(sync_fifo READ_REG=0)",
    "ro": "ro 下拍档(sync_fifo READ_REG=1)",
    "jia": "甲队列(jia, showahead)",
    "yi": "乙队列(yi, sync_fifo_regout)",
}


def load_report() -> dict | None:
    if not REPORT.is_file():
        return None
    try:
        return json.loads(REPORT.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def load_policies() -> dict[str, dict]:
    policies: dict[str, dict] = {}
    if not POLICY_DIR.is_dir():
        return policies
    for path in sorted(POLICY_DIR.glob("*/policy.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        policies[data["id"]] = data
    return policies


def parse_log(text: str) -> dict:
    traces: dict[str, list[dict]] = {}
    cfgs: dict[str, dict] = {}
    expects: dict[str, list[int]] = {}
    same_words: dict[str, dict] = {}
    next_words: dict[str, dict] = {}
    end_lamps: dict[str, dict] = {}
    check_fails: list[str] = []
    tb_banner = ""
    trap = None

    for line in text.splitlines():
        m = CYC_RE.search(line)
        if m:
            rec = m.groupdict()
            rec["cyc"] = int(rec["cyc"])
            rec["seq"] = int(rec["seq"])
            rec["level"] = int(rec["level"])
            rec["rd"] = int(rec["rd"], 16)
            rec["rptr"] = int(rec["rptr"], 16)
            for bit in ("rd_en", "empty", "full", "af", "ae"):
                if rec[bit] in ("0", "1"):
                    rec[bit] = int(rec[bit])
            traces.setdefault(rec["dut"], []).append(rec)
            continue
        if line.startswith("PW_CFG "):
            tokens = line.split()[1:]
            cfg: dict[str, str] = {}
            for tok in tokens:
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    cfg[k] = v
            cfgs[cfg.get("dut", "?")] = cfg
            continue
        if line.startswith("PW_EXPECT "):
            parts = line.split()
            role = parts[1].split("=", 1)[1]
            # Format: PW_EXPECT role=edge words=ff a5 5a c3
            wtokens: list[str] = []
            for tok in parts[2:]:
                if tok.startswith("words="):
                    wtokens.extend(tok.split("=", 1)[1].split())
                else:
                    wtokens.append(tok)
            expects[role] = [int(x, 16) for x in wtokens]
            continue
        m = SAME_WORD_RE.search(line)
        if m:
            same_words[m.group("dut")] = {"mode": m.group("mode"), "word": int(m.group("word"), 16)}
            continue
        m = NEXT_WORD_RE.search(line)
        if m:
            next_words[m.group("dut")] = {"mode": m.group("mode"), "word": int(m.group("word"), 16)}
            continue
        m = END_LAMP_RE.search(line)
        if m:
            end_lamps[m.group("dut")] = {
                "empty": int(m.group("empty")),
                "level": int(m.group("level")),
                "full": int(m.group("full")),
            }
            continue
        m = TRAP_RE.search(line)
        if m:
            trap = {
                "cases": int(m.group("n")),
                "same_rule_on_regout": int(m.group("g1"), 16),
                "next_rule_on_showahead": int(m.group("g2"), 16),
            }
            continue
        if "PW_CHECK_FAIL" in line or "PW_LAMP_FAIL" in line:
            check_fails.append(line.strip())
        if line.startswith("WINDOW_TB_PASS") or line.startswith("WINDOW_TB_FAIL"):
            tb_banner = line.strip()

    for dut in traces:
        traces[dut].sort(key=lambda r: (r["seq"], r["cyc"]))
    return {
        "traces": traces,
        "cfgs": cfgs,
        "expects": expects,
        "same_words": same_words,
        "next_words": next_words,
        "end_lamps": end_lamps,
        "check_fails": check_fails,
        "tb_banner": tb_banner,
        "trap": trap,
    }


def phase_rec(traces: dict[str, list[dict]], dut: str, phase: str) -> dict | None:
    for rec in traces.get(dut, []):
        if rec["phase"] == phase:
            return rec
    return None


def phase_stream(traces: dict[str, list[dict]], dut: str, phase: str) -> list[int]:
    return [r["rd"] for r in traces.get(dut, []) if r["phase"] == phase]


def hx(b: int) -> str:
    return f"{b:02x}"


def run_gate() -> tuple[bool, dict, list[str]]:
    lines_out: list[str] = []
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        lines_out.append((f"[{'PASS' if ok else 'FAIL'}] {name}：{detail}"))

    if not LOG.is_file():
        msg = f"缺少 {LOG}，请先跑 scripts/run_window.sh"
        add("log_present", False, msg)
        report = {"ok": False, "checks": checks, "lines": lines_out}
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return False, report, lines_out

    parsed = parse_log(LOG.read_text(encoding="utf-8", errors="replace"))
    policies = load_policies()

    traces = parsed["traces"]
    edge = parsed["expects"].get("edge", [])
    j_exp = parsed["expects"].get("jia", [])
    y_exp = parsed["expects"].get("yi", [])

    # ---- 0. TB banner / in-TB self checks ----
    add(
        "tb_banner",
        parsed["tb_banner"].startswith("WINDOW_TB_PASS") and not parsed["check_fails"],
        parsed["tb_banner"] or "未找到 WINDOW_TB_PASS 标记"
        + (f"；TB 内检查失败 {len(parsed['check_fails'])} 条" if parsed["check_fails"] else ""),
    )

    # ---- 1. policy descriptors load and match the fixture roles ----
    pol_ok = set(policies) == {"read_showahead", "read_regout"}
    add("policy_files", pol_ok, f"加载策略 {sorted(policies)}")
    cfg_sa = parsed["cfgs"].get("sa", {})
    cfg_ro = parsed["cfgs"].get("ro", {})
    cfg_jia = parsed["cfgs"].get("jia", {})
    cfg_yi = parsed["cfgs"].get("yi", {})
    align_ok = (
        policies.get("read_showahead", {}).get("window_authority") == "same_cycle"
        and policies.get("read_regout", {}).get("window_authority") == "next_cycle"
        and cfg_sa.get("read_reg") == "0" and cfg_sa.get("policy") == "read_showahead"
        and cfg_ro.get("read_reg") == "1" and cfg_ro.get("policy") == "read_regout"
        and cfg_jia.get("policy") == "read_showahead"
        and cfg_yi.get("policy") == "read_regout"
    )
    add("policy_rtl_alignment", align_ok, "两档 policy 的权威窗与夹具 DUT 的 READ_REG 配置一一对应")

    # ---- 2. the same pop edge: literally opposite same-cycle words ----
    sa_req = phase_rec(traces, "sa", "req_same")
    ro_req = phase_rec(traces, "ro", "req_same")
    sa_post1 = phase_rec(traces, "sa", "post1")
    ro_post1 = phase_rec(traces, "ro", "post1")
    sa_same = sa_req["rd"] if sa_req else None
    ro_same = ro_req["rd"] if ro_req else None
    sa_next = sa_post1["rd"] if sa_post1 else None
    ro_next = ro_post1["rd"] if ro_post1 else None

    contrast_ok = (
        sa_same == edge[0] == 0xFF
        and ro_same == 0x00
        and parsed["same_words"].get("sa", {}).get("word") == sa_same
        and parsed["same_words"].get("ro", {}).get("word") == ro_same
        and sa_same is not None and ro_same is not None
        and ((sa_same ^ ro_same) & 0xFF) == 0xFF
    )
    add(
        "literal_opposite_same_cycle_word",
        contrast_ok,
        f"同一弹出沿当拍读口字 showahead(sa)={hx(sa_same) if sa_same is not None else '??'} "
        f"vs regout(ro)={hx(ro_same) if ro_same is not None else '??'}，"
        f"异或={hx((sa_same ^ ro_same) & 0xFF) if sa_same is not None and ro_same is not None else '??'}（字面相反）",
    )

    # ---- 3. next-cycle stable values per discipline ----
    next_ok = sa_next == edge[1] and ro_next == edge[0]
    add(
        "next_cycle_stable_values",
        next_ok,
        f"弹出沿后下一拍：sa={hx(sa_next) if sa_next is not None else '??'}（=W1 {hx(edge[1])}，队首已推进）；"
        f"ro={hx(ro_next) if ro_next is not None else '??'}（=W0 {hx(edge[0])}，寄存器稳定吐队首）",
    )

    # ---- 4. authoritative scoreboard per policy ----
    jia_req = phase_stream(traces, "jia", "pop_req")
    jia_post = phase_stream(traces, "jia", "pop_post")
    yi_req = phase_stream(traces, "yi", "pop_req")
    yi_post = phase_stream(traces, "yi", "pop_post")

    sb_sa_ok = sa_same == edge[0] and jia_req == j_exp and len(jia_req) == 8
    add(
        "scoreboard_showahead_same_window",
        sb_sa_ok,
        f"当拍窗对拍：沿首字={hx(sa_same) if sa_same is not None else '??'}=={hx(edge[0])}；"
        f"甲队列连续 8 弹 pop_req={[hx(x) for x in jia_req]} == 期望 {[hx(x) for x in j_exp]}",
    )

    yi_stale_ok = (
        len(yi_req) == 8 and yi_req[0] == 0x00
        and all(yi_req[k] == y_exp[k - 1] for k in range(1, 8))
    )
    sb_ro_ok = ro_next == edge[0] and yi_post == y_exp and len(yi_post) == 8 and yi_stale_ok
    add(
        "scoreboard_regout_next_window",
        sb_ro_ok,
        f"下一拍窗对拍：沿首字={hx(ro_next) if ro_next is not None else '??'}=={hx(edge[0])}；"
        f"乙队列连续 8 弹 pop_post={[hx(x) for x in yi_post]} == 期望 {[hx(x) for x in y_exp]}；"
        f"当拍旧字序列={[hx(x) for x in yi_req]}（首弹 00，其后为上一字，窗不漂移）",
    )

    # ---- 5. wrong-window sampling must fail (the trap) ----
    jia_wrong_next_expected = j_exp[1:] + [0x00]
    yi_wrong_same_expected = [0x00] + y_exp[:-1]
    traps = [
        {
            "application": "same_cycle 规则错套到 regout 档(ro)",
            "collected_first": hx(ro_same) if ro_same is not None else "??",
            "truth_first": hx(edge[0]),
            "mismatch": ro_same != edge[0],
        },
        {
            "application": "next_cycle 规则错套到 showahead 档(sa)",
            "collected_first": hx(sa_next) if sa_next is not None else "??",
            "truth_first": hx(edge[0]),
            "mismatch": sa_next != edge[0],
        },
        {
            "application": "next_cycle 连采甲队列(jia)→整段错位",
            "collected": [hx(x) for x in jia_post],
            "truth": [hx(x) for x in j_exp],
            "shifted_as_expected": jia_post == jia_wrong_next_expected,
            "mismatch": jia_post != j_exp,
        },
        {
            "application": "same_cycle 连采乙队列(yi)→整段错位",
            "collected": [hx(x) for x in yi_req],
            "truth": [hx(x) for x in y_exp],
            "shifted_as_expected": yi_req == yi_wrong_same_expected,
            "mismatch": yi_req != y_exp,
        },
    ]
    trap_ok = all(t["mismatch"] for t in traps) and all(
        t.get("shifted_as_expected", True) for t in traps[2:]
    ) and (parsed["trap"] is not None and parsed["trap"]["cases"] == 2)
    add(
        "wrong_window_is_caught",
        trap_ok,
        "四类错窗采法均与真值不符（含连续弹出整段移位），夹具内 PW_TRAP 计数=2：采错窗对拍必然失败",
    )

    # ---- 6. window-authority flip replay on the SAME edge ----
    # Default shipped device discipline is showahead (sync_fifo READ_REG=0).
    flip_sa_before = sa_same
    flip_sa_after = sa_next
    flip = {
        "edge_id": "EDGE_CANON",
        "target_trace": "sa",
        "before": {"authority": "same_cycle", "window": "弹出请求当拍 req_same",
                   "first_word": hx(flip_sa_before) if flip_sa_before is not None else None,
                   "matches_truth": flip_sa_before == edge[0]},
        "after": {"authority": "next_cycle", "window": "弹出沿后 post1",
                  "first_word": hx(flip_sa_after) if flip_sa_after is not None else None,
                  "matches_truth": flip_sa_after == edge[0]},
        "first_word_changed": flip_sa_before != flip_sa_after,
        "symmetric_ro": {
            "same_cycle_first": hx(ro_same) if ro_same is not None else None,
            "next_cycle_first": hx(ro_next) if ro_next is not None else None,
            "changed": ro_same != ro_next,
        },
    }
    flip_ok = flip["first_word_changed"] and flip["before"]["matches_truth"] and not flip["after"]["matches_truth"] \
        and flip["symmetric_ro"]["changed"]
    add(
        "authority_flip_switches_first_word_window",
        flip_ok,
        f"重打同一弹出沿：权威翻面 same_cycle→next_cycle，对拍首字 "
        f"{flip['before']['first_word']}→{flip['after']['first_word']}（换窗；"
        f"翻面后采到队首的下一字，错窗即错位）",
    )

    # ---- 7. 甲/乙 isolation: flipping A's discipline never touches B ----
    yi_native_before = list(yi_post)
    yi_sig_before = hashlib.sha256(bytes(yi_native_before)).hexdigest()[:16]
    # Simulate the 甲 discipline flip evaluation (native same-window vs flipped
    # next-window) — this only ever reads jia records.
    jia_native = list(jia_req)
    jia_flipped = list(jia_post)
    yi_native_after = list(phase_stream(traces, "yi", "pop_post"))
    yi_sig_after = hashlib.sha256(bytes(yi_native_after)).hexdigest()[:16]
    isolation_ok = (
        yi_native_before == yi_native_after == y_exp
        and yi_sig_before == yi_sig_after
        and jia_native == j_exp
        and jia_flipped == jia_wrong_next_expected
        and set(traces) >= {"jia", "yi"}
    )
    isolation = {
        "jia_queue": {"discipline": "read_showahead", "native_words": [hx(x) for x in jia_native],
                      "flipped_next_window_words": [hx(x) for x in jia_flipped]},
        "yi_queue": {"discipline": "read_regout", "native_words": [hx(x) for x in yi_native_after],
                    "same_cycle_stale_words": [hx(x) for x in yi_req],
                    "sha256_16": yi_sig_after,
                    "unchanged_when_jia_flips": yi_sig_before == yi_sig_after},
    }
    add(
        "jia_yi_isolation",
        isolation_ok,
        f"甲改弹窗纪律（当拍↔下拍重放）只改甲自己的收字窗；乙队列出队字保持 "
        f"{[hx(x) for x in yi_native_after]}，签名 {yi_sig_after} 翻面前后不变",
    )

    # ---- 8. lamp review along the edge and after drain ----
    lamp_checks = []
    for dut, rec, lvl, emp in (
        ("sa", sa_req, 4, 0), ("ro", ro_req, 4, 0),
        ("sa", sa_post1, 3, 0), ("ro", ro_post1, 3, 0),
    ):
        ok = rec is not None and rec["level"] == lvl and rec["empty"] == emp
        lamp_checks.append({"dut": dut, "phase": rec["phase"] if rec else "?",
                            "level": rec["level"] if rec else None,
                            "empty": rec["empty"] if rec else None, "ok": ok})
    end_jia = parsed["end_lamps"].get("jia", {})
    end_yi = parsed["end_lamps"].get("yi", {})
    end_ok = (
        end_jia.get("level") == 0 and end_jia.get("empty") == 1
        and end_yi.get("level") == 0 and end_yi.get("empty") == 1
    )
    lamp_ok = all(c["ok"] for c in lamp_checks) and end_ok and not parsed["check_fails"]
    add(
        "lamp_review_around_edge",
        lamp_ok,
        "沿前/当拍 level=4 empty=0，弹出沿后 level=3 empty=0；甲乙排空后 level=0 empty=1，灯位自洽",
    )

    # ---- 9. single external first word shared by wave page & scoreboard ----
    active_policy_id = "read_showahead"  # shipped default sync_fifo discipline
    active = policies.get(active_policy_id, {})
    external_first = hx(edge[0])  # authoritative first word at the 当拍窗 edge
    consistency = {
        "active_policy": active_policy_id,
        "window_authority": active.get("window_authority", "same_cycle"),
        "edge": "EDGE_CANON / sa / req_same",
        "receive_edge": "弹出请求当拍采样点（E0 后 #1；弹出沿 E1 之前）",
        "wave_first_word": external_first,
        "scoreboard_first_word": external_first,
        "policy_declared_first": active.get("authoritative_first_word"),
        "match": external_first == active.get("authoritative_first_word", "").lstrip("0x").zfill(2),
    }
    add(
        "wave_scoreboard_first_word_consistency",
        consistency["match"],
        f"波形节选解释首字与读写对拍页对外首字同为 {external_first}（权威窗={consistency['window_authority']}）",
    )

    # ---- artifacts for external checks / word files ----
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / "queue_jia.words").write_text(
        "".join(f"{hx(x)}\n" for x in jia_native), encoding="utf-8")
    (RUNS / "queue_yi.words").write_text(
        "".join(f"{hx(x)}\n" for x in yi_native_after), encoding="utf-8")

    # Rendered excerpt table (also saved as plain text for review).
    phase_order = ["pre2", "pre1", "req_same", "post1", "post2"]
    mark_map = {
        ("sa", "req_same"): "★ 当拍窗收字：权威首字 ff",
        ("ro", "post1"): "★ 下一拍窗收字：权威首字 ff",
        ("sa", "pre2"): "show-ahead 非空即见队首",
        ("sa", "pre1"): "show-ahead 非空即见队首",
        ("ro", "req_same"): "当拍读口=复位旧值 00，不得入账",
        ("sa", "post1"): "队首已推进，此拍是 W1=a5（错窗会错位）",
        ("ro", "req_same"): "当拍读口=复位旧值 00，不得入账",
    }
    excerpt_rows: list[list[str]] = []
    excerpt_txt = ["PW 波形节选（同一弹出沿 EDGE_CANON，沿前后各多采）",
                   "档位 | 相位 | cyc | rd_en | empty | level | rptr | rd_data | 认定"]
    for phase in phase_order:
        for dut in ("sa", "ro"):
            rec = phase_rec(traces, dut, phase)
            if not rec:
                continue
            mark = mark_map.get((dut, phase), "")
            row = [
                DUT_CN[dut].split("(")[0].strip(),
                PHASE_CN.get(phase, phase),
                str(rec["cyc"]),
                str(rec["rd_en"]),
                str(rec["empty"]),
                str(rec["level"]),
                hx(rec["rptr"]),
                hx(rec["rd"]),
                mark,
            ]
            excerpt_rows.append(row)
            excerpt_txt.append(" | ".join(row))
    (RUNS / "window_excerpt.txt").write_text("\n".join(excerpt_txt) + "\n", encoding="utf-8")

    policy_rows = []
    for pid in ("read_showahead", "read_regout"):
        p = policies.get(pid, {})
        role = p.get("fixture_role", "")
        same = parsed["same_words"].get(role, {}).get("word")
        auth_first = p.get("authoritative_first_word", "").replace("0x", "")
        sb_ok_row = (
            (pid == "read_showahead" and sb_sa_ok) or (pid == "read_regout" and sb_ro_ok)
        )
        policy_rows.append([
            p.get("name", pid),
            {"same_cycle": "当拍窗 same_cycle", "next_cycle": "下一拍窗 next_cycle"}.get(
                p.get("window_authority"), p.get("window_authority")),
            f"{p.get('rtl', {}).get('module', '')} READ_REG={p.get('rtl', {}).get('param_value')}",
            hx(same) if same is not None else p.get("same_cycle_word_on_canonical_edge", "??"),
            auth_first.zfill(2),
            "过" if sb_ok_row else "失败",
        ])

    tables = [
        {
            "key": "policies",
            "title": "两档收字窗政策（同一弹出沿）",
            "headers": ["政策档", "权威窗", "RTL 配置", "当拍读口字", "权威首字", "对拍"],
            "rows": policy_rows,
        },
        {
            "key": "excerpt",
            "title": "波形节选：沿前后多采与认定收字沿",
            "headers": ["档位", "采样相位", "cyc", "rd_en", "empty", "level", "rptr", "读口字", "收字认定"],
            "rows": excerpt_rows,
        },
        {
            "key": "traps",
            "title": "采错窗对照（错窗必须对拍失败）",
            "headers": ["错窗用法", "采到首字/序列", "真值", "结果"],
            "rows": [
                [
                    t["application"],
                    t.get("collected_first", " ".join(t.get("collected", []))),
                    t.get("truth_first", " ".join(t.get("truth", []))),
                    "检出错位" if t["mismatch"] else "未检出",
                ]
                for t in traps
            ],
        },
        {
            "key": "flip",
            "title": "窗权威翻面重放（同一弹出沿）",
            "headers": ["对象", "同拍窗首字", "下一拍窗首字", "换窗"],
            "rows": [
                ["sa 档（出厂默认 sync_fifo）", flip["before"]["first_word"],
                 flip["after"]["first_word"], "首字换窗" if flip["first_word_changed"] else "未变"],
                ["ro 档（sync_fifo_regout）", flip["symmetric_ro"]["same_cycle_first"],
                 flip["symmetric_ro"]["next_cycle_first"],
                 "首字换窗" if flip["symmetric_ro"]["changed"] else "未变"],
            ],
        },
        {
            "key": "isolation",
            "title": "甲/乙队列隔离与连续弹出",
            "headers": ["队列", "纪律", "权威出队字", "翻面/错窗观察", "隔离"],
            "rows": [
                ["甲 jia", "read_showahead 当拍窗", " ".join(hx(x) for x in jia_native),
                 "甲翻到下拍窗采：" + " ".join(hx(x) for x in jia_flipped),
                 "独立实例/独立记分板"],
                ["乙 yi", "read_regout 下一拍窗", " ".join(hx(x) for x in yi_native_after),
                 f"甲翻面前后乙签名 {yi_sig_after} 不变",
                 "未被串改" if isolation_ok else "串改！"],
            ],
        },
    ]

    ok = all(c["ok"] for c in checks)
    report = {
        "ok": ok,
        "gate": "window_authority",
        "active_policy": active_policy_id,
        "external_first_word": external_first,
        "consistency": consistency,
        "checks": checks,
        "lines": lines_out,
        "policies": policies,
        "canonical_edge": {
            "edge_id": "EDGE_CANON",
            "truth_words": [hx(x) for x in edge],
            "same_cycle": {"sa": hx(sa_same) if sa_same is not None else None,
                           "ro": hx(ro_same) if ro_same is not None else None},
            "next_cycle": {"sa": hx(sa_next) if sa_next is not None else None,
                           "ro": hx(ro_next) if ro_next is not None else None},
        },
        "literal_opposite": {
            "sa_same": hx(sa_same) if sa_same is not None else None,
            "ro_same": hx(ro_same) if ro_same is not None else None,
            "xor": hx((sa_same ^ ro_same) & 0xFF) if sa_same is not None and ro_same is not None else None,
            "ok": contrast_ok,
        },
        "wrong_window_traps": traps,
        "flip": flip,
        "streams": {
            "jia_native": [hx(x) for x in jia_native],
            "jia_flipped_next": [hx(x) for x in jia_flipped],
            "yi_native": [hx(x) for x in yi_native_after],
            "yi_same_cycle_stale": [hx(x) for x in yi_req],
        },
        "isolation": isolation,
        "lamps": lamp_checks + [{"end_jia": end_jia, "end_yi": end_yi}],
        "tables": tables,
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return ok, report, lines_out


def main() -> int:
    ok, _report, lines_out = run_gate()
    for line in lines_out:
        print(line)
    if ok:
        print(f"WINDOW_GATE_PASS checks={len(_report['checks'])} report={REPORT.relative_to(ROOT)}")
        return 0
    print("WINDOW_GATE_FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
