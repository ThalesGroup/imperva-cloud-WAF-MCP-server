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

import json

import pytest
from unittest import mock

from pydantic_core import to_jsonable_python

import cwaf_external_mcp.mcp_tools.cwaf_tools as cwaf_tools
from cwaf_external_mcp.model.cwaf_error_response import CWAFErrorResponse
from cwaf_external_mcp.model.cwaf_response import CWAFResponse
from cwaf_external_mcp.model.rule_dto import Rule


@pytest.fixture(autouse=True)
def patch_env(monkeypatch):
    monkeypatch.setenv("API_ID", "123")
    monkeypatch.setenv("API_KEY", "abc")


def _json_text(return_value):
    """Mock aiohttp `response.text()` returning the JSON-encoded body (REQ-2)."""
    return mock.AsyncMock(return_value=json.dumps(return_value))


@pytest.mark.asyncio
async def test_get_rules_api_success(monkeypatch):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = 200
    mock_response.text = _json_text(
        return_value={"data": [{}], "meta": {}, "links": {}}
    )
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(cwaf_tools, "get_rules_from_response", lambda r: "rule")
    result = await cwaf_tools.get_rules_api(1)
    assert hasattr(result, "data")
    assert result.data == ["rule"]


@pytest.mark.asyncio
async def test_get_rules_api_invalid_args(monkeypatch):
    monkeypatch.setattr(cwaf_tools, "_to_int", lambda x: int("fail"))
    result = await cwaf_tools.get_rules_api("bad")
    assert hasattr(result, "errors")
    assert result.errors[0].code == 400


@pytest.mark.asyncio
async def test_get_polices_of_account_by_filter_api_success(monkeypatch):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = 200
    mock_response.text = _json_text(
        return_value={"data": [{}], "meta": {}, "links": {}}
    )
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(cwaf_tools, "get_policy_from_response", lambda r: "policy")
    result = await cwaf_tools.get_polices_of_account_by_filter_api(1)
    assert hasattr(result, "data")
    assert result.data == ["policy"]


@pytest.mark.asyncio
async def test_get_site_domains_api_success(monkeypatch):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = 200
    mock_response.text = _json_text(
        return_value={"data": [{}], "meta": {}, "links": {}}
    )
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(cwaf_tools, "get_site_domain_from_response", lambda r: "domain")
    result = await cwaf_tools.get_site_domains_api(1)
    assert hasattr(result, "data")
    assert result.data == ["domain"]


@pytest.mark.asyncio
async def test_get_account_sites_success(monkeypatch):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = 200
    mock_response.text = _json_text(
        return_value={"data": [{}], "meta": {}, "links": {}}
    )
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(cwaf_tools, "get_site_from_response", lambda r: "site")
    result = await cwaf_tools.get_account_sites(1)
    assert hasattr(result, "data")
    assert result.data == ["site"]


@pytest.mark.asyncio
async def test_invoke_request_size_limit_exceeded(monkeypatch):
    """Response exceeding MCP_RESPONSE_SIZE_LIMIT_BYTES returns a 413 error."""
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = 200
    # Build a response that exceeds a tiny limit
    large_data = {"data": [{"key": "x" * 500}], "meta": {}, "links": {}}
    mock_response.text = _json_text(return_value=large_data)
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    mock_client.get.return_value = mock_response
    # Patch the module-level limit to 10 bytes
    monkeypatch.setattr(cwaf_tools, "_MCP_RESPONSE_SIZE_LIMIT", 10)

    res, ok = await cwaf_tools.invoke_request_with_pagination_handling(
        "url", {}, lambda r: r, None
    )

    assert ok is False
    assert hasattr(res, "errors")
    assert res.errors[0].status == 413
    assert "Response too large" in res.errors[0].title
    assert "extended=false" in res.errors[0].detail


