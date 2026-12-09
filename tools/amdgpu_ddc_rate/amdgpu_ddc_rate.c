// SPDX-License-Identifier: GPL-2.0
// Sets the amdgpu DM HW I2C (DDC) clock for one "AMDGPU DM i2c hw bus N" adapter (#433).
// amdgpu_dm_i2c_xfer() hardcodes cmd.speed = 100 (kHz); a kprobe on dc_submit_i2c() rewrites
// it for the adapter's link only. dce_i2c_submit_command_hw() programs the prescaler from it.
#include <linux/module.h>
#include <linux/kprobes.h>
#include <linux/i2c.h>
#include <linux/string.h>
#include <linux/atomic.h>

// struct i2c_command (pahole -C i2c_command /sys/kernel/btf/amdgpu): speed u32 at offset 16.
#define CMD_SPEED_OFF		16
#define AMDGPU_DM_SPEED		100	// value amdgpu_dm_i2c_xfer() sets; anything else = not ours / layout changed
#define NAME_PREFIX		"AMDGPU DM i2c hw bus "

static int adapter = -1;
static int rate = 100;
module_param(adapter, int, 0444);
MODULE_PARM_DESC(adapter, "i2c bus number of an 'AMDGPU DM i2c hw bus N' adapter");
module_param(rate, int, 0444);
MODULE_PARM_DESC(rate, "kHz, 10..5000");

static int link = -1;			// N of the adapter name = dc link_index
module_param(link, int, 0444);
static atomic_t hits = ATOMIC_INIT(0);	// commands rewritten
static atomic_t skips = ATOMIC_INIT(0);	// our link, speed != 100: left alone

static int count_get(char *buf, const struct kernel_param *kp)
{
	return sysfs_emit(buf, "%d\n", atomic_read((atomic_t *)kp->arg));
}
static const struct kernel_param_ops count_ops = { .get = count_get };
module_param_cb(hits, &count_ops, &hits, 0444);
module_param_cb(skips, &count_ops, &skips, 0444);

// dc_submit_i2c(struct dc *dc, uint32_t link_index, struct i2c_command *cmd)
static int pre(struct kprobe *p, struct pt_regs *regs)
{
	u32 li = (u32)regs_get_kernel_argument(regs, 1);
	u32 *speed = (u32 *)((char *)regs_get_kernel_argument(regs, 2) + CMD_SPEED_OFF);

	if (li != (u32)link)
		return 0;
	if (*speed != AMDGPU_DM_SPEED) {
		atomic_inc(&skips);
		return 0;
	}
	*speed = rate;
	atomic_inc(&hits);
	return 0;
}

static struct kprobe kp = { .symbol_name = "dc_submit_i2c", .pre_handler = pre };

static int __init amdgpu_ddc_rate_init(void)
{
	struct i2c_adapter *ad;
	int ret;

	if (rate < 10 || rate > 5000) {
		pr_err("amdgpu_ddc_rate: rate %d kHz out of 10..5000\n", rate);
		return -EINVAL;
	}
	ad = i2c_get_adapter(adapter);
	if (!ad) {
		pr_err("amdgpu_ddc_rate: no i2c-%d\n", adapter);
		return -ENODEV;
	}
	ret = strncmp(ad->name, NAME_PREFIX, strlen(NAME_PREFIX)) ? -EINVAL
		: kstrtoint(ad->name + strlen(NAME_PREFIX), 10, &link);
	if (ret)
		pr_err("amdgpu_ddc_rate: i2c-%d is '%s', not amdgpu DM hw i2c: refusing\n", adapter, ad->name);
	i2c_put_adapter(ad);
	if (ret)
		return -EINVAL;
	ret = register_kprobe(&kp);
	if (ret) {
		pr_err("amdgpu_ddc_rate: kprobe on dc_submit_i2c failed: %d\n", ret);
		return ret;
	}
	pr_info("amdgpu_ddc_rate: i2c-%d (link %d) DDC 100 -> %d kHz\n", adapter, link, rate);
	return 0;
}

static void __exit amdgpu_ddc_rate_exit(void)
{
	unregister_kprobe(&kp);
	pr_info("amdgpu_ddc_rate: i2c-%d back to 100 kHz (%d commands rewritten, %d skipped)\n",
		adapter, atomic_read(&hits), atomic_read(&skips));
}

module_init(amdgpu_ddc_rate_init);
module_exit(amdgpu_ddc_rate_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Set the amdgpu DM HW I2C (DDC) clock rate");
