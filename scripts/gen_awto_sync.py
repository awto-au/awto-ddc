#!/usr/bin/env python3
"""Generate the #139 C tables: sync log (fw/awto/sync.tsv) and selector port signals (fw/awto/portsig.tsv).

usage: gen_awto_sync.py [--check]
  Rewrites the blocks between `GENERATED-BEGIN <name>` / `GENERATED-END <name>` markers in:
    fw/log/sync.c             awto_sync_rows: event filter / row lookup (id, arg) -> row
    RL6449_Project.h          awto_port_cnt: AWTO_PS_N + the edge counters the input monitor keeps for `cnt` signals
    fw/osd/con_text.c         awto_card_off: byte offset of every tAwtoCardS text (#443: no scan from the start per lookup)
  Writes fw/osd/console_txt.c whole: per-row format + text, colour class, name rows (each table with its reader, awto-sdcc#39:
    same bank) and one row per port signal (source, columns, labels).
  The sync.tsv texts are also read by the host decoder (scripts/sync_log.py in awto-ddc main).
  Texts may hold {NAME} / {NAME/DIV}: the integer #define in RL6449_Project.h (resolve(); dev.py build copies the resolved tsv for the host).
  --check: exit 1 when any block is out of date.
  Line width (every run): each row's worst-case console line (longest name / value at every %, port prefix, time column)
    must fit 2 rows of the main-page log (AWTO_LOG_W_MAIN cells, continuation at AWTO_LOG_TXT0: fw/osd/console.h); exit 1 if not.
Log: tmp/logs/gen_awto_sync.log
"""
import argparse
import re
import sys
from pathlib import Path

import sync_classes
from _log import log_line as _log_line
from _repo import repo_root

ROOT = repo_root()
TSV = ROOT / "fw/awto/sync.tsv"
LOG = ROOT / "tmp/logs/gen_awto_sync.log"
FMTS = {"-": 0, "vport": 1, "res": 2, "mhz1": 3, "hz1": 4, "hz3": 5, "mhz3": 6, "dp": 7, "src": 8, "harg": 9, "pc": 10, "ms": 11, "n": 12, "x": 13, "htime": 14, "sms": 15, "wdt": 16, "sys": 17, "sysreq": 18, "ms2": 19, "pby": 20, "sname": 21, "nvw": 22, "mon": 23, "cec": 24, "note": 25, "pms": 26, "psrc": 27, "rms": 28, "lim": 29, "dly": 30, "sdone": 31, "slink": 32, "visit": 33, "pass": 34, "pins": 35, "msn": 36, "id": 37, "ms3": 38, "ms4": 39, "dplt": 40}
PORT_FLAG = 0x80                                     # fmt bit7: "Dn " prefix from arg


def log(s):
    _log_line(s, LOG)


def parse_fmt(f: str) -> int:
    if f == "port":
        return PORT_FLAG
    if f.startswith("port"):
        return PORT_FLAG | FMTS[f[4:]]
    return FMTS[f]


HEADER = ROOT / "fw/sdk/Project/Header/RL6449_Project.h"
TOKEN = re.compile(r"\{([A-Za-z0-9_]+)(?:/(\d+))?\}")


def define_value(name: str, header: Path = HEADER) -> int:
    m = re.search(rf"^#define\s+{re.escape(name)}\s+\(?(0x[0-9A-Fa-f]+|\d+)", header.read_text(), re.MULTILINE)
    if not m:
        raise SystemExit(f"sync.tsv: {{{name}}} is not an integer #define in {header.name}")
    return int(m.group(1), 0)