@pytest.mark.asyncio
async def test_invoke_request_with_pagination_handling_http_error(monkeypatch):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = 500
    mock_response.text = _json_text(return_value={"errors": [{"code": 500}]})
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(
        cwaf_tools, "get_api_error_from_response", lambda r: mock.Mock(code=r["code"])
    )
    res, ok = await cwaf_tools.invoke_request_with_pagination_handling(
        "url", {}, lambda r: r, None
    )
    assert hasattr(res, "errors")
    assert ok is False


# ---- get_rules_of_account compact output (spec: rules-compact-output) ----


def _upstream_rule(rule_id=10, **rule_extra):
    rule = {
        "rule_id": rule_id,
        "name": f"rule-{rule_id}",
        "action": "RULE_ACTION_BLOCK",
        "enabled": False,
        "filter": "ClientIP == 1.2.3.4",
    }
    rule.update(rule_extra)
    return {"site_id": 20, "account_id": 30, "rule": rule}


def _mock_rules_client(monkeypatch, status=200, body=None):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = status
    if body is None:
        body = {
            "data": [_upstream_rule(10), _upstream_rule(11)],
            "meta": {"page": 0, "size": 2},
            "links": {"self": "x"},
        }
    mock_response.text = _json_text(return_value=body)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    return mock_client


@pytest.mark.asyncio
async def test_get_rules_api_fields_list_projects(monkeypatch):  # AC-5, REQ-6
    _mock_rules_client(monkeypatch)
    result = await cwaf_tools.get_rules_api(1, fields=["name", "action"])
    assert isinstance(result, CWAFResponse)
    assert len(result.data) == 2
    for item in result.data:
        assert set(item) == {"rule_id", "name", "action"}
    assert result.meta.page == 0 and result.meta.size == 2
    assert result.links == {"self": "x"}


@pytest.mark.asyncio
async def test_get_rules_api_fields_string_equals_list(monkeypatch):  # AC-6, REQ-3
    _mock_rules_client(monkeypatch)
    as_list = await cwaf_tools.get_rules_api(1, fields=["name", "action"])
    _mock_rules_client(monkeypatch)
    as_str = await cwaf_tools.get_rules_api(1, fields="name,action")
    assert to_jsonable_python(as_str) == to_jsonable_python(as_list)


@pytest.mark.asyncio
async def test_get_rules_api_unknown_field_returns_400(monkeypatch):  # AC-7, REQ-5
    mock_client = _mock_rules_client(monkeypatch)
    result = await cwaf_tools.get_rules_api(1, fields=["bogus"])
    assert hasattr(result, "errors")
    assert result.errors[0].code == 400
    assert result.errors[0].message == "Bad Request"
    assert "bogus" in result.errors[0].detail
    assert "rule_id" in result.errors[0].detail
    mock_client.get.assert_not_called()


def test_rule_output_keys_derived_from_model():  # REQ-4, DEC-6
    keys = cwaf_tools._rule_output_keys()
    assert len(keys) == len(Rule.model_fields)
    assert "to" in keys and "from" in keys
    assert "to_url" not in keys and "from_url" not in keys


@pytest.mark.asyncio
async def test_get_rules_api_fields_python_name_rejected(monkeypatch):  # DEC-6
    mock_client = _mock_rules_client(monkeypatch)
    result = await cwaf_tools.get_rules_api(1, fields=["to_url"])
    assert result.errors[0].code == 400
    mock_client.get.assert_not_called()


@pytest.mark.asyncio
async def test_get_rules_api_fields_error_passthrough(monkeypatch):  # AC-8, REQ-8
    error_body = {"errors": [{"status": 403, "title": "Forbidden", "detail": "no"}]}
    _mock_rules_client(monkeypatch, status=403, body=error_body)
    without_fields = await cwaf_tools.get_rules_api(1)
    _mock_rules_client(monkeypatch, status=403, body=error_body)
    with_fields = await cwaf_tools.get_rules_api(1, fields=["name"])
    assert isinstance(with_fields, CWAFErrorResponse)
    assert with_fields.model_dump() == without_fields.model_dump()
    assert with_fields.errors[0].status == 403
    assert with_fields.errors[0].title == "Forbidden"


