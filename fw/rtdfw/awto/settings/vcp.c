/* vcp.c: DDC/CI VCP get/set on the registry (awto/include/vcp.h), plus the host mailbox that carries the same
 * get/set over the debug link (awto-ddc scripts/settings_cli.py). */
#include <stdint.h>
#include "cc.h"
#include "settings.h"
#include "vcp.h"
#include "menu.h"

static struct setting __xdata row;
static uint8_t __xdata sel = 1;

uint8_t vcp_get(uint8_t code, uint16_t __xdata *cur, uint16_t __xdata *max, uint8_t __xdata *type)
{
    uint8_t i;
    int16_t v;

    *type = 0;
    switch (code) {
    case VCP_SEL:
        *cur = sel;
        *max = 255;
        return 1;
    case VCP_SCHEMA:
        *cur = SET_SCHEMA;
        *max = 0xFFFF;
        return 1;
    case VCP_CMD:
        *cur = set_pending();
        *max = 3;
        return 1;
    case VCP_RESET:
        *cur = 0;
        *max = 1;
        *type = 1;
        return 1;
    case VCP_NEWCTL:
        *cur = 1;
        *max = 2;
        return 1;
    case VCP_CTRL:
        *cur = 0x0009;
        *max = 0xFFFF;
        return 1;
    case VCP_FWLVL:
        *cur = VCP_FW_LEVEL;
        *max = 0xFFFF;
        return 1;
    case VCP_VERSION:
        *cur = 0x0202;
        *max = 0xFFFF;
        return 1;
    case VCP_MENU:
        *cur = (uint16_t)menu_diag.page << 8 | menu_diag.open;
        *max = 0xFFFF;
        return 1;
    case VCP_ITEM:
        *cur = (uint16_t)menu_diag.mode << 8 | menu_diag.item_id;
        *max = 0xFFFF;
        return 1;
    case VCP_VAL:
        i = set_idx(sel);
        if (i == 0xFF)
            return 0;
        set_row(i, &row);
        *cur = (uint16_t)set_get(sel);
        *max = (uint16_t)row.max;
        return 1;
    default:
        i = set_vcp_row(code);
        if (i == 0xFF)
            return 0;
        set_row(i, &row);
        v = set_get(row.id);
        if (row.type == STY_ENUM) {
            *cur = set_vcp_opt(i, v);
            *max = set_vcp_opt(i, row.max);
        } else {
            *cur = (uint16_t)v;
            *max = (uint16_t)row.max;
        }
        *type = row.type == STY_ACTION;
        return 1;
    }
}

#ifdef _AWTO_EXTRA_APPS
extern uint8_t AwtoAppsVcp(uint8_t code, uint16_t v);
#endif

uint8_t vcp_set(uint8_t code, uint16_t v)
{
    uint8_t i;
    int16_t o;

#ifdef _AWTO_EXTRA_APPS
    if (AwtoAppsVcp(code, v))                    /* 0xEB 0x20.. starts an extra app (fw/apps/apps.c); 0 also stops one */
        return 1;
#endif
    switch (code) {
    case VCP_SEL:
        sel = (uint8_t)v;
        return 1;
    case VCP_SCHEMA:
    case VCP_NEWCTL:
    case VCP_CTRL:
    case VCP_FWLVL:
    case VCP_VERSION:
        return 1;
    case VCP_CMD:
        if (v == 1)
            set_confirm();
        else if (v == 2)
            set_nv_commit(0);                    /* flag only: written by the gate, never in this handler (#151) */
        else if (v == 3)
            set_defaults();
        return 1;
    case VCP_RESET:
        if (v != 0)
            set_defaults();
        return 1;
    case VCP_MENU:
        /* 8 bit arg: a select with bit 7 is a page entry (row ids 128.. only through the mailbox) */
        return menu_cmd((uint8_t)(v >> 8), ((v >> 8) == MO_SELECT && (v & 0x80)) ? (v & 0xFF) | MO_SELECT_PAGE : v & 0xFF);
    case VCP_ITEM:
        return 1;
    case VCP_VAL:
        return set_put(sel, (int16_t)v, 1);
    default:
        i = set_vcp_row(code);
        if (i == 0xFF)
            return 0;
        set_row(i, &row);
        if (row.type == STY_ENUM) {
            o = set_opt_from_vcp(i, (uint8_t)v);
            if (o < 0)
                return 1;                        /* not one of ours: ignored, as MCCS asks */
            v = (uint16_t)o;
        }
        return set_put(row.id, (int16_t)v, 1);   /* propagate refusal to callers and the settings mailbox */
    }
}

/* Host mailbox (debug link, map symbol _vcp_box): the host writes code + value, then cmd; the main loop answers.
 * cmd 1 = get, 2 = set (then get), 3 = menu command (code = op, value = arg, menu.h menu_cmd),
 * 4 = values of row indexes code .. code + VCP_BOX_ROWS - 1 into rows[] (lo, hi; action / past the table: 0; awto-ddc#412);
 * done: cmd = 0, result 1 = ok, 0 = unsupported code / refused. Bytes, so no endian issue. State: _menu_diag (menu.h).
 * Whole box = one 24 B debug-slave block read. */
#define VCP_BOX_ROWS 6
struct vcp_box {
    uint8_t magic;               /* 'V' once the firmware has run vcp_box_service */
    uint8_t cmd, code, result;
    uint8_t val_lo, val_hi;      /* set: value in */
    uint8_t cur_lo, cur_hi, max_lo, max_hi, type, seq;
    uint8_t rows[2 * VCP_BOX_ROWS];
};
struct vcp_box __xdata vcp_box;
static uint16_t __xdata bcur, bmax;
static uint8_t __xdata btype;

static uint8_t vcp_rows(uint8_t first)
{
    uint8_t k, i;
    int16_t v;

    for (k = 0; k < VCP_BOX_ROWS; k++) {
        i = first + k;
        v = 0;
        if (i < SET_COUNT) {
            set_row(i, &row);
            if (row.type != STY_ACTION)
                v = set_get(row.id);
        }
        vcp_box.rows[2 * k] = (uint8_t)v;
        vcp_box.rows[2 * k + 1] = (uint8_t)((uint16_t)v >> 8);
    }
    return first < SET_COUNT;
}

void vcp_box_service(void)
{
    uint8_t ok = 1;

    vcp_box.magic = 'V';
    if (vcp_box.cmd == 0)
        return;
    if (vcp_box.cmd >= 3) {
        ok = vcp_box.cmd == 3 ? menu_cmd(vcp_box.code, (uint16_t)vcp_box.val_hi << 8 | vcp_box.val_lo) :
             vcp_box.cmd == 4 ? vcp_rows(vcp_box.code) : 0;
        bcur = bmax = 0;
        btype = 0;
    } else if (vcp_box.cmd == 2) {
        ok = vcp_set(vcp_box.code, (uint16_t)vcp_box.val_hi << 8 | vcp_box.val_lo);
    }
    if (ok && vcp_box.cmd < 3)
        ok = vcp_get(vcp_box.code, &bcur, &bmax, &btype);
    vcp_box.cur_lo = (uint8_t)bcur;
    vcp_box.cur_hi = (uint8_t)(bcur >> 8);
    vcp_box.max_lo = (uint8_t)bmax;
    vcp_box.max_hi = (uint8_t)(bmax >> 8);
    vcp_box.type = btype;
    vcp_box.result = ok;
    vcp_box.seq++;
    vcp_box.cmd = 0;
}