def resolve(text: str, header: Path = HEADER) -> str:
    """{NAME} / {NAME/DIV} in a text -> the integer #define of NAME (/ DIV) in the project header: a number the firmware
    knows is never typed into a log text."""
    return TOKEN.sub(lambda m: str(define_value(m.group(1), header) // int(m.group(2) or 1)), text)


def rows(path: Path = TSV, classes: dict | None = None):
    classes = classes or sync_classes.load()
    out = []
    for ln in path.read_text().splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        i, a, f, t, *c = ln.split("\t")
        assert len(c) <= 1, f"sync.tsv {i} {a}: more than 5 columns"
        out.append({"id": int(i, 16), "arg": 0xFF if a == "*" else int(a, 16), "a": a, "f": f, "fmt": parse_fmt(f), "text": resolve(t),
                        "cls": sync_classes.check(c[0] if c else "", classes)})
    out = [x for x in out if x["id"] not in NAME_IDS] + [x for x in out if x["id"] in NAME_IDS]   # logged rows first, names after
    n = logged(out)
    assert all(x["cls"] == sync_classes.DEFAULT for x in out[n:]), "name table rows (15..1B) are never logged: no colour class"
    assert n < ROW_MAX and len(out) - n < 255, "logged rows are a WORD index (0 = no row, cap ROW_MAX); name rows a byte index (cap 254)"
    for t in out:                                    # one value per line; ms2 / msn have two
        n, two = t["text"].count("%"), (t["fmt"] & 0x7F) in (FMTS["ms2"], FMTS["msn"])
        assert (n == 2) if two else (n <= 1), f"{t['id']:02X} {t['arg']:02X}: {n} % marks"
    return out


ROW_MAX = 1023                                       # tAwtoSyncIdRow holds row + 1 as a WORD; text offsets are WORDs too


def logged(r) -> int:
    """rows the ring logs (AWTO_SYNC_ROWS); the name-table rows follow them, indexed from there (tAwtoSyncNameRow)"""
    return sum(x["id"] not in NAME_IDS for x in r)


def arr(name, vals, per=16, typ="BYTE", static=True):
    body = ",\n    ".join(", ".join(vals[i:i + per]) for i in range(0, len(vals), per))
    return f"{'static ' if static else ''}const __code {typ} {name}[{len(vals)}] = {{\n    {body}}};"


TXT_BANK = 11                                        # 27 KB free there (bank 8: 660 B; bank 13 holds the debug-message block)


def rows_block(r):
    n = logged(r)
    r = r[:n]
    ids = [x["id"] for x in r]
    assert all(ids.index(i) + ids.count(i) == len(ids) - ids[::-1].index(i) for i in set(ids)), "rows of one id must be adjacent"
    first = [0] * 256                                 # #162 step 3: row + 1 of the id's first row, so a lookup scans only that id
    for k, i in enumerate(ids):
        if first[i] == 0:
            first[i] = k + 1
    pl = f"#pragma place group(sync_{TXT_BANK})"       # tables + reader in one bank (bank 8 is full; movc reads the running bank)
    return "\n".join([
        f"#define AWTO_SYNC_ROWS {n}",
        pl, arr("tAwtoSyncRowId", [f"0x{x['id']:02X}" for x in r]),
        pl, arr("tAwtoSyncRowArg", [f"0x{x['arg']:02X}" for x in r]),
        pl, arr("tAwtoSyncIdRow", [str(v) for v in first], 16, "WORD"),
        pl,
        "WORD AwtoSyncRow(BYTE ucId, BYTE ucArg)           // row + 1 of the first match (arg 0xFF = any), 0 = not logged",
        "{",
        "    WORD usI = tAwtoSyncIdRow[ucId];",
        "",
        "    if(usI == 0)",
        "    {",
        "        return 0;",
        "    }",
        "    for(usI--; (usI < AWTO_SYNC_ROWS) && (tAwtoSyncRowId[usI] == ucId); usI++)",
        "    {",
        "        if((tAwtoSyncRowArg[usI] == 0xFF) || (tAwtoSyncRowArg[usI] == ucArg))",
        "        {",
        "            return usI + 1;",
        "        }",
        "    }",
        "    return 0;",
        "}"])


NAME_IDS = range(0x15, 0x1C)                         # #162 step 3 name tables (state, who / why, request, outcome, separators,
                                                     # s3b: 1A mode text per state, 1B panel requester)
NAME_ARGS = 64                                       # args per name table: direct row index, no row scan per name (console draws in PS)


def names_block(r):
    tab = [0] * (len(NAME_IDS) * NAME_ARGS)
    n = logged(r)
    for k, x in enumerate(r):
        if x["id"] in NAME_IDS:
            assert x["arg"] < NAME_ARGS, f"name table {x['id']:02X}: arg {x['arg']:02X} >= {NAME_ARGS}"
            tab[(x["id"] - NAME_IDS.start) * NAME_ARGS + x["arg"]] = k - n + 1    # + AWTO_SYNC_NAME_ROW0 - 1 = text row
    return "\n".join([
        f"#define AWTO_SYNC_NAME_FIRST 0x{NAME_IDS.start:02X}",
        f"#define AWTO_SYNC_NAME_ROW0 {n}                 // text row of name row 0 (= the logged rows)",
        f"#define AWTO_SYNC_NAME_IDS {len(NAME_IDS)}",
        f"#define AWTO_SYNC_NAME_ARGS {NAME_ARGS}",
        arr("tAwtoSyncNameRow", [str(v) for v in tab], 32),
        "",
        "// #162 step 3: a name from a sync.tsv table row (id 15..18): the row text, or the code in hex when there is no row",
        "void AwtoSyncName(BYTE ucId, BYTE ucArg)    // no locals: XDATA is full (#162 step 3)",
        "{",
        "    if(((BYTE)(ucId - AWTO_SYNC_NAME_FIRST) < AWTO_SYNC_NAME_IDS) && (ucArg < AWTO_SYNC_NAME_ARGS) &&",
        "       (tAwtoSyncNameRow[(WORD)(ucId - AWTO_SYNC_NAME_FIRST) * AWTO_SYNC_NAME_ARGS + ucArg] != 0))",
        "    {",
        "        AwtoSyncTxt(AWTO_SYNC_NAME_ROW0 - 1 + tAwtoSyncNameRow[(WORD)(ucId - AWTO_SYNC_NAME_FIRST) * AWTO_SYNC_NAME_ARGS + ucArg], 0);",
        "        return;",
        "    }",
        "    AwtoPutHex2(ucArg);",
        "}"])




def cls_block(r, classes):
    """per logged row the console text style (macro name from sync_classes.tsv), read by AwtoSyncClsOf in the text bank"""
    n = logged(r)
    pl = f"#pragma place group(sync_{TXT_BANK})"
    return "\n".join([
        pl, arr("tAwtoSyncCls", [classes[x["cls"]]["style"] for x in r[:n]]),
        pl,
        "BYTE AwtoSyncClsOf(WORD usRow)             // console text style of a logged row (colour class, sync_classes.tsv)",
        "{",
        "    return tAwtoSyncCls[usRow];",
        "}"])


def text_block(r, classes=None):
    classes = classes or sync_classes.load()
    blob = ""
    for x in r:
        blob += x["text"].replace('"', '\\"').replace("%", '\\x01" "') + '\\0" "'   # literal splits end the escapes
    real, pos = [], 0                                # offsets in bytes: \x01 and \0 are one byte each
    for x in r:
        real.append(pos)
        pos += len(x["text"]) + 1
    assert pos < 65536
    return "\n".join([
        f"#pragma place group(console_{TXT_BANK})                  // text tables + reader: one bank, off the full bank 8 (movc reads the running bank)",
        arr("tAwtoSyncFmt", [f"0x{x['fmt']:02X}" for x in r]),
        f"#pragma place group(console_{TXT_BANK})",
        f'static const __code char tAwtoSyncTxtS[] = "{blob}";',
        f"#pragma place group(console_{TXT_BANK})",
        f"static const __code WORD tAwtoSyncTxtOff[{len(r)}] = {{" + ", ".join(str(o) for o in real) + "};",
        f"#pragma place group(console_{TXT_BANK})",
        "BYTE AwtoSyncTxt(WORD usRow, BYTE ucPart)   // text after ucPart (0..2) value marks, 0xFF = none; returns the fmt",
        "{                                                  // usRow: logged row, or AWTO_SYNC_NAME_ROW0 + name row",
        "    const __code char *pc = &tAwtoSyncTxtS[tAwtoSyncTxtOff[usRow]];",
        "",
        "    if(ucPart == 0xFF)",
        "    {",
        "        return tAwtoSyncFmt[usRow];",
        "    }",
        "    if(ucPart != 0)                             // at most two marks (ms2); ucPart is not written (no XDATA copy)",
        "    {",
        "        while((*pc != 0) && (*pc != 1))",
        "        {",
        "            pc++;",
        "        }",
        "        if(*pc == 0)",
        "        {",
        "            return tAwtoSyncFmt[usRow];",
        "        }",
        "        pc++;",
        "        if(ucPart == 2)",
        "        {",
        "            while((*pc != 0) && (*pc != 1))",
        "            {",
        "                pc++;",
        "            }",
        "            if(*pc == 0)",
        "            {",
        "                return tAwtoSyncFmt[usRow];",
        "            }",
        "            pc++;",
        "        }",
        "    }",
        "    while((*pc != 0) && (*pc != 1))             // AwtoPutChar inlined: no call, so the packer keeps the table in this bank",
        "    {",
        "        if(s_bAwtoSkip != 0)",
        "        {",
        "            if(--s_ucLogI == 0)                 // second pass of a wrapped console line: dropped",
        "            {",
        "                s_bAwtoSkip = 0;",
        "            }",
        "        }",
        "        else if(d_s_ucAwtoLen < s_ucAwtoCols)",
        "        {",
        "            s_pcAwtoRow[d_s_ucAwtoLen++] = *pc;",
        "        }",
        "        else if(s_bAwtoWrap != 0)",
        "        {",
        "            s_bAwtoOver = 1;                    // main-page log: the line takes two rows (AwtoConWrapLine)",
        "        }",
        "        pc++;",
        "    }",
        "    return tAwtoSyncFmt[usRow];",
        "}",
        cls_block(r, classes),
        names_block(r)])


PS_TSV = ROOT / "fw/awto/portsig.tsv"
IN_TSV = ROOT / "fw/awto/inputs.tsv"
PS_SRC = {"in": 0, "cnt": 1, "xreg": 2, "cable": 3, "ddc": 4, "tmds": 5}
PS_COL0 = 3                                          # signal line: first field column (under the port name)
PS_W = {"cnt": 5}                                    # value width: "255/s"; bit signals one char (+ / -)


def port_sigs(path: Path = PS_TSV):
    names = [ln.split("\t")[0] for ln in IN_TSV.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    out, col, cnts = [], {}, []
    for ln in path.read_text().splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        p, lab, src, a, b, _desc = ln.split("\t")
        assert len(lab) <= 5 and p in ("D1", "D2", "D3"), ln
        pi = int(p[1]) - 1
        if src in ("in", "cnt"):
            ia = names.index(a)
            if src == "cnt":
                cnts.append(ia)
                ia = len(cnts) - 1                    # counter number
        else:
            ia = int(a, 0)
        c = col.get(pi, PS_COL0)
        sep = 1 if src in PS_W else 0                 # "p17 12/s", but "hpd+"
        out.append({"port": pi, "label": lab, "src": PS_SRC[src], "a": ia, "b": int(b, 0), "lcol": c, "col": c + len(lab) + sep})
        col[pi] = c + len(lab) + sep + PS_W.get(src, 1) + 1
    assert max(col.values()) <= 46, "signal line wider than the selector (AWTO_SRC_COLS)"
    return out, cnts


def ps_block(s):
    lbl = "".join(x["label"] + '\\0" "' for x in s)            # literal split: "\0" before a digit would be an octal escape
    offs, pos = [], 0
    for x in s:
        offs.append(pos)
        pos += len(x["label"]) + 1
    return "\n".join([
        arr("tAwtoPsPort", [str(x["port"]) for x in s], static=False),
        arr("tAwtoPsSrc", [str(x["src"]) for x in s], static=False),
        f"const __code WORD tAwtoPsA[{len(s)}] = {{" + ", ".join(f"0x{x['a']:04X}" for x in s) + "};",
        arr("tAwtoPsB", [f"0x{x['b']:02X}" for x in s], static=False),
        arr("tAwtoPsCol", [str(x["col"]) for x in s], static=False),
        arr("tAwtoPsLblCol", [str(x["lcol"]) for x in s], static=False),
        f'static const __code char tAwtoPsLblS[] = "{lbl}";',
        arr("tAwtoPsLblOff", [str(o) for o in offs]),
        "void AwtoPsLbl(BYTE ucRow)                  // signal label (one table + its reader, awto-sdcc#39)",
        "{",
        "    const __code char *pc = &tAwtoPsLblS[tAwtoPsLblOff[ucRow]];",
        "",
        "    while(*pc != 0)",
        "    {",
        "        AwtoPutChar(*pc++);",
        "    }",
        "}"])


def card_off_block() -> str:
    """tAwtoCardOff: offset of each tAwtoCardS text; an #if group's bytes count only when it is built (AWTO_CTO_Cn)"""
    t = CARDS.read_text()
    body = t[t.index("tAwtoCardS[] ="):]
    body = body[body.index("\n") + 1:body.index(";")]
    segs, cond = [], None                            # (condition or None, raw bytes of the segment)
    for ln in body.splitlines():
        w = ln.strip()
        if w.startswith("#if"):
            if cond is not None:
                raise SystemExit("tAwtoCardS: nested #if")
            cond = w
            segs.append((cond, ""))
        elif w.startswith("#endif"):
            cond = None
            segs.append((None, ""))
        elif w.startswith("#"):
            raise SystemExit(f"tAwtoCardS: only #if / #endif groups: {w}")
        else:
            raw = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', ln)).encode().decode("unicode_escape")
            if not segs:
                segs.append((None, ""))
            segs[-1] = (segs[-1][0], segs[-1][1] + raw)
    L = ["// " + "Generated by scripts/gen_awto_sync.py from tAwtoCardS: do not edit, rerun the script."]
    ents, base, up, groups = [], 0, "", 0             # up: " + AWTO_CTO_Sn" = bytes of the #if groups before
    for c, raw in segs:
        if not raw:
            continue
        if not raw.endswith("\0"):
            raise SystemExit("tAwtoCardS: an #if group must hold whole texts (each ending \\0)")
        texts = raw.split("\0")[:-1]
        if c is not None:
            m = f"AWTO_CTO_C{groups}"
            L += [c, f"#define {m:<20}{len(raw)}", "#else", f"#define {m:<20}0", "#endif"]
        o = 0
        for x in texts:
            ents.append((c, f"{base + o}{up}"))
            o += len(x) + 1
        if c is None:
            base += o
        else:
            groups += 1
            s = f"AWTO_CTO_S{groups}"
            L.append(f"#define {s:<20}({' + '.join(f'AWTO_CTO_C{k}' for k in range(groups))})")
            up = f" + {s}"
    L.append("static const __code WORD tAwtoCardOff[] = {")
    run = []
    for c, e in ents + [("end", "")]:
        if c is None:
            run.append(e)
            continue
        L += [f"    {', '.join(run[k:k + 10])}," for k in range(0, len(run), 10)]
        run = []
        if c != "end":
            L += [c, f"    {e},", "#endif"]
    L.append("};")
    L.append(f"static_assert(sizeof(tAwtoCardS) == {base + 1}{up});      // the table above matches the texts")
    return "\n".join(L)


def cnt_block(cnts, n_sigs):
    L = [f"#define AWTO_PS_N                                               {n_sigs}       // selector signal rows (fw/awto/portsig.tsv)",
         f"#define AWTO_PS_CNT_N                                           {len(cnts)}       // inputs whose rising edges are counted (fw/awto/portsig.tsv cnt rows)"]
    body = " ".join(f"if(i == {ix}) {{ g_pucAwtoInCnt[{k}]++; }}" for k, ix in enumerate(cnts))
    L.append(f"#define AWTO_PS_COUNT(i, v)                                     {{ if((v) != 0) {{ {body} }} }}")
    return "\n".join(L)


# ---- console line width (Dan 2026-11-12: no line clipped): worst case per row vs the console log row ---------------------
CONH = ROOT / "fw/osd/console.h"                     # console layout + AWTO_CT_* text ids
CARDS = ROOT / "fw/osd/con_text.c"                   # tAwtoCardS
CONSOLE_TXT = ROOT / "fw/osd/console_txt.c"          # this script owns it whole
GLOBAL_H = ROOT / "fw/sdk/Kernel/Common/Global.h"
DEF_RE = re.compile(r"^#define[ \t]+(\w+)[ \t]+([^/\n]+?)[ \t]*(?://.*)?$", re.MULTILINE)
DW = 10                                              # digits of a 32-bit ring value (every value field is a DWORD)


def c_int(name: str, path: Path) -> int:
    """integer value of a #define in path (a plain expression of other #defines there)"""
    defs = dict(DEF_RE.findall(path.read_text()))

    def ev(n, depth=0):
        if n not in defs or depth > 8:
            raise SystemExit(f"{n}: no integer #define in {path.name}")
        e = re.sub(r"\b(0x[0-9A-Fa-f]+|\d+)U?L?\b", lambda m: str(int(m.group(1), 0)), defs[n])
        e = re.sub(r"\b[A-Za-z_]\w*\b", lambda m: str(ev(m.group(0), depth + 1)), e)
        if not re.fullmatch(r"[\d\s()+\-*/]+", e):
            raise SystemExit(f"{n} = {defs[n]}: not a plain integer expression")
        return int(eval(e.replace("/", "//")))
    return ev(name)


def card(name: str) -> str:
    """text AWTO_CT_<name> of tAwtoCardS (port names, units, DP rates the formats print)"""
    t = CARDS.read_text()
    lit = t[t.index("tAwtoCardS[] ="):]
    parts = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', lit[:lit.index(";")])).split("\\0")
    base, _, k = name.partition("+")
    return parts[c_int("AWTO_CT_" + base, CONH) + int(k or 0)]


def names(r: list, ident: int) -> list:
    return [x["text"] for x in r if x["id"] == ident] + ["FF"]      # an arg without a row prints in hex


def sep(r: list, k: int) -> list:
    return [next(x["text"] for x in r if x["id"] == AWTO_SEP and x["arg"] == k)]


AWTO_SEP = 0x19


def pass_stage_names() -> list:
    """stage names of the pass fmt (RL6449_Project.h AWTO_PSTG_NAMES; the fmt prints the line words itself)"""
    import sync_log
    names, w0 = sync_log.pass_names(HEADER)
    return [n for n in names[:w0] if n]


def value_segs(f: str, r: list, port: list) -> list:
    """segments (each a list of alternative strings) a fmt prints at its %: AwtoSyncLine, every value at its widest"""
    def num(n):
        return ["9" * n]
    hz, mhz = "Hz", "MHz"                         # log lines: unit right after the number (Dan 2026-11-13)
    return {
        "-": [], "vport": [["auto", *port]], "res": [num(5), ["x"], num(5)],
        "mhz1": [num(DW - 1), ["."], num(1), [mhz]], "hz1": [num(DW - 1), ["."], num(1), [hz]],
        "hz3": [num(DW - 3), ["."], num(3), [hz]], "mhz3": [num(DW - 3), ["."], num(3), [mhz]],
        "dp": [[card("RBR"), card("RBR+1"), card("RBR+2"), card("HBR3"), "FF"], [" x"], num(3)],
        "src": [["HDMI", "DP", "DVI", "9" * DW]], "harg": [num(2)],
        "pms": [port, [", "], num(5), ["ms"]], "psrc": [port, [" "], ["HDMI", "DP", "DVI", "999"]],
        "rms": [["FFFF "], num(5), ["ms"]], "dly": [num(2), [":"], num(4), [" took "], num(5), [" us +15 more"]], "lim": [num(5), [" of "], num(5), [" px"]],
        "sdone": [port, [" "], ["DVI", "HDMI 1.4 (1:10)", "HDMI 2.0 (1:40)", "DP"], [", "], ["first try", "after 3+ retries"], [": "],
                  ["PHY 254ms (3+ set-ups)", "link trained 254ms (3+ trainings)"], [", scan ok "], ["+4094+ms"], [", timing "], ["+4094+ms"], [", ACTIVE "], num(5), ["ms"]],
        "visit": [["reached ", "left "], port, [": predetect off, cable detected", " after 99999ms: predetect seen, 255+ edges, dwell re-armed", " after 99999ms: port disabled, skipped"]],
        "ms3": [["255+/255+/255+"]], "ms4": [["255+/255+/255+/255+"]],
        "pins": [port, [" high, "], port, [" high, "], port, [" high"]],
        "pass": [["slow pass stage "], pass_stage_names(), [" took 99999ms in "], names(r, 0x15), [" (#127)"]],
        "dplt": [["HBR3 x4 failed at EQ, lanes CR 4/4 EQ 4/4 lock 4/4 not aligned"]],
        "slink": [port, [" "], ["HDMI 2.0 (1:40): no scrambled data, SCDC 20h as the source left it: ratio bit 0 scrambling bit 0, errors 255+/255+/255+, 255ms after ACTIVE",
                               "DP HBR3 x4: lanes CR 4/4, EQ 4/4, symbol lock 4/4, 255ms after ACTIVE"]],
        "pc": [["STALL TEST, PC ", "STALL, PC "], ["FF", "C"], [":"], num(4)],
        "ms": [num(DW), ["ms"]], "n": [num(DW)], "x": [num(6)], "id": [["FFFFFFFF"]],
        "htime": [["2106-02-07T06:28:15+31:45"]], "sms": [["-", "+"], num(DW), ["ms"]],
        "wdt": [["warning "], num(5), ["ms, reset "], num(5), ["ms"]],
        "sys": [sep(r, 6), names(r, 0x15), sep(r, 7), num(len(str(c_int("AWTO_SYS_MS_MAX", HEADER)))), sep(r, 8), names(r, 0x15),
                sep(r, 9), names(r, 0x16), ["", sep(r, 5)[0]], ["", *names(r, 0x1A)]],
        "sysreq": [names(r, 0x17), sep(r, 4), names(r, 0x16), sep(r, 2), names(r, 0x18), [")"]],
        "pby": [names(r, 0x1B)],
        "sname": [names(r, 0x15)],
        "cec": [["tx result:no ack (header)", "block off", "hook:User Control (no action)", "rx F>? Give Device Power Status FF FF +",
                 "tx F>0 Report Physical Address FF FF +"]],
        "note": [["x" * c_int("AWTO_NOTE_CHARS", HEADER), "text overwritten"]],
        "mon": [list(MON_WORST.values())],
        "nvw": [["nothing changed, no flash write (", "wrote "], ["511+", "1023+"], ["ms)", "B"],
                ["", " (system data, OSD data, colour, panel time, awto settings)"], [" in "], ["63+"], [" programs, "],
                ["3+"], [" erases, "], ["511+"], ["ms"]],
    }[f]


def segments(x: dict, r: list, port: list) -> list:
    """a row's console line as segments: leading space + time column, port prefix, text with each % expanded"""
    f = x["f"].removeprefix("port")
    seg = [[" +99999 ms "]] + ([[p + " " for p in port]] if x["f"].startswith("port") else [])
    parts = x["text"].split("%")
    for k, p in enumerate(parts):
        seg.append([p])
        if k + 1 < len(parts):
            seg += [num5ms()] if f == "ms2" or (f == "msn" and k == 0) else [["99999"]] if f == "msn" else value_segs(f, r, port)
    return seg


def num5ms():
    return ["99999 ms"]                             # ms2: two 16-bit ms values


def seg_len(seg: list) -> tuple:
    """(longest length, longest run without a space) over every choice of alternatives (upper bounds)"""
    n = run = best = 0
    for alts in seg:
        n += max(len(a) for a in alts)
        nxt = 0
        for a in alts:
            if " " in a:
                best = max(best, run + a.index(" "), max(len(w) for w in a.split(" ")))
                nxt = max(nxt, len(a) - a.rindex(" ") - 1)
            else:
                nxt = max(nxt, run + len(a))
        run = nxt
        best = max(best, run)
    return n, best


def console_rows(n: int, word: int, w: int, txt0: int) -> int:
    """rows a line of n cells takes: AwtoConWrapLine breaks at the last space before the edge (a run of at most word - 1
    cells moves down), the continuation starts at txt0 (under the text); 3 = does not fit in two"""
    if n <= w:
        return 1
    return 2 if txt0 + n - (w - word) - 1 <= w else 3


# fmt mon worst case per row (console AwtoPutMon); a heartbeat's rows share one line (MON_BEAT, ", " between)
MON_WORST = {1: "ADC A3 DP HPD out (pin 97) FF -> FF", 3: "loop 65535/s, longest watchdog gap 6553.5 ms",
             5: "CPU busy 255 %, worst pass 255.937 ms, headroom 4095/s", 4: "up 4660 h 59 min 59 s, stack FF", 2: "IOSC trim 4294967295",
             6: "cache miss 6553.5 % of 65535 k reads/s"}
MON_BEAT = (3, 5, 6, 4, 2)                           # fw/diag/monitor.c push order on the beat (6 = cache, #422)


def line_check(r: list, wraps: bool = False) -> int:
    """every row's worst-case line in at most 2 rows of the main-page log; the host time line + its fw tail in one row
    (AwtoConLogTail moves cells, no wrap there). Returns the number of failures; widths read from the firmware."""
    w, txt0 = c_int("AWTO_LOG_W_MAIN", CONH), c_int("AWTO_LOG_TXT0", CONH)
    dmax = max(int(n) for n in re.findall(r"^#define\s+_D(\d)_INPUT_PORT\b", GLOBAL_H.read_text(), re.MULTILINE))
    port = [card("DP"), card("HDMI") + str(dmax), card("PORT") + str(dmax)]
    bad, rep = 0, []
    for x in r:
        if x["id"] in NAME_IDS:
            continue
        n, word = seg_len(segments(x, r, port))
        k = console_rows(n, word, w, txt0)
        rep.append((n, k, x))
        if k > 2:
            bad += 1
            log(f"LINE TOO LONG {x['id']:02X} {x['a']}: worst case {n} cells, more than 2 rows of {w}: {x['text']}")
    mon = next(x for x in r if x["f"] == "mon")
    n = txt0 + len(mon["text"].replace("%", "")) + len(", ".join(MON_WORST[k] for k in MON_BEAT))
    if console_rows(n, max(len(w_) for k in MON_BEAT for w_ in MON_WORST[k].split()), w, txt0) > 2:
        bad += 1
        log(f"LINE TOO LONG {mon['id']:02X} heartbeat (joined rows {MON_BEAT}): worst case {n} cells, more than 2 rows of {w}")
    host = next(x for x in r if x["id"] == 0xD7)
    for fw in (x for x in r if x["id"] == 0xD8):
        n = seg_len(segments(host, r, port))[0] + 1 + seg_len(segments(fw, r, port)[1:])[0]
        if n > w:
            bad += 1
            log(f"LINE TOO LONG D7 + D8 {fw['a']} (one row, AwtoConLogTail): worst case {n} cells > {w}")
    rep.sort(key=lambda t: -t[0])
    if wraps:                                     # --wraps: list the rows that wrap to two console rows
        for n, k, x in rep:
            if k == 2:
                log(f"WRAP {x['id']:02X} {x['a']} worst case {n} cells: {x['text']}")
    log(f"console log row {w} cells, text at {txt0}: {sum(k == 1 for _, k, _ in rep)} rows fit one row, "
        f"{sum(k == 2 for _, k, _ in rep)} wrap to two, {bad} fail; widest: " +
        ", ".join(f"{x['id']:02X} {x['a']} {n}" for n, _, x in rep[:8]))
    return bad


def txt_file(r: list, s: list) -> str:
    """fw/osd/console_txt.c, whole: selector port signals + sync log texts, each table with its reader"""
    return "\n".join([
        "// Generated by scripts/gen_awto_sync.py from fw/awto/sync.tsv, sync_classes.tsv and portsig.tsv: do not edit, rerun the script.",
        "// Each table with its one reader: a table read by movc sits in its reader's bank (awto-sdcc#39).",
        '#include "UserCommonInclude.h"',
        '#include "console.h"',
        "",
        "#if(_OSD_TYPE == _REALTEK_2014_OSD)",
        ps_block(s), "", text_block(r), "",
        "#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)", ""])


def patch(path: Path, name: str, block: str):
    b, e = f"GENERATED-BEGIN {name}", f"GENERATED-END {name}"
    t = path.read_text()
    a = t.index("\n", t.index(b)) + 1
    z = t.rindex("\n", 0, t.index(e)) + 1
    return t[:a] + block + "\n" + t[z:], t


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--wraps", action="store_true", help="list the rows whose worst-case line wraps to two console rows")
    a = ap.parse_args()
    r = rows()
    s, cnts = port_sigs()
    stale = 0
    for path, name, blk in ((ROOT / "fw/log/sync.c", "awto_sync_rows", rows_block(r)),
                            (CONSOLE_TXT, None, txt_file(r, s)),
                            (ROOT / "fw/sdk/Project/Header/RL6449_Project.h", "awto_port_cnt", cnt_block(cnts, len(s))),
                            (CARDS, "awto_card_off", card_off_block())):
        new, old = patch(path, name, blk) if name else (blk, path.read_text() if path.is_file() else "")
        if new != old:
            stale += 1
            if not a.check:
                path.write_text(new)
            log(f"{path.name} {name or '(whole file)'}: {'out of date' if a.check else 'rewritten'}")
    log(f"{len(r)} sync rows; {stale} block(s) changed")
    bad = line_check(r, a.wraps)
    return 1 if (a.check and stale) or bad else 0


if __name__ == "__main__":
    sys.exit(main())