@pytest.mark.asyncio
async def test_get_rules_api_fields_not_revalidated(monkeypatch):  # AC-11, REQ-10
    _mock_rules_client(monkeypatch)
    result = await cwaf_tools.get_rules_api(
        1, fields=["site_id", "account_id", "name", "action"]
    )
    for item in result.data:
        assert isinstance(item, dict)
        assert set(item) == {"rule_id", "site_id", "account_id", "name", "action"}
    for item in to_jsonable_python(result)["data"]:
        assert "enabled" not in item
        assert set(item) == {"rule_id", "site_id", "account_id", "name", "action"}


@pytest.mark.asyncio
async def test_get_rules_api_fields_omits_none_values(monkeypatch):  # REQ-6
    _mock_rules_client(monkeypatch)
    result = await cwaf_tools.get_rules_api(1, fields=["name", "dc_id"])
    for item in result.data:
        assert set(item) == {"rule_id", "name"}


@pytest.mark.asyncio
async def test_get_rules_api_no_fields_returns_all_non_null(monkeypatch):  # REQ-7
    _mock_rules_client(monkeypatch)
    for fields in (None, [], ""):
        _mock_rules_client(monkeypatch)
        result = await cwaf_tools.get_rules_api(1, fields=fields)
        assert all(isinstance(item, Rule) for item in result.data)
        out = to_jsonable_python(result)["data"][0]
        assert out == {
            "rule_id": 10,
            "site_id": 20,
            "account_id": 30,
            "name": "rule-10",
            "action": "RULE_ACTION_BLOCK",
            "enabled": False,
            "filter": "ClientIP == 1.2.3.4",
        }


def test_get_rules_from_response_security_fields():  # AC-12, REQ-12
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(
            sendNotifications=True,
            blockDurationDetails={
                "blockDurationPeriodType": "fixed",
                "blockFixedDurationValue": 60,
            },
        )
    )
    assert rule.sendNotifications is True
    assert rule.blockDurationDetails.blockDurationPeriodType == "fixed"
    assert rule.blockDurationDetails.blockFixedDurationValue == 60


def test_get_rules_from_response_error_response_fields():  # AC-13, REQ-12
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(errorResponseData="<h1>err</h1>", errorResponseFormat="html")
    )
    assert rule.error_response_data == "<h1>err</h1>"
    assert rule.error_response_format == "html"


def test_get_rules_from_response_redirect_fields():  # AC-15, REQ-14
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(to="/new", **{"from": "/old"}, responseCode=301)
    )
    out = to_jsonable_python(rule)
    assert out["to"] == "/new"
    assert out["from"] == "/old"


def test_get_rules_from_response_block_duration_not_object():  # AC-16, REQ-13
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(blockDurationDetails="fixed")
    )
    assert rule.blockDurationDetails is None
    assert "blockDurationDetails" not in to_jsonable_python(rule)


def test_get_rules_from_response_send_notifications_not_bool():  # F1, REQ-13
    """A non-bool sendNotifications is dropped instead of raising."""
    rule = cwaf_tools.get_rules_from_response(_upstream_rule(sendNotifications="maybe"))
    assert rule.sendNotifications is None
    assert "sendNotifications" not in to_jsonable_python(rule)


def test_get_rules_from_response_error_response_data_not_str():  # F1, REQ-13
    """A non-str errorResponseData is dropped instead of raising."""
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(errorResponseData={"a": 1})
    )
    assert rule.error_response_data is None
    assert "error_response_data" not in to_jsonable_python(rule)


def test_get_rules_from_response_error_response_format_not_str():  # F1, REQ-13
    """A non-str errorResponseFormat is dropped instead of raising."""
    rule = cwaf_tools.get_rules_from_response(_upstream_rule(errorResponseFormat=7))
    assert rule.error_response_format is None
    assert "error_response_format" not in to_jsonable_python(rule)


