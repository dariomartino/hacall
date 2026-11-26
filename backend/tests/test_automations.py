import pytest

from hacall import automations as au
from hacall.ha import HAClient, HAError
from tests.fake_ha import TOKEN

CFG = {"alias": "Finestra aperta", "description": "d", "triggers": [], "conditions": [], "actions": [],
       "mode": "single"}


@pytest.fixture
async def ha(fake_ha):
    c = HAClient(fake_ha.url, TOKEN, backoff_base=0.05)
    await c.start()
    yield c
    await c.stop()


def test_rest_base_url_derivation():
    base = lambda u: HAClient(u, "t")._rest_base()
    assert base("ws://supervisor/core/websocket") == "http://supervisor/core/api"
    assert base("ws://h:8123/api/websocket") == "http://h:8123/api"
    assert base("wss://h.example/api/websocket") == "https://h.example/api"


async def test_create_automation_labels_entity(ha, fake_ha):
    rule = await au.create_automation(ha, CFG)
    assert rule.alias == "Finestra aperta" and rule.entity_id == "automation.finestra_aperta"
    assert fake_ha.automation_configs[rule.id] == CFG
    assert fake_ha.entity_registry[0]["labels"] == [fake_ha.labels[0]["label_id"]]
    assert fake_ha.labels[0]["name"] == au.LABEL


async def test_create_keeps_existing_labels(ha, fake_ha):
    fake_ha.new_entity_labels = ["mine"]
    await au.create_automation(ha, CFG)
    assert fake_ha.entity_registry[0]["labels"] == ["mine", fake_ha.labels[0]["label_id"]]


async def test_list_rules_only_labeled(ha, fake_ha):
    r = await au.create_automation(ha, CFG)
    await ha.rest("POST", "/config/automation/config/other", {**CFG, "alias": "Altra"})
    rules = await au.list_rules(ha)
    assert [x.id for x in rules] == [r.id]
    assert rules[0].description == "d"


async def test_set_enabled_and_delete_refuse_unlabeled(ha, fake_ha):
    await ha.rest("POST", "/config/automation/config/other", {**CFG, "alias": "Altra"})
    for call in (au.set_enabled(ha, "other", False), au.delete_rule(ha, "other"),
                 au.get_rule_config(ha, "other")):
        with pytest.raises(KeyError):
            await call
    assert "other" in fake_ha.automation_configs and not fake_ha.service_calls
    r = await au.create_automation(ha, CFG)
    await au.set_enabled(ha, r.id, False)
    assert fake_ha.service_calls[-1]["service"] == "turn_off"
    await au.delete_rule(ha, r.id)
    assert r.id not in fake_ha.automation_configs


async def test_entity_catalog_area_from_device(fake_ha):
    fake_ha.add_state("light.a", "on", {"friendly_name": "Luce A"})
    fake_ha.add_state("light.b", "off", {"friendly_name": "Luce B"})
    fake_ha.add_state("light.c", "off")
    fake_ha.areas = [{"area_id": "k", "name": "Cucina"}, {"area_id": "s", "name": "Salotto"}]
    fake_ha.devices = [{"id": "d1", "area_id": "k"}]
    fake_ha.entity_registry = [
        {"entity_id": "light.a", "platform": "x", "unique_id": "a", "device_id": "d1", "area_id": None, "labels": []},
        {"entity_id": "light.b", "platform": "x", "unique_id": "b", "device_id": "d1", "area_id": "s", "labels": []}]
    c = HAClient(fake_ha.url, TOKEN)
    await c.start()
    try:
        assert await au.entity_catalog(c, None) == [
            "light.a — Luce A — Cucina — on", "light.b — Luce B — Salotto — off", "light.c — light.c —  — off"]
        assert await au.entity_catalog(c, {"light.a"}) == ["light.a — Luce A — Cucina — on"]
        assert len(await au.entity_catalog(c, None, cap=2)) == 2
    finally:
        await c.stop()


async def test_validate_returns_ha_error(ha, fake_ha):
    assert await au.validate(ha, [], []) is None
    fake_ha.validate_error = "bad trigger"
    assert await au.validate(ha, [{"x": 1}], []) == "bad trigger"


async def test_rest_error_status_raises(ha, fake_ha):
    fake_ha.token = "other"
    with pytest.raises(HAError, match="http 401"):
        await ha.rest("GET", "/config/automation/config/x")


@pytest.mark.parametrize("fail", ["config/entity_registry/update", "config/entity_registry/list"])
async def test_create_failure_after_post_deletes_config(ha, fake_ha, fail):
    await au.ensure_label(ha)
    fake_ha.fail_type = fail
    with pytest.raises(HAError):
        await au.create_automation(ha, CFG)
    assert fake_ha.automation_configs == {} and fake_ha.entity_registry == []


async def test_create_registration_timeout_deletes_config(ha, fake_ha, monkeypatch):
    async def never(*a):
        return None
    monkeypatch.setattr(au, "_entry", never)
    monkeypatch.setattr(au, "REGISTER_TIMEOUT", 0.5)
    with pytest.raises(HAError, match="automation_not_registered"):
        await au.create_automation(ha, CFG)
    assert fake_ha.automation_configs == {}


async def test_list_rules_skips_only_404(ha, fake_ha):
    r = await au.create_automation(ha, CFG)
    del fake_ha.automation_configs[r.id]  # YAML-defined: config GET is 404
    assert await au.list_rules(ha) == []
    fake_ha.automation_configs[r.id] = CFG
    fake_ha.rest_override = (500, "")
    with pytest.raises(HAError, match="http 500"):
        await au.list_rules(ha)


async def test_rest_bad_json_is_ha_error(ha, fake_ha):
    fake_ha.rest_override = (200, "<html>not json</html>")
    with pytest.raises(HAError, match="rest failed"):
        await ha.rest("GET", "/config/automation/config/x")
