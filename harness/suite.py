"""Multi-goal gate: wave sim pass AND synth latch-free AND scoreboard/lamps agree."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List

from harness import level_table, synth_parse, wave_parse, window_gate

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "data" / "runs"


def _run(script: str) -> tuple[bool, str]:
    path = ROOT / "scripts" / script
    RUNS.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["sh", str(path)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0, text


def run_simulation() -> dict:
    ok, log = _run("run_sim.sh")
    lines = [ln for ln in log.splitlines() if ln.strip()][-14:]
    wrep = window_gate.load_report()
    wok = bool(wrep and wrep.get("ok"))
    ext = (wrep or {}).get("external_first_word")
    excerpt_tables = []
    if wrep:
        for tbl in wrep.get("tables", []):
            if tbl.get("key") == "excerpt":
                excerpt_tables = [tbl]
    return {
        "title": "波形节选",
        "summary": "六组激励、水位刻度与弹窗窗权夹具均通过" if ok and wok else "波形节选未通过（含窗权夹具）",
        "lines": lines or ["（无输出）"],
        "table": {
            "headers": ["项", "结果"],
            "rows": [
                ["主激励", "通过" if ok else "失败"],
                ["水位刻度激励", "通过" if ok else "失败"],
                ["窗权夹具·两档同沿", "通过" if wok else "失败/待跑"],
                ["波形↔对拍对外首字",
                 (f"0x{ext} 一致" if ext and wrep.get("consistency", {}).get("match")
                  else "待跑窗权门禁")],
                ["标记", wave_parse.sim_banner()],
            ],
        },
        "tables": excerpt_tables,
        "ok": ok and wok,
        "log": log,
    }


def run_synth() -> dict:
    ok, log = _run("run_synth.sh")
    status = synth_parse.synth_status()
    # Prefer live log when just ran
    latch_hit = synth_parse.latch_hit(log) if log else status["latch_hit"]
    ok = ok and (not latch_hit) and ("SYNTH_PASS" in log)
    lines = [ln for ln in log.splitlines() if ln.strip()][-12:] or status["lines"]
    return {
        "title": "综合体检",
        "summary": "未发现锁存器痕迹" if ok else "综合体检未通过",
        "lines": lines or ["（无输出）"],
        "table": {
            "headers": ["项", "结果"],
            "rows": [
                ["综合脚本", "通过" if ok else "失败"],
                ["锁存器痕迹", "有" if latch_hit else "无"],
            ],
        },
        "ok": ok,
        "log": log,
    }


def scoreboard_view() -> dict:
    rows = wave_parse.scenario_rows()
    ok = all(r[2] == "过" for r in rows) if rows else False
    banner = wave_parse.sim_banner()
    wrep = window_gate.load_report()
    w_ok = bool(wrep and wrep.get("ok") and wrep.get("consistency", {}).get("match"))
    ext = (wrep or {}).get("external_first_word")
    rows = rows + [[
        "窗权首字",
        f"当拍窗 0x{ext}（与波形节选同一来源，字面一致）" if ext else "窗权报告待跑",
        "过" if w_ok else "待跑",
    ]]
    lines = [
        "对拍内容覆盖顺序灌排、交替读写、空读满写、中途复位、阈值灯位与同拍读写。",
        f"最近仿真标记：{banner}",
        "弹窗收字权威窗按政策锁定：read_showahead=当拍窗（出厂默认 sync_fifo），"
        "read_regout=下一拍窗；两档同一弹出沿的当拍读口字字面相反。",
        (f"波形解释与本页对外首字一致：0x{ext}（EDGE_CANON / sa / req_same 收字沿）。"
         if ext else "跑完波形节选后，这里会显示与波形节选一致的窗权对外首字。"),
    ]
    return {
        "title": "读写对拍",
        "summary": "激励与期望队列对齐，且窗权首字与波形页一致" if ok and w_ok
        else "尚未全部通过对拍（请先跑波形节选/窗权夹具）",
        "lines": lines,
        "table": {"headers": ["序号", "用例", "状态"], "rows": rows},
        "ok": ok and w_ok,
    }


def window_view() -> dict:
    """Policy-aware pop-window authority view driven by window_report.json."""
    rep = window_gate.load_report()
    if not rep:
        return {
            "title": "弹窗窗权",
            "summary": "窗权报告尚未生成：请先跑「波形节选」或本页「跑窗权夹具」",
            "lines": [
                "两档纪律：read_showahead=当拍窗（弹出请求当拍读口即队首）；"
                "read_regout=下一拍窗（等弹出沿后稳定值才收字）。",
                "夹具在同一弹出沿对照两档当拍读口字，并核验错窗失败、权威翻面换窗、"
                "甲乙队列隔离与沿前后灯位。",
            ],
            "table": {"headers": ["项", "结果"], "rows": [["窗权门禁", "待跑"]]},
            "tables": [],
            "ok": False,
        }
    ext = rep.get("external_first_word", "??")
    opp = rep.get("literal_opposite", {})
    cons = rep.get("consistency", {})
    lines = list(rep.get("lines", []))
    lines.append(
        f"对外首字 0x{ext} 由 window_report.json 单一来源供给波形节选页与读写对拍页；"
        f"权威窗={cons.get('window_authority')}，收字沿={cons.get('receive_edge', '')}。"
    )
    return {
        "title": "弹窗窗权",
        "summary": (
            f"同一弹出沿两档当拍读口字字面相反（showahead=0x{opp.get('sa_same')}，"
            f"regout=0x{opp.get('ro_same')}，异或=0x{opp.get('xor')}）；"
            f"出厂默认权威=当拍窗，对外首字 0x{ext}；{len(rep.get('checks', []))} 项门禁全过"
            if rep.get("ok") else "窗权门禁存在未过项，见门禁表"
        ),
        "lines": lines,
        "table": {
            "headers": ["门禁", "结果", "核对说明"],
            "rows": [[c["name"], "过" if c["ok"] else "否", c["detail"]]
                     for c in rep.get("checks", [])],
        },
        "tables": rep.get("tables", []),
        "ok": bool(rep.get("ok")),
    }


def run_window() -> dict:
    ok, log = _run("run_window.sh")
    view = window_view()
    if not ok:
        view["ok"] = False
        tail = [ln for ln in log.splitlines() if ln.strip()][-12:]
        view["lines"] = (view.get("lines") or []) + ["--- run_window.sh 输出尾部 ---"] + tail
        view["summary"] = "窗权夹具或门禁运行失败，请查看 data/runs/pop_window.log"
    return view


def flags_view() -> dict:
    ok = level_table.marks_ok()
    return {
        "title": "满空灯位",
        "summary": "满/空/将满/将空与水位自洽" if ok else "灯位尚未由仿真确认",
        "lines": [
            "满灯：水位到顶时应亮，不能再写入。",
            "空灯：水位归零时应亮，不能再读出。",
            "将满/将空：按阈值点亮，主激励与刻度激励都会走一遍。",
        ],
        "table": {
            "headers": ["灯位", "含义"],
            "rows": [
                ["满", "不能再写入"],
                ["空", "不能再读出"],
                ["将满", "水位高于或等于阈值"],
                ["将空", "水位低于或等于阈值"],
            ],
        },
        "ok": ok,
    }


def level_view() -> dict:
    rows = level_table.truth_rows()
    ok = level_table.marks_ok() and bool(rows)
    return {
        "title": "水位刻度",
        "summary": f"对照表共 {len(rows)} 档水位" if rows else "缺少水位对照表",
        "lines": [
            "刻度从空到满逐档列出空灯、将空、将满、满灯的期望。",
            "跑完波形节选后，刻度激励会核对这些期望。",
        ],
        "table": {
            "headers": ["水位", "空", "将空", "将满", "满"],
            "rows": rows,
        },
        "ok": ok,
    }


def catalog_view() -> dict:
    rtl = sorted((ROOT / "rtl").glob("*.v"))
    hdr = sorted((ROOT / "rtl").glob("*.vh"))
    tb = sorted((ROOT / "tb").glob("*.v"))
    rows = (
        [[p.name, "器件"] for p in rtl]
        + [[p.name, "参数头"] for p in hdr]
        + [[p.name, "激励"] for p in tb]
    )
    return {
        "title": "器件一览",
        "summary": f"共 {len(rtl)} 个器件、{len(hdr)} 个参数头、{len(tb)} 套激励",
        "lines": [f"{name}（{kind}）" for name, kind in rows],
        "table": {"headers": ["文件", "类别"], "rows": rows},
        "ok": len(rtl) >= 4 and len(tb) >= 2,
    }


def contrast_view() -> dict:
    return {
        "title": "对照说明",
        "summary": "仿真过不等于综合过；两边都要绿才算多项总评完成",
        "lines": [
            "只跑波形、不跑综合：锁存器问题不会暴露。",
            "只跑综合、不跑波形：读写对拍与满空灯位无法核。",
            "多项总评要求：波形节选、综合体检、读写对拍、满空灯位同时通过。",
        ],
        "table": {
            "headers": ["只做一半", "后果"],
            "rows": [
                ["只仿真", "可能漏掉锁存器"],
                ["只综合", "可能漏掉功能对拍"],
                ["不看水位刻度", "阈值灯位可能漂"],
            ],
        },
        "ok": True,
    }


def run_suite() -> dict:
    sim = run_simulation()
    syn = run_synth()
    board = scoreboard_view()
    flags = flags_view()
    levels = level_view()
    window = window_view()
    parts: List[str] = [
        f"波形节选：{'过' if sim['ok'] else '否'}",
        f"综合体检：{'过' if syn['ok'] else '否'}",
        f"读写对拍：{'过' if board['ok'] else '否'}",
        f"满空灯位：{'过' if flags['ok'] else '否'}",
        f"水位刻度：{'过' if levels['ok'] else '否'}",
        f"窗权对照：{'过' if window['ok'] else '否'}",
    ]
    ok = bool(sim["ok"] and syn["ok"] and board["ok"] and flags["ok"] and levels["ok"] and window["ok"])
    return {
        "title": "合取总评",
        "summary": "全部通过" if ok else "未全部通过",
        "lines": parts,
        "report": "多项总评报告\n" + "\n".join(parts) + ("\n总评：通过" if ok else "\n总评：未通过"),
        "table": {
            "headers": ["门禁", "结果"],
            "rows": [[a.split("：")[0], a.split("：")[1]] for a in parts],
        },
        "ok": ok,
    }