def test_get_rules_from_response_block_duration_invalid_subfield():  # F1, REQ-13
    """A blockDurationDetails dict that fails validation is dropped instead of raising."""
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(blockDurationDetails={"blockFixedDurationValue": "abc"})
    )
    assert rule.blockDurationDetails is None
    assert "blockDurationDetails" not in to_jsonable_python(rule)


def test_get_rules_from_response_block_duration_empty_dict():  # F6, REQ-13
    """An empty blockDurationDetails dict is dropped instead of emitted as {}."""
    rule = cwaf_tools.get_rules_from_response(_upstream_rule(blockDurationDetails={}))
    assert rule.blockDurationDetails is None
    assert "blockDurationDetails" not in to_jsonable_python(rule)


def test_get_rules_from_response_block_duration_only_unknown_keys():  # F6, REQ-13
    """A blockDurationDetails dict with only unknown keys is dropped."""
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(blockDurationDetails={"durationType": "x"})
    )
    assert rule.blockDurationDetails is None
    assert "blockDurationDetails" not in to_jsonable_python(rule)


def test_get_rules_from_response_block_duration_known_and_unknown():  # F6, REQ-13
    """A known sub-field is kept and an unknown sibling key is ignored."""
    rule = cwaf_tools.get_rules_from_response(
        _upstream_rule(
            blockDurationDetails={
                "blockDurationPeriodType": "fixed",
                "durationType": "x",
            }
        )
    )
    assert to_jsonable_python(rule)["blockDurationDetails"] == {
        "blockDurationPeriodType": "fixed"
    }


@pytest.mark.asyncio
async def test_get_rules_api_mixed_page_bad_and_good_rule(monkeypatch):  # F1, REQ-13
    """A page with one malformed rule and one good rule returns both rules."""
    body = {
        "data": [
            _upstream_rule(
                10,
                sendNotifications="maybe",
                errorResponseData={"a": 1},
                errorResponseFormat=7,
                blockDurationDetails={"blockFixedDurationValue": "abc"},
            ),
            _upstream_rule(11, sendNotifications=True),
        ],
        "meta": {"page": 0, "size": 2},
        "links": {"self": "x"},
    }
    _mock_rules_client(monkeypatch, body=body)
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFResponse)
    assert len(result.data) == 2
    out = to_jsonable_python(result)["data"]
    assert [item["rule_id"] for item in out] == [10, 11]
    assert "sendNotifications" not in out[0]
    assert out[1]["sendNotifications"] is True


def test_get_rules_from_response_missing_new_keys():  # AC-14, REQ-13
    rule = cwaf_tools.get_rules_from_response(_upstream_rule())
    out = to_jsonable_python(rule)
    for key in (
        "sendNotifications",
        "blockDurationDetails",
        "error_response_data",
        "error_response_format",
    ):
        assert key not in out


# ---- get_sites_details upstream errors (spec: sites-filters-and-errors) ----


def _mock_sites_client(monkeypatch, status, text):
    mock_client = mock.AsyncMock()
    mock_response = mock.Mock()
    mock_response.status = status
    mock_response.text = mock.AsyncMock(return_value=text)
    mock_client.get.return_value = mock_response
    monkeypatch.setattr(cwaf_tools, "get_async_client", lambda: mock_client)
    return mock_client


@pytest.mark.asyncio
async def test_sites_non_200_without_errors_array(monkeypatch):  # AC-1, REQ-1
    _mock_sites_client(monkeypatch, 500, json.dumps({"message": "boom"}))
    result = await cwaf_tools.get_account_sites(1, external_site_ids=[1, 2])
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 500
    assert result.errors[0].title == "Upstream error"
    assert "boom" in result.errors[0].detail


@pytest.mark.asyncio
async def test_sites_non_json_body(monkeypatch):  # AC-2, REQ-2
    html = "<html><body><h1>502 Bad Gateway</h1></body></html>"
    _mock_sites_client(monkeypatch, 502, html)
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 502
    assert "not JSON" in result.errors[0].detail
    assert "<html><body><h1>502 Bad Gateway" in result.errors[0].detail


