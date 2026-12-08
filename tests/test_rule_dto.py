# Copyright Thales 2026
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tests for the compact (None-dropping) serialization of the Rule DTO."""

import json

from pydantic_core import to_json, to_jsonable_python

from cwaf_external_mcp.model.rule_dto import Rule


def _base_rule(**kwargs):
    return Rule(rule_id=1, site_id=2, account_id=3, name="r", action="BLOCK", **kwargs)


def test_base_rule_serializes_without_nulls():  # AC-1
    rule = _base_rule()
    text = json.loads(to_json(rule))
    structured = to_jsonable_python(rule)
    for out in (text, structured):
        assert None not in out.values()
        assert out == {
            "rule_id": 1,
            "site_id": 2,
            "account_id": 3,
            "name": "r",
            "action": "BLOCK",
            "enabled": True,
        }


def test_redirect_rule_serializes_aliases():  # AC-2
    rule = _base_rule(to_url="/new", from_url="/old")
    for out in (json.loads(to_json(rule)), to_jsonable_python(rule)):
        assert out["to"] == "/new"
        assert out["from"] == "/old"
        assert "to_url" not in out and "from_url" not in out


def test_falsy_values_are_kept():  # AC-3
    rule = _base_rule(enabled=False, response_code=0, filter="")
    for out in (json.loads(to_json(rule)), to_jsonable_python(rule)):
        assert out["enabled"] is False
        assert out["response_code"] == 0
        assert out["filter"] == ""


def test_block_duration_details_drops_none_subfields():  # AC-4
    rule = _base_rule(blockDurationDetails={"blockDurationPeriodType": "fixed"})
    for out in (json.loads(to_json(rule)), to_jsonable_python(rule)):
        assert out["blockDurationDetails"] == {"blockDurationPeriodType": "fixed"}
