import copy
import xml.etree.ElementTree as ET
import pytest
import yaml
from jinja2 import Environment, StrictUndefined
import deployment
from deployment import IDENTITY, identity, validate, protected
from dsh.compose import compose, Loader
from conftest import ROOT


def render(name, settings):
    return (
        Environment(undefined=StrictUndefined, keep_trailing_newline=True)
        .from_string((ROOT / "prompts" / f"{name}.md.j2").read_text())
        .render(**identity(settings), installation_commit="1" * 40)
    )


def test_required_parameters(settings):
    for section, keys in IDENTITY.items():
        for key in keys:
            broken = copy.deepcopy(settings)
            broken[section][key] = None
            with pytest.raises(ValueError, match="Required"):
                render("system", broken)
    validate(settings)


def test_synchronized_storage_rejected(settings):
    settings["host"]["disk_dir"] = "/srv/Dropbox/images"
    with pytest.raises(ValueError, match="synchronized"):
        validate(settings)


def test_checkout_storage_rejected_outside_sync_roots(settings, monkeypatch):
    monkeypatch.setattr(deployment, "__file__", "/srv/checkout/ansible/deployment.py")
    settings["host"]["disk_dir"] = "/srv/checkout/images"
    with pytest.raises(ValueError, match="source checkout"):
        validate(settings)


def test_system_prompt_uses_configured_identity_and_vault(settings):
    system = render("system", settings)
    for section in ("agent", "owner", "vault"):
        for value in settings[section].values():
            assert value in system


def test_guest_paths_use_login_and_session(settings):
    role = ROOT / "ansible/roles/agent"
    defaults = yaml.safe_load((role / "defaults/main.yaml").read_text())
    context = dict(settings)
    for key in ["guest_home", "guest_config", "guest_source"]:
        context[key] = Environment(undefined=StrictUndefined).from_string(defaults[key]).render(**context)
    assert context["guest_home"] == "/home/river"
    assert context["guest_config"] == "/home/river/.config/observatory"
    assert context["guest_source"] == "/home/river/agent-vm/runtime"


@pytest.mark.parametrize("missing", [False, True])
def test_unpublished_deployment_uses_commit_only(settings, missing):
    settings["deployment"]["repository_url"] = None
    if missing:
        del settings["deployment"]["repository_url"]
    validate(settings)
    welcome = render("welcome", settings)
    assert "1" * 40 in welcome and "/tree/" not in welcome


def test_welcome_uses_configured_nickname_session_and_repository(settings):
    welcome = render("welcome", settings)
    assert settings["agent"]["nickname"] in welcome
    assert f"~/.config/{settings['deployment']['session_name']}/bitwarden-master-password" in welcome
    assert settings["deployment"]["repository_url"] + "/tree/" + "1" * 40 in welcome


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
    xml = Environment(undefined=StrictUndefined).from_string(template).render(settings=settings)
    root = ET.fromstring(xml)
    graphics = root.find("./devices/graphics")
    assert graphics.get("type") == "spice"
    assert graphics.find("listen").attrib == {"type": "socket"}
    assert "socket" not in graphics.attrib
    assert graphics.get("port") is None and graphics.get("tlsPort") is None
    assert graphics.find("clipboard").get("copypaste") == "no"
    assert graphics.find("filetransfer").get("enable") == "no"


def test_standard_preset_keeps_upstream_tools_and_compaction():
    source = ROOT / "runtime/node_modules/@deepseek-ai/dsh-web-app/presets/standard.patch.yml"
    if not source.exists():
        pytest.skip("npm ci required")
    standard = yaml.load(source.read_text(), Loader=Loader)
    result = compose(standard, {"patch": [], "_kagi_package": "/synthetic/kagi/index.js"}, "Approved persona")
    plugins = result[0]["config"]["plugins"]
    persona = next(plugin for plugin in plugins if plugin["id"] == "persona")
    assert persona["config"]["prefix"] == "Approved persona"
    text = str(plugins)
    for name in [
        "dsh-tool-bash",
        "dsh-tool-fs",
        "dsh-tool-document",
        "dsh-compaction-basic",
        "dsh-tool-terminal",
    ]:
        assert name in text


def test_invalid_deployment_inputs(settings):
    undated_image = (
        "https://cloud-images.ubuntu.com/releases/resolute/release/ubuntu-26.04-server-cloudimg-amd64.img"
    )
    for section, key, invalid in [
        ("deployment", "owner_user", settings["deployment"]["unix_user"]),
        ("deployment", "repository_url", "https://invalid.example/path"),
        ("deployment", "repository_url", False),
        ("host", "cloud_image_url", undated_image),
        ("host", "vcpus", 0),
        ("host", "disk_gib", -1),
        ("host", "memory_mib", 0),
        ("model", "provider", "other"),
        ("model", "id", None),
    ]:
        broken = copy.deepcopy(settings)
        broken[section][key] = invalid
        with pytest.raises(ValueError):
            validate(broken)


def test_phone_is_never_persisted_at_boot(settings):
    template = (ROOT / "ansible/roles/host/templates/domain.xml.j2").read_text()
    xml = Environment(undefined=StrictUndefined).from_string(template).render(settings=settings)
    assert ET.fromstring(xml).find("./devices/hostdev") is None
