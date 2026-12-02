#!/usr/bin/env python3
"""Flash layout for the banked SDCC build (awto-ddc#12, #44): tracked bank map + compact packing every build.

- `fw/bank_map.tsv` (tracked): `kind name region` per fn / const = the bank decision, kept so an edit does not reshuffle banks.
- build output `tmp/sdcc-port/bank_layout.new.tsv` (frozen as `tmp/fw/<stem>.bank_layout.tsv`): `kind name region offset size`,
  every region packed back to back in the order fixed / consts / module / name; no padding, no holes, no stored offsets.
- region: C = common, address = offset; <n> = bank n, address = n*0x10000 + COMMON + offset
Used by sdcc_bank.py (--layout = the map); fw_build.py pins every chunk with `-a<area>=<addr>` (one area per chunk).
"""
from collections import defaultdict
from pathlib import Path

import chip_mem as CM

BANK_SIZE = CM.BANK_SIZE


class Layout:
    def __init__(self):
        self.rows = {}                      # (kind, name) -> (region, offset, slot); region 'C' or int
        self.areas = {}                     # residual area name -> (offset, reserve), region C
        self.header = {}                    # key -> value string (common, resid_end, ...)

    @classmethod
    def load(cls, path):
        lay = cls()
        p = Path(path)
        if not p.exists():
            return lay
        for ln in p.read_text().splitlines():
            if ln.startswith("#"):
                f = ln[1:].split()
                if len(f) >= 2 and not ln.startswith("# "):
                    lay.header[f[0]] = f[1]
                continue
            f = ln.split("\t")
            if len(f) == 3:                 # tracked bank map: kind name region (offsets are build output)
                f += ["0", "0"]
            if len(f) != 5:
                continue
            kind, name, reg, off, slot = f
            reg = reg if reg == "C" else int(reg)
            if kind == "area":
                lay.areas[name] = (int(off, 0), int(slot, 0))
            else:
                lay.rows[(kind, name)] = (reg, int(off, 0), int(slot, 0))
        return lay

    def check_header(self, common, resid_end, path="layout"):
        """SystemExit if the file's recorded common / resid_end differ from this build's (every slot offset would shift)."""
        for key, want in (("common", common), ("resid_end", resid_end)):
            have = self.header.get(key)
            if key == "resid_end" and have is not None and want < int(have, 0):
                continue                        # a lower resid_end only frees common below the first row: no slot moves (#44)
            if have is not None and int(have, 0) != want:
                raise SystemExit(f"layout: {path} was made with {key}={have}, this build has {key}={hex(want)}; "
                                 f"refusing (slots would shift). Rebuild with the matching args or delete the layout.")

    def text(self):
        out = [f"#{k} {v}" for k, v in sorted(self.header.items())]
        out.append("# kind\tname\tregion\toffset\tslot    (scripts/sdcc_layout.py; region C = common)")
        for n, (off, res) in sorted(self.areas.items(), key=lambda kv: kv[1][0]):
            out.append(f"area\t{n}\tC\t0x{off:04x}\t0x{res:x}")
        rk = lambda kv: (-1 if kv[1][0] == "C" else kv[1][0], kv[1][1])
        for (kind, name), (reg, off, slot) in sorted(self.rows.items(), key=rk):
            out.append(f"{kind}\t{name}\t{reg}\t0x{off:04x}\t{slot}")
        return "\n".join(out) + "\n"

    def map_text(self, sticky=False):
        """The tracked part. Release / compact: region per fn / const only (offsets are build output). Dev (sticky): also
        offset + slot of every row incl. stubs, so an edit keeps the unchanged chunks where they were."""
        out = [f"#{k} {v}" for k, v in sorted(self.header.items())]
        rows = sorted(self.rows.items(), key=lambda kv: (kv[0][0], kv[0][1]))
        if sticky:
            out.append("# kind\tname\tregion\toffset\tslot    (dev layout: scripts/sdcc_layout.py; region C = common, n = bank n)")
            out += [f"{k}\t{n}\t{r[0]}\t0x{r[1]:04x}\t{r[2]}" for (k, n), r in rows]
        else:
            out.append("# kind\tname\tregion    (bank map: scripts/sdcc_layout.py; region C = common, n = bank n)")
            out += [f"{k}\t{n}\t{r[0]}" for (k, n), r in rows if k != "stub"]
        return "\n".join(out) + "\n"

    def save(self, path):
        p = Path(path)
        t = self.text()
        if not p.exists() or p.read_text() != t:
            p.write_text(t)


class Item:
    def __init__(self, kind, name, size, region, module, slot=None):
        self.key, self.size, self.region, self.module = (kind, name), size, region, module
        self.slot = slot if slot is not None else size
        self.is_const = kind == "const"
        self.fixed = False                  # never re-homed to another region


