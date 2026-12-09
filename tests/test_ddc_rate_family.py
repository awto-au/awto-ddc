"""i2cbus.fast_bus raises the DDC clock by the adapter's driver, never by bus number (#433)."""
import i2cbus


def _bus(monkeypatch, name, drv):
    monkeypatch.setattr(i2cbus, "adapter_name", lambda b: name)
    monkeypatch.setattr(i2cbus, "adapter_driver", lambda b: drv)


def test_family_by_driver_and_adapter(monkeypatch):
    for name, drv, fam in (("i915 gmbus dpb", "i915", "i915"), ("AMDGPU DM i2c hw bus 3", "amdgpu", "amdgpu"),
                           ("AMDGPU DM aux hw bus 0", "amdgpu", None), ("NVIDIA i2c adapter 3 at 1:00.0", "nvidia", None),
                           ("AMDGPU DM i2c hw bus 3", "", None)):
        _bus(monkeypatch, name, drv)
        assert i2cbus.ddc_rate_family(17) == fam, name


def test_fast_bus_amdgpu_off_by_default(monkeypatch):
    _bus(monkeypatch, "AMDGPU DM i2c hw bus 3", "amdgpu")
    monkeypatch.setattr(i2cbus, "_rate_tool", lambda *a, **k: (_ for _ in ()).throw(AssertionError("module loaded without opt-in")))
    with i2cbus.fast_bus(17) as khz:
        assert khz == 100


def test_fast_bus_loads_the_family_module(monkeypatch):
    _bus(monkeypatch, "AMDGPU DM i2c hw bus 3", "amdgpu")
    calls = []
    monkeypatch.setattr(i2cbus, "_rate_tool", lambda fam, *a, timeout: calls.append((fam, *a)) or 0)
    monkeypatch.setattr(i2cbus, "rate_khz", lambda: i2cbus.FAST_KHZ["amdgpu"])
    with i2cbus.fast_bus(17, opt_in=True) as khz:
        assert khz == i2cbus.FAST_KHZ["amdgpu"]
    assert calls == [("amdgpu", "load", i2cbus.FAST_KHZ["amdgpu"], "--adapter", 17), ("amdgpu", "unload")]


def test_fast_bus_aux_stays_100(monkeypatch):
    _bus(monkeypatch, "AMDGPU DM aux hw bus 0", "amdgpu")
    monkeypatch.setattr(i2cbus, "_rate_tool", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no module for AUX")))
    with i2cbus.fast_bus(18) as khz:
        assert khz == 100


def test_dev_flash_passes_fast_ddc():
    src = (i2cbus.ROOT / "dev.py").read_text()
    assert 'fast_ddc = _flag(extra, "--fast-ddc")' in src and "fast_bus(bus, opt_in=fast_ddc)" in src