@pytest.mark.asyncio
async def test_sites_200_non_json_body_reports_error(monkeypatch):  # REQ-2
    _mock_sites_client(monkeypatch, 200, "not json at all")
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert result.errors[0].status == 200
    assert "not JSON" in result.errors[0].detail


@pytest.mark.asyncio
async def test_sites_mapper_exception_named_in_detail(monkeypatch):  # AC-3, REQ-3
    body = {"data": [{"id": 1}], "meta": {}, "links": {}}
    _mock_sites_client(monkeypatch, 200, json.dumps(body))

    def _raise(_r):
        raise KeyError("type")

    monkeypatch.setattr(cwaf_tools, "get_site_from_response", _raise)
    with mock.patch.object(cwaf_tools.logger, "exception") as log_exc:
        result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert result.errors[0].status == 500
    assert result.errors[0].title == "internal error"
    assert "KeyError" in result.errors[0].detail
    assert "type" in result.errors[0].detail
    assert "Traceback" not in result.errors[0].detail  # DEC-2
    log_exc.assert_called_once()


@pytest.mark.asyncio
async def test_sites_non_200_with_errors_array_unchanged(monkeypatch):  # AC-4, REQ-4
    errors = [{"status": 403, "title": "Forbidden", "detail": "no access"}]
    _mock_sites_client(monkeypatch, 403, json.dumps({"errors": errors}))
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert result.model_dump()["errors"] == [
        cwaf_tools.get_api_error_from_response(e).model_dump() for e in errors
    ]
    # body.errors is still mapped too (REQ-4)
    _mock_sites_client(monkeypatch, 403, json.dumps({"body": {"errors": errors}}))
    nested = await cwaf_tools.get_account_sites(1)
    assert nested.model_dump() == result.model_dump()


@pytest.mark.asyncio
async def test_upstream_detail_capped_at_500_chars(monkeypatch):  # AC-5, DEC-1
    long_body = json.dumps({"message": "x" * 2000})
    _mock_sites_client(monkeypatch, 500, long_body)
    result = await cwaf_tools.get_account_sites(1)
    assert len(result.errors[0].detail) <= 500
    assert result.errors[0].detail == long_body[:500]

    _mock_sites_client(monkeypatch, 502, "<html>" + "y" * 2000)
    result = await cwaf_tools.get_account_sites(1)
    assert len(result.errors[0].detail) <= 500


@pytest.mark.asyncio
async def test_sites_mapper_exception_long_message_capped(monkeypatch):  # REQ-3, DEC-1
    body = {"data": [{"id": 1}], "meta": {}, "links": {}}
    _mock_sites_client(monkeypatch, 200, json.dumps(body))

    def _raise(_r):
        raise ValueError("z" * 5000)

    monkeypatch.setattr(cwaf_tools, "get_site_from_response", _raise)
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert result.errors[0].status == 500
    assert result.errors[0].title == "internal error"
    assert result.errors[0].detail.startswith("ValueError: ")
    assert len(result.errors[0].detail) <= 500


@pytest.mark.asyncio
async def test_sites_empty_body_reports_empty_response(monkeypatch):  # REQ-2
    _mock_sites_client(monkeypatch, 502, "")
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 502
    assert result.errors[0].title == "Upstream error"
    assert result.errors[0].detail == "Empty response body"


@pytest.mark.asyncio
async def test_sites_whitespace_body_reports_empty_response(monkeypatch):  # REQ-2
    _mock_sites_client(monkeypatch, 503, "  \n\t ")
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert result.errors[0].status == 503
    assert result.errors[0].title == "Upstream error"
    assert result.errors[0].detail == "Empty response body"


def test_sites_tool_docstring_sub_account_semantics():  # AC-7, REQ-6
    from cwaf_external_mcp.server import get_sites_details_of_a_given_account_tool

    doc = get_sites_details_of_a_given_account_tool.__doc__
    assert (
        "Adds the sites of these sub-accounts to the sites of the caller's own account"
        in doc
    )
    assert "set account_id to that sub-account" in doc
    assert "may ignore sub_account_ids" in doc
    assert "permission to manage sub-accounts" in doc
    assert "only sites under the matching subaccounts" not in doc


