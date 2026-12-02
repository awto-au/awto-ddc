/* test_setchg.c: host test of the settings change tracking (set_chg) and the mailbox row pages (cmd 4), awto-ddc#412.
 * Build and run from fw/rtdfw:
 *   gcc -std=gnu11 -Wall -Wextra -Iawto/include -Iawto/settings tests/host/test_setchg.c awto/settings/set_table.c \
 *       awto/settings/settings.c awto/settings/vcp.c -o tmp/test_setchg && tmp/test_setchg */
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#include "settings.h"
#include "menu.h"
#include "vcp.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- integrator stubs: SDK rows held in a plain array, no apply effects ---- */
static int16_t sdk[256];
struct menu_diag menu_diag;
uint8_t menu_cmd(uint8_t op, uint16_t arg) { (void)op; (void)arg; return 1; }
uint16_t nv_find(uint8_t rec) { (void)rec; return 0; }
uint8_t nv_read_at(uint16_t off, uint8_t *dst, uint16_t n) { (void)off; (void)dst; (void)n; return 0; }
int16_t set_status(uint8_t id) { return id; }
uint8_t set_veto(uint8_t id, int16_t v) { (void)id; (void)v; return 0; }
uint16_t set_now_ms(void) { return 0; }
void set_wait_ms(uint16_t ms) { (void)ms; }
int16_t set_sdk_get(uint8_t id) { return sdk[id]; }
void set_sdk_put(uint8_t id, int16_t v) { sdk[id] = v; }
void set_nv_dirty(void) {}
void set_nv_commit(uint8_t show) { (void)show; }
uint8_t set_recovery_requested(void) { return 0; }
#define AP(n) void set_ap_##n(uint8_t id, int16_t v) { (void)id; (void)v; }
AP(aspect) AP(backlight) AP(black_level) AP(colour_temp) AP(contrast) AP(debug_msgs) AP(debug_popup) AP(dp_edid)
AP(dp_version) AP(factory_menu) AP(gamma) AP(gpio_test) AP(input_mode) AP(input_select) AP(key_test) AP(msg_log) AP(mute)
AP(osd_font) AP(osd_pos) AP(osd_scale) AP(osd_transparency) AP(overscan) AP(port) AP(power) AP(power_mode) AP(rotate)
AP(screensaver_now) AP(sdk_language) AP(sdk_sys) AP(search_time) AP(user_rgb) AP(volume)

/* the box as the host sees it: settings_cli.py BOX offsets, rows[] at 12 */
struct box { uint8_t magic, cmd, code, result, val_lo, val_hi, cur_lo, cur_hi, max_lo, max_hi, type, seq, rows[12]; };
extern struct box vcp_box;

static int marked(uint8_t i) { return (set_chg.map[i >> 3] >> (i & 7)) & 1; }
static int nmarked(void) { int k, n = 0; for (k = 0; k < (int)SET_COUNT; k++) n += marked(k); return n; }
static unsigned seq(void) { return set_chg.seq[0] | set_chg.seq[1] << 8; }

static void ack(unsigned s)                      /* the host's ack: seq seen, then the request byte */
{
    set_chg.ack[0] = (uint8_t)s;
    set_chg.ack[1] = (uint8_t)(s >> 8);
    set_chg.ack_req = 1;
    set_service();
}

int main(void)
{
    uint8_t bi = set_idx(SET_ID_BRIGHTNESS), ii = set_idx(SET_ID_INPUT);
    unsigned s;
    int k;

    set_load();
    CHECK(set_chg.host == 0 && nmarked() == SET_COUNT, "boot: host token 0, every row marked (%d)", nmarked());
    set_chg.host = 1;
    ack(seq());
    CHECK(nmarked() == 0, "ack of the current seq clears the map");

    s = seq();
    set_put(SET_ID_BRIGHTNESS, 33, 0);
    CHECK(seq() == s + 1 && marked(bi) && nmarked() == 1, "set_put: seq +1, one row marked");
    set_put(SET_ID_BRIGHTNESS, 33, 0);
    CHECK(seq() == s + 1, "same value again: no change");
    ack(s);
    CHECK(set_chg.ack_req == 0 && nmarked() == 1, "stale ack (seq moved since): map kept");
    ack(seq());
    CHECK(nmarked() == 0, "current ack clears");

    k = set_get(SET_ID_INPUT) == 0;              /* another input than the current one */
    set_track(SET_ID_INPUT, k);
    set_track(SET_ID_INPUT, k);
    CHECK(marked(ii) && seq() == s + 2, "set_track marks once per change");
    ack(seq());

    for (k = 0; k < 300; k++)                    /* seq wraps its low byte */
        set_put(SET_ID_BRIGHTNESS, (int16_t)(k & 1 ? 40 : 41), 0);
    CHECK(seq() == s + 302u, "seq carries into the high byte (%u)", seq());
    ack(seq());

    set_defaults();
    CHECK(nmarked() > 0 && marked(bi), "defaults mark the rows they change (%d)", nmarked());

    /* mailbox cmd 4: rows 0..5 */
    set_put(SET_ID_BRIGHTNESS, 77, 0);
    vcp_box.code = 0;
    vcp_box.cmd = 4;
    vcp_box_service();
    CHECK(vcp_box.cmd == 0 && vcp_box.result == 1, "cmd 4 answered ok");
    CHECK((vcp_box.rows[2 * bi] | vcp_box.rows[2 * bi + 1] << 8) == 77, "brightness in rows[] (row index %u)", bi);
    vcp_box.code = SET_COUNT;
    vcp_box.cmd = 4;
    vcp_box_service();
    CHECK(vcp_box.result == 0, "cmd 4 past the table: refused");
    CHECK(sizeof vcp_box == 24 && sizeof set_chg <= 24, "box %zu B, set_chg %zu B: one block read each", sizeof vcp_box, sizeof set_chg);

    printf("%s: %d failures\n", fails ? "FAIL" : "ok", fails);
    return fails != 0;
}