class Region:
    def __init__(self, rid, lo, hi):
        self.rid, self.lo, self.hi = rid, lo, hi
        self.placed = {}                    # key -> (offset, slot)

    def spans(self):
        return sorted((o, o + s) for o, s in self.placed.values())

    def holes(self):
        cur, out = self.lo, []
        for a, b in self.spans():
            if a > cur:
                out.append((cur, a - cur))
            cur = max(cur, b)
        if cur < self.hi:
            out.append((cur, self.hi - cur))
        return out

    def free(self):
        return sum(n for _, n in self.holes())

    def place_at(self, key, off, slot):
        """Keep a previous offset: only when [off, off + slot) lies inside one free hole."""
        if any(o <= off and off + slot <= o + n for o, n in self.holes()):
            self.placed[key] = (off, slot)
            return True
        return False

    def place_probe(self, slot):
        return next((o for o, n in self.holes() if n >= slot), None)

    def place(self, key, slot):
        """Best-fit hole (smallest that fits, lowest offset on ties); returns offset or None."""
        best = None
        for o, n in self.holes():
            if n >= slot and (best is None or n < best[1]):
                best = (o, n)
        if best is None:
            return None
        self.placed[key] = (best[0], slot)
        return best[0]


# Flash-in-video main part (#403): internal fns repacked every build (a sticky bank fragments into slot-sized holes);
# only its #pragma place fns; stub targets (fns other banks call) and consts keep their offsets.
REPACK_MODULES = ("video_flash",)
# Dual writer (#403): module -> (bank, zone bytes from the bank's first banked address 0x2800, bank holds nothing else).
# Order inside the zone: descriptor const, entry fn, the rest by name; repacked every build. scripts/vf_writer.py checks the image.
ZONES = {"vf_writer_a": (14, 0x1800, True), "vf_writer_b": (13, 0x1800, False)}
ZONE_FIRST = ("_tcVfwDesc", "_AwtoVfw")         # name prefixes, in zone order
# Chunks that must share one 4 KB flash sector (per-unit EDID sector: build_fw_edid_sector.py, dev.py deploy)
SECTOR_GROUPS = (("_tEDID_TABLE_D1", "_tEDID_TABLE_D2", "_tEDID_TABLE_D3"),)
SECTOR = 0x1000


def zone_banks() -> set:
    """Banks no other module may use (new chunks, re-homing)."""
    return {b for b, _n, excl in ZONES.values() if excl}


def _zone_order(it):
    pre = next((i for i, p in enumerate(ZONE_FIRST) if it.key[1].startswith(p)), len(ZONE_FIRST))
    return (pre, it.key[0] != "const", it.key[1])


def _place_zones(regs, items, cap):
    """Each ZONES module back to back from offset 0 of its bank; the rest of the zone (or of the whole bank) is blocked."""
    for mod, (b, size, excl) in ZONES.items():
        its = sorted((it for it in items if it.module == mod and it.key[0] != "stub"), key=_zone_order)    # stubs: caller's bank
        if not its:
            continue
        off = 0
        for it in its:
            if it.region != b:
                raise SystemExit(f"layout: {it.key[1]} of {mod} is in region {it.region}, its zone is bank {b}")
            regs[b].placed[it.key] = (off, it.size)
            off += it.size
        if off > size:
            raise SystemExit(f"layout: {mod} is {off} B, its zone in bank {b} holds {size} B (0x2800-0x{0x2800 + size - 1:X}, #403)")
        regs[b].placed[("zone", mod)] = (off, (cap if excl else size) - off)