@pytest.mark.parametrize(
    "tool_name",
    [
        "get_rules_of_account_tool",
        "get_polices_of_account_by_filter_tool",
        "get_domains_by_filters_tool",
        "get_sites_details_of_a_given_account_tool",
    ],
)
def test_tool_docstring_error_detail_note(tool_name):  # REQ-1, REQ-2, REQ-3, AC-13
    from cwaf_external_mcp import server

    doc = getattr(server, tool_name).__doc__
    assert "start of Imperva's response (up to 500 characters)" in doc
    assert "treat any ApiError as a failure" in doc
    # AC-13: the note covers errors Imperva answers with HTTP 200
    assert (
        "status may be 200 when Imperva answered an error with HTTP 200 "
        "or with a body that was not valid JSON" in doc
    )


@pytest.mark.asyncio
async def test_rules_my_403_errors_body_mapped(monkeypatch):  # AC-9, REQ-8
    body = {
        "errors": [
            {"status": "403", "code": "ERROR_9415", "message": "Operation not allowed"}
        ]
    }
    _mock_rules_client(monkeypatch, status=403, body=body)
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 403
    assert result.errors[0].code == "ERROR_9415"
    assert result.errors[0].message == "Operation not allowed"


@pytest.mark.asyncio
async def test_rules_my_200_rate_limit_res_body(monkeypatch):  # AC-10, REQ-8
    body = {
        "res": 9403,
        "res_message": "Unknown/unauthorized account_id",
        "debug_info": {
            "reason": "over rate limit. too many requests",
            "id-info": "13007",
        },
    }
    _mock_rules_client(monkeypatch, status=200, body=body)
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 200
    assert result.errors[0].title == "Upstream error"
    assert result.errors[0].code == 9403
    assert "over rate limit" in result.errors[0].detail


@pytest.mark.asyncio
async def test_rules_my_200_errors_body_mapped(monkeypatch):  # AC-11, REQ-8
    body = {"errors": [{"status": "406", "code": "OK_405", "message": "Disabled"}]}
    _mock_rules_client(monkeypatch, status=200, body=body)
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 406
    assert result.errors[0].code == "OK_405"
    assert result.errors[0].message == "Disabled"


@pytest.mark.asyncio
async def test_sites_403_empty_errors_array_uses_body_excerpt(
    monkeypatch,
):  # AC-14, REQ-9, DEC-6
    _mock_sites_client(monkeypatch, 403, json.dumps({"errors": []}))
    result = await cwaf_tools.get_account_sites(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 403
    assert result.errors[0].title == "Upstream error"
    assert "errors" in result.errors[0].detail


@pytest.mark.asyncio
async def test_rules_200_empty_errors_array_uses_body_excerpt(
    monkeypatch,
):  # AC-15, REQ-9, DEC-6
    _mock_rules_client(monkeypatch, status=200, body={"errors": []})
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 200
    assert result.errors[0].title == "Upstream error"
    assert '{"errors": []}' in result.errors[0].detail


@pytest.mark.asyncio
async def test_rules_200_without_data_errors_or_res(monkeypatch):  # AC-12, REQ-8
    _mock_rules_client(monkeypatch, status=200, body={"foo": 1})
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 200
    assert result.errors[0].title == "Upstream error"
    assert '"foo"' in result.errors[0].detail


@pytest.mark.asyncio
async def test_rules_200_res_zero_without_data_uses_body_excerpt(
    monkeypatch,
):  # REQ-8, DEC-5
    _mock_rules_client(monkeypatch, status=200, body={"res": 0, "res_message": "OK"})
    result = await cwaf_tools.get_rules_api(1)
    assert isinstance(result, CWAFErrorResponse)
    assert len(result.errors) == 1
    assert result.errors[0].status == 200
    assert result.errors[0].title == "Upstream error"
    assert result.errors[0].code is None
    assert '"res": 0' in result.errors[0].detail
