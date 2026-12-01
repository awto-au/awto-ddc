# Patched NVIDIA module: staged test (#406)

Patch: adaptive yield in the kernel glue (`tmp/scratch/nvidia-i2c-fairness.patch`, 2 files: `os-interface.c`, `nv-i2c.c`); new parameter `NVreg_I2cYieldMaxUs` (runtime-tunable, 0 = off). Built against 7.3.6-300.fc45 / driver 620.73.04, unsigned (Secure Boot off, `sig_enforce=N`).
Why a module test and not a pause: the pause left 6.5-27 % stalled at 20 ms (#408); cause and options: #406.

## Before
- Reboot kills every agent and session: wait until no agent is running, commit/push work.
- Artefacts: `tmp/nvidia-oss/patched/kernel-open/{nvidia,nvidia-drm,nvidia-modeset,nvidia-uvm,nvidia-peermem}.ko` (untracked build output; keep them).
- Stock modules stay in `/lib/modules/$(uname -r)/extra/nvidia/` (untouched).

## Install (root, Dan runs it)
- `sudo mkdir -p /lib/modules/$(uname -r)/updates`
- `sudo cp /mnt/2tb/git/awto-ddc/tmp/nvidia-oss/patched/kernel-open/*.ko /lib/modules/$(uname -r)/updates/`
- `sudo depmod -a`
- Reboot (updates/ wins over extra/).

## Check after reboot
- `modinfo -F filename nvidia` points to `updates/`; `cat /sys/module/nvidia/parameters/NVreg_I2cYieldMaxUs`; `sudo dmesg | grep -i nvrm` clean.
- A/B in the same boot: `/usr/bin/python3 scripts/nvidia_stall_probe.py yield --ms 0 --secs 10` (back to back through `AWTO_I2C_YIELD_MS=0`), once with `echo 0 | sudo tee /sys/module/nvidia/parameters/NVreg_I2cYieldMaxUs` and once with the default; compare max gap / stalled % with the #406 / #408 tables (back to back 26-69 % stalled).

## Rollback
- `sudo rm /lib/modules/$(uname -r)/updates/nvidia*.ko && sudo depmod -a`, reboot.
- Bad module and no picture: text VT / ssh, `sudo systemctl isolate multi-user.target`, `rmmod nvidia_drm nvidia_modeset nvidia_uvm nvidia`, remove the files, `modprobe nvidia`.

## Costs
- Every driver or kernel update rebuilds via akmods and drops the patch unless carried as an overlay; kernel tainted; NVIDIA does not support it.
- Not covered: single in-flight 21 ms wait for a call that arrives mid-message; GPU-lock contention (only API rwlock contention is counted).