def _place_sector_groups(regs, items, layout, sticky, base):
    """SECTOR_GROUPS: consecutive in one region, inside one 4 KB sector (flash offset = base + region offset)."""
    by_key = {it.key: it for it in items}
    for names in SECTOR_GROUPS:
        its = [by_key[("const", n)] for n in names if ("const", n) in by_key]
        if not its:
            continue
        rid = its[0].region
        if any(it.region != rid for it in its) or rid == "C":
            raise SystemExit(f"layout: {names} must share one bank; regions {[it.region for it in its]}")
        tot = sum(it.size for it in its)
        rows = [layout.rows.get(it.key) for it in its]
        start = None
        if sticky and all(r and r[0] == rid for r in rows):
            o = rows[0][1]
            same = (base + o) // SECTOR == (base + o + tot - 1) // SECTOR
            seq = all(r[1] == o + sum(x.size for x in its[:i]) for i, r in enumerate(rows))
            if same and seq and any(h <= o and o + tot <= h + n for h, n in regs[rid].holes()):
                start = o
        if start is None:
            for h, n in sorted(regs[rid].holes(), key=lambda hn: hn[1]):
                o = h
                if (base + o) // SECTOR != (base + o + tot - 1) // SECTOR:
                    o = ((base + o) // SECTOR + 1) * SECTOR - base
                if o + tot <= h + n:
                    start = o
                    break
        if start is None:
            raise SystemExit(f"layout: no room for {names} ({tot} B) inside one 4 KB sector of bank {rid}")
        for it in its:
            regs[rid].placed[it.key] = (start, it.size)
            start += it.size


def slack_slot(rid, size):
    """Dev layout slot: room to grow in place. Common is tight (it is copied into every bank); banks have a free tail."""
    return size + 4 + size // 32 if rid == "C" else size + 8 + size // 8


def _reclaim_slack(reg, need, by_key):
    """Dev layout: a fixed item that finds no room takes it from kept slots' growth slack (slot -> exact size), least slack that suffices first."""
    while reg.place_probe(need) is None:
        slack = sorted(((s - by_key[k].slot, k) for k, (o, s) in reg.placed.items() if k in by_key and s > by_key[k].slot), reverse=True)
        if not slack:
            return False
        fit = [x for x in slack if x[0] >= need]
        _, k = min(fit) if fit else slack[0]
        reg.placed[k] = (reg.placed[k][0], by_key[k].slot)
    return True


def _put(reg, rid, it, sticky):
    """Dev layout: a slot with slack, else the exact size; compact: the exact size."""
    if sticky and it.key[0] != "stub" and reg.place(it.key, slack_slot(rid, it.slot)) is not None:
        return True
    return reg.place(it.key, it.slot) is not None


def assign(items, layout, common_lo, common_hi, nbanks, bank_cap, log=print, reserve=None, labels=None, sticky=False):
    """Pack every item back to back; returns (placed: key -> (region, offset, size), moved: key -> new region).
    items: list[Item] with .region = wanted region (C or bank); `layout` (the tracked bank map) tells which chunks are known.
    Order: fixed items first (consts, residual-bound), then consts, module, name. No padding, no holes.
    A non-fixed fn whose region is full goes to the bank with most room; a new chunk to the bank holding most of its module;
    a fixed const whose bank is full falls back to common (reachable from every bank).
    reserve: {bank: bytes} kept free at the top of that bank (fixed data block, scripts/msg_table.py).
    labels: {key: why it is fixed} (#pragma place rules), named when a fixed item finds no room."""
    regs = {"C": Region("C", common_lo, common_hi)}
    for b in range(nbanks):
        regs[b] = Region(b, 0, bank_cap - (reserve or {}).get(b, 0))
    by_key = {it.key: it for it in items}
    moved = {}
    _place_zones(regs, items, bank_cap)
    _place_sector_groups(regs, items, layout, sticky, common_hi)
    entries = {"_" + k[1].split("__", 1)[1] for k in by_key if k[0] == "stub" and "__" in k[1]}       # fns called through a bank stub
    if sticky:                                              # dev layout: a chunk keeps (region, offset, slot) while it still fits its slot
        for it in items:
            if any(it.key in r.placed for r in regs.values()):
                continue
            if it.module in REPACK_MODULES and it.fixed and not it.is_const and it.key[1] not in entries:
                continue                                    # repacked every build: its internals move, its entry points stay
            row = layout.rows.get(it.key)
            if row and row[0] == it.region and row[2] >= it.slot and row[2] > 0 and regs[it.region].place_at(it.key, row[1], row[2]):
                continue
    for it in sorted(items, key=lambda it: (not it.fixed, it.is_const is False, it.module, it.key[1])):
        if it.region == "C" or it.fixed:
            cands = [it.region] + (["C"] if it.is_const and it.region != "C" else [])
        elif it.key not in layout.rows:      # new chunk: bank holding most of its module's code first
            mb = {rid: sum(by_key[k].size for k in r.placed if k in by_key and by_key[k].module == it.module)
                  for rid, r in regs.items() if rid != "C"}
            home = sorted((b for b in mb if mb[b]), key=lambda b: (-mb[b], b))
            cands = home + sorted((b for b in regs if b != "C" and b not in home), key=lambda b: -regs[b].free())
        else:
            cands = [it.region] + sorted((b for b in regs if b not in ("C", it.region)), key=lambda b: -regs[b].free())
        cands = [b for b in cands if b == it.region or b not in zone_banks()]
        if any(it.key in r.placed for r in regs.values()):
            continue                                        # kept at its previous offset
        done = next((rid for rid in cands if _put(regs[rid], rid, it, sticky)), None)
        if done is None and sticky and it.fixed and it.region in regs and _reclaim_slack(regs[it.region], it.slot, by_key):
            done = it.region if regs[it.region].place(it.key, it.slot) is not None else None
        if done is None:
            why = (labels or {}).get(it.key)
            raise SystemExit(f"{why + ': ' if why else 'layout: '}no room for {it.key[1]} ({it.slot} B) in "
                             f"{'common' if it.region == 'C' else f'bank {it.region}'}: {regs[it.region].free()} B free; "
                             f"free per region { {k: v.free() for k, v in regs.items()} }")
        if done != it.region:
            moved[it.key] = done
    placed = {k: (rid, o, s) for rid, r in regs.items() for k, (o, s) in r.placed.items() if k[0] != "zone"}
    log(f"layout: {len(items)} chunks packed, {len(moved)} moved to another region")
    return placed, moved


def stats(placed, nbanks, common_lo, common_hi, bank_cap, reserve=None):
    used = defaultdict(int)
    for rid, o, s in placed.values():
        used[rid] += s
    out = {"C": (used["C"], common_hi - common_lo)}
    for b in range(nbanks):
        out[b] = (used[b], bank_cap - (reserve or {}).get(b, 0))
    return out
