import copy
import xml.etree.ElementTree as ET
import pytest
import yaml
from jinja2 import Environment, StrictUndefined
from config.deployment import IDENTITY, identity, validate, protected
from config.compose import compose, Loader
from conftest import ROOT


def render(name, settings):
    return (
        Environment(undefined=StrictUndefined, keep_trailing_newline=True)
        .from_string((ROOT / "prompts" / f"{name}.md.j2").read_text())
        .render(**identity(settings))
    )


def test_required_parameters(settings):
    for section, keys in IDENTITY.items():
        for key in keys:
            broken = copy.deepcopy(settings)
            broken[section][key] = None
            with pytest.raises(ValueError, match="Required"):
                render("system", broken)
    validate(settings)
    settings["host"]["disk_dir"] = str(ROOT / "images")
    with pytest.raises(ValueError, match="synchronized"):
        validate(settings)


def test_originals_and_different_identity(settings):
    # Private current values never become test fixtures or failure output.
    private = ROOT.parent / "deployment.local.yaml"
    if not private.exists():
        pytest.skip("current private deployment is optional outside the original workspace")
    current = yaml.safe_load(private.read_text())
    for template, original in [("system", "prompt.md"), ("welcome", "welcome_note.md")]:
        original_text = (ROOT.parent / "spec" / original).read_text()
        assert render(template, current) == original_text, "Approved prompt text changed"
        changed = render(template, settings)
        for section in ["agent", "owner", "vault"]:
            for key, value in current[section].items():
                if key in [
                    "name",
                    "nickname",
                    "email",
                    "phone_number",
                    "managed_domain",
                    "owner_managed_folder",
                    "self_managed_folder",
                ]:
                    assert value not in changed, "Previous deployment identity leaked"


def test_topology_is_data_for_one_policy(settings):
    settings["network"]["protected_cidrs"] = ["8.8.8.8/32"]
    result = protected(
        settings,
        [{"addr_info": [{"family": "inet", "local": "9.9.9.9"}]}],
        [{"dst": "default", "gateway": "192.168.0.1"}, {"dst": "11.2.0.0/16"}, {"dst": "::/0"}],
    )
    assert "8.8.8.8/32" in result and "9.9.9.9/32" in result and "11.2.0.0/16" in result
    assert "0.0.0.0/0" not in result


def test_display_uses_libvirt_runtime_socket(settings):
    # QEMU can traverse the protected disk directory, but cannot create its
    # display socket there. Omitting the path delegates that lifecycle to libvirt.
    template = (ROOT / "ansible/roles/host/templates/domain.xml.j2").read_text()
    xml = Environment(undefined=StrictUndefined).from_string(template).render(
        settings=settings, phone_device=dict(vendor="18d1", product="4ee7", bus=3, device=3)
    )
    root = ET.fromstring(xml)
    graphics = root.find("./devices/graphics")
    assert graphics.get("type") == "spice"
    assert graphics.find("listen").attrib == {"type": "socket"}
    assert "socket" not in graphics.attrib
    assert graphics.get("port") is None and graphics.get("tlsPort") is None
    assert graphics.find("clipboard").get("copypaste") == "no"
    assert graphics.find("filetransfer").get("enable") == "no"


def test_standard_preset_keeps_upstream_tools_and_compaction():
    source = ROOT / "node_modules/@deepseek-ai/dsh-web-app/presets/standard.patch.yml"
    if not source.exists():
        pytest.skip("npm ci required")
    standard = yaml.load(source.read_text(), Loader=Loader)
    result = compose(standard, {"patch": [], "_kagi_package": "/synthetic/kagi/index.js"}, "Approved persona")
    plugins = result[0]["config"]["plugins"]
    assert plugins[0]["config"]["prefix"] == "Approved persona"
    text = str(plugins)
    for name in [
        "dsh-tool-bash",
        "dsh-tool-fs",
        "dsh-tool-document",
        "dsh-compaction-basic",
        "dsh-tool-terminal",
    ]:
        assert name in text
