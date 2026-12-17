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

"""CWAF Tools"""

import json
import os
from datetime import datetime, timezone
from typing import Callable, Optional, List, Union

from dotenv import load_dotenv
from fastmcp import Context
from pydantic import ValidationError

from cwaf_external_mcp.context.context_manager import context_manager
from cwaf_external_mcp.httpclient.aiohttp_client import get_async_client
from cwaf_external_mcp.model.api_error import ApiError
from cwaf_external_mcp.model.attack_analytics_dto import (
    AttackAnalyticsResponse,
    Incident,
    Event,
    IncidentStats,
    InsightsDataApi,
)
from cwaf_external_mcp.model.cwaf_error_response import CWAFErrorResponse
from cwaf_external_mcp.model.cwaf_response import CWAFResponse, Meta
from cwaf_external_mcp.model.policy_dto import Policy, PolicySettings, PolicyConfig
from cwaf_external_mcp.model.rule_dto import Rule, SecurityRuleBlockDurationDetails
from cwaf_external_mcp.model.site import Site
from cwaf_external_mcp.model.site_domain import SiteDomain
from cwaf_external_mcp.utilities.logging import get_logger
from cwaf_external_mcp.utilities.parameters_parser import (
    _coerce_list,
    _to_int,
    _to_bool,
)

load_dotenv()
logger = get_logger(__name__)

BASE_SITES_URL = os.environ.get("BASE_SITES_URL", "https://api.imperva.com/sites-mgmt")
BASE_DOMAINS_URL = os.environ.get(
    "BASE_DOMAINS_URL", "https://api.imperva.com/site-domain-manager"
)
BASE_POLICIES_URL = os.environ.get(
    "BASE_POLICIES_URL", "https://api.imperva.com/policies"
)
BASE_RULES_URL = os.environ.get("BASE_RULES_URL", "https://my.imperva.com/api/prov")
BASE_ANALYTICS_URL = os.environ.get(
    "BASE_ANALYTICS_URL", "https://api.imperva.com/analytics"
)


def _rule_output_keys() -> list[str]:
    """Serialized Rule keys (alias if set, otherwise field name), from the model (REQ-4, DEC-6)."""
    return [f.alias or name for name, f in Rule.model_fields.items()]


def _project_rules(res: CWAFResponse, fields: list[str]) -> None:
    """Project each Rule in res.data to the requested keys plus rule_id, in place.

    REQ-6 / DEC-3: only the requested keys plus rule_id; None values are left out.
    REQ-10: items become plain dicts and res.data is mutated in place so pydantic
    never re-validates them into Rule (which would add defaults like enabled=True).
    """
    keep = {"rule_id", *fields}
    for i, item in enumerate(res.data):
        if isinstance(item, Rule):
            dumped = item.model_dump(by_alias=True, exclude_none=True)
            res.data[i] = {k: v for k, v in dumped.items() if k in keep}


async def get_rules_api(
    account_id: Optional[Union[int, str]],
    context: Optional[Context] = None,
    site_ids: Optional[Union[List[int], str]] = None,
    sub_accounts_ids: Optional[Union[List[int], str]] = None,
    rules_ids: Optional[Union[List[int], str]] = None,
    names: Optional[Union[List[str], str]] = None,
    categories: Optional[Union[List[str], str]] = None,
    page_num: Union[int, str] = 0,
    page_size: Union[int, str] = None,
    fields: Optional[Union[List[str], str]] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    get site domains api

    :param account_id: The ID of the account.
    :param site_ids: list of sites IDs.
    :param sub_accounts_ids: list of sub-accounts IDs.
    :param rules_ids: list of rules IDs.
    :param categories: list of rules categories.
    :param names: list of rules names.
    :param page_num: The page number to fetch.
    :param page_size: The number of items per page.
    :param fields: rule keys to return (list or comma-separated); rule_id is always included.
    """
    logger.info(
        "Fetching rules for account %s, with filters site_ids: %s, subaccount_ids: %s, policies_ids: %s, names: %s, policy_types: %s",
        account_id,
        site_ids,
        sub_accounts_ids,
        rules_ids,
        names,
        categories,
    )

    url = BASE_RULES_URL + "/v3/rules"

    try:
        account_id_n = _to_int(account_id)
        sub_accounts_ids_n = _coerce_list(sub_accounts_ids, int)
        site_ids_n = _coerce_list(site_ids, int)
        rules_ids_n = _coerce_list(rules_ids, int)
        names_n = _coerce_list(names, str)
        categories_n = _coerce_list(categories, str)
        page_num_n = _to_int(page_num)
        page_size_n = _to_int(page_size)
        fields_n = _coerce_list(fields, str)  # REQ-3
    except Exception as e:
        logger.error("Error parsing parameters for get_rules_api: %s", e, exc_info=True)
        return CWAFErrorResponse(
            errors=[
                ApiError(
                    code=400,
                    message="Bad Request",
                    detail="Invalid tool arguments",
                )
            ]
        )

    # REQ-5 / DEC-2: reject unknown field names before any HTTP call
    if fields_n:
        valid_keys = _rule_output_keys()
        unknown = [f for f in fields_n if f not in valid_keys]
        if unknown:
            return CWAFErrorResponse(
                errors=[
                    ApiError(
                        code=400,
                        message="Bad Request",
                        detail=(
                            f"Unknown fields: {', '.join(unknown)}. "
                            f"Valid fields: {', '.join(valid_keys)}"
                        ),
                    )
                ]
            )

    params = {}
    if account_id_n:
        if os.environ.get("USE_CAID_ON_RULES", "true").lower() == "true":
            params["caid"] = account_id_n
        else:
            params["accountId"] = account_id_n
    if page_num_n:
        params["page_num"] = page_num_n
    if page_size_n:
        params["page_size"] = page_size_n
    if site_ids_n:
        params["siteIds"] = ",".join(map(str, site_ids_n))
    if sub_accounts_ids_n:
        params["subAccIds"] = ",".join(map(str, sub_accounts_ids_n))
    if names_n:
        params["names"] = ",".join(names_n)
    if rules_ids_n:
        params["ruleIds"] = ",".join(map(str, rules_ids_n))
    if categories_n:
        params["categories"] = ",".join(categories_n)

    res, _ = await invoke_request_with_pagination_handling(
        url, params, get_rules_from_response, context
    )
    # REQ-7: no fields -> unchanged; REQ-8: error responses pass through unchanged
    if fields_n and isinstance(res, CWAFResponse):
        _project_rules(res, fields_n)
    return res


async def get_polices_of_account_by_filter_api(
    account_id: Optional[Union[int, str]],
    context: Optional[Context] = None,
    site_ids: Optional[Union[List[int], str]] = None,
    sub_accounts_ids: Optional[Union[List[int], str]] = None,
    policies_ids: Optional[Union[List[int], str]] = None,
    policy_types: Optional[Union[List[str], str]] = None,
    extended: Union[bool, str] = True,
    names: Optional[list[str]] = None,
    page_num: Union[int, str] = 0,
    page_size: Union[int, str] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    Fetches the list of policies for a given account by filters.

    :param account_id: The ID of the account.
    :param site_ids: list of sites IDs.
    :param sub_accounts_ids: list of sub-accounts IDs.
    :param policies_ids: list of policies IDs.
    :param policy_types: list of policy types.
    :param extended: whether to fetch extended policy details.
    :param names: list of policies names.
    :param page_num: The page number to fetch.
    :param page_size: The number of items per page.

    :return: A list of dictionaries containing site details.
    """

    url = BASE_POLICIES_URL + "/v3/policies"

    logger.info(
        "Fetching policies for account %s, with filters site_ids: %s, subaccount_ids: %s, policies_ids: %s, names: %s, policy_types: %s",
        account_id,
        site_ids,
        sub_accounts_ids,
        policies_ids,
        names,
        policy_types,
    )

    try:
        account_id_n = _to_int(account_id)
        sub_accounts_ids_n = _coerce_list(sub_accounts_ids, int)
        site_ids_n = _coerce_list(site_ids, int)
        policies_ids_n = _coerce_list(policies_ids, int)
        names_n = _coerce_list(names, str)
        policy_types_n = _coerce_list(policy_types, str)
        extended_n = _to_bool(extended)
        page_num_n = _to_int(page_num)
        page_size_n = _to_int(page_size)
    except Exception as e:
        logger.error(
            "Error parsing parameters for get_polices_of_account_by_filter_api: %s",
            e,
            exc_info=True,
        )
        return CWAFErrorResponse(
            errors=[
                ApiError(
                    code=400,
                    message="Bad Request",
                    detail="Invalid tool arguments",
                )
            ]
        )

    params = {"extended": str(extended_n).lower()}
    if account_id_n:
        params["caid"] = account_id_n
    if page_num_n:
        params["page"] = page_num_n
    if page_size_n:
        params["size"] = page_size_n
    if site_ids_n:
        params["assetIds"] = ",".join(map(str, site_ids_n))
    if sub_accounts_ids_n:
        params["subAccIds"] = ",".join(map(str, sub_accounts_ids_n))
    if names_n:
        params["names"] = ",".join(names_n)
    if policies_ids_n:
        params["policyIds"] = ",".join(map(str, policies_ids_n))
    if policy_types_n:
        params["types"] = ",".join(policy_types_n)

    res, _ = await invoke_request_with_pagination_handling(
        url, params, get_policy_from_response, context
    )
    return res


async def get_site_domains_api(
    account_id: Optional[Union[int, str]],
    context: Optional[Context] = None,
    domain_ids: Optional[Union[List[int], str]] = None,
    site_ids: Optional[Union[List[int], str]] = None,
    names: Optional[Union[List[str], str]] = None,
    page_num: Union[int, str] = 0,
    page_size: Union[int, str] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    get site domains api

    :param account_id: The ID of the account.
    :param site_ids: list of sites IDs.
    :param domain_ids: list of domain IDs.
    :param names: list of domain names.
    :param page_num: The page number to fetch.
    :param page_size: The number of items per page.
    """
    logger.info("Fetching domains for account %s", account_id)

    try:
        account_id_n = _to_int(account_id)
        domain_ids_n = _coerce_list(domain_ids, int)
        site_ids_n = _coerce_list(site_ids, int)
        names_n = _coerce_list(names, str)
        page_num_n = _to_int(page_num)
        page_size_n = _to_int(page_size)
    except Exception as e:
        logger.error(
            "Error parsing parameters for get_site_domains_api: %s", e, exc_info=True
        )
        return CWAFErrorResponse(
            errors=[
                ApiError(
                    code=400,
                    message="Bad Request",
                    detail="Invalid tool arguments",
                )
            ]
        )

    url = BASE_DOMAINS_URL + "/v3/domains"
    params = {}
    if account_id_n:
        params["caid"] = account_id_n
    if site_ids_n:
        params["siteIds"] = ",".join(map(str, site_ids_n))
    if domain_ids_n:
        params["domainIds"] = ",".join(map(str, domain_ids_n))
    if names_n:
        params["names"] = ",".join(names_n)
    if page_num_n:
        params["page"] = page_num_n
    if page_size_n:
        params["size"] = page_size_n
    res, _ = await invoke_request_with_pagination_handling(
        url, params, get_site_domain_from_response, context
    )
    return res


async def get_account_sites(
    account_id: Optional[Union[int, str]],
    context: Optional[Context] = None,
    external_site_ids: Optional[Union[List[int], str]] = None,
    names: Optional[Union[List[str], str]] = None,
    sub_account_ids: Optional[Union[List[int], str]] = None,
    page_num: Union[int, str] = 0,
    page_size: Union[int, str] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    Fetches the list of sites for a given account.

    :param account_id: The ID of the account.
    :param names: list of sites names.
    :param external_site_ids: list of external sites IDs.
    :param sub_account_ids: list of subaccount IDs.
    :param page_num: The page number to fetch.
    :param page_size: The number of items per page.

    :return: A list of dictionaries containing site details.
    """
    logger.info("Fetching sites for account %s", account_id)

    try:
        account_id_n = _to_int(account_id)
        external_site_ids_n = _coerce_list(external_site_ids, int)
        sub_account_ids_n = _coerce_list(sub_account_ids, int)
        names_n = _coerce_list(names, str)
        page_num_n = _to_int(page_num)
        page_size_n = _to_int(page_size)
    except Exception as e:
        logger.error(
            "Error parsing parameters for get_account_sites: %s", e, exc_info=True
        )
        return CWAFErrorResponse(
            errors=[
                ApiError(
                    code=400,
                    message="Bad Request",
                    detail="Invalid tool arguments",
                )
            ]
        )

    params = {}
    if account_id_n:
        params["caid"] = account_id_n
    if page_num_n:
        params["page"] = page_num_n
    if page_size_n:
        params["size"] = page_size_n
    if external_site_ids_n:
        params["siteIds"] = ",".join(map(str, external_site_ids_n))
    if names_n:
        params["names"] = ",".join(names_n)
    if sub_account_ids_n:
        params["subAccIds"] = ",".join(map(str, sub_account_ids_n))

    url = BASE_SITES_URL + "/v3/sites/extended"
    res, _ = await invoke_request_with_pagination_handling(
        url, params, get_site_from_response, context
    )
    return res


_MCP_RESPONSE_SIZE_LIMIT = int(
    os.environ.get("MCP_RESPONSE_SIZE_LIMIT_BYTES", 1_000_000)
)


async def invoke_request_with_pagination_handling(
    url: str,
    params: dict,
    mapper_func: Callable[[dict], SiteDomain | Site | Policy | Rule],
    context: Optional[Context] = None,
) -> tuple[CWAFResponse | CWAFErrorResponse, bool]:
    """Invoke an HTTP GET request with pagination handling."""

    MCP_HEADER_NAME = os.environ.get("MCP_HEADER_NAME", "x-mcp-imperva")

    MCP_HEADER_VALUE = os.environ.get("MCP_HEADER_VALUE", "cwaf-external-mcp")

    HEADERS = {
        "Content-Type": "application/json",
        MCP_HEADER_NAME: MCP_HEADER_VALUE,
    }

    HEADERS.update(context_manager.get_headers())

    try:
        logger.info("calling %s, with params %s", url, params)
        full_data = []
        response = await get_async_client().get(url, headers=HEADERS, params=params)
        logger.info(f"response: {response}")
        # REQ-2: read the body as text first so a non-JSON body can be reported
        body_text = await response.text()
        try:
            data = json.loads(body_text)
        except ValueError:
            logger.warning(
                "Non-JSON response from %s (status %s)", url, response.status
            )
            if not body_text.strip():
                detail = "Empty response body"
                error_text = detail
            else:
                detail = "Response was not JSON: " + _body_excerpt(body_text)
                error_text = _body_excerpt(body_text)
            if context and response.status != 200:
                await context.error(error_text)
            return _upstream_error(response.status, detail), False
        raw_size = len(json.dumps(data))
        logger.info("response from %s, with params %s: %d bytes", url, params, raw_size)
        if raw_size > _MCP_RESPONSE_SIZE_LIMIT:
            logger.warning(
                "Response from %s exceeds MCP size limit (%d > %d bytes). "
                "Returning error to agent.",
                url,
                raw_size,
                _MCP_RESPONSE_SIZE_LIMIT,
            )
            return (
                CWAFErrorResponse(
                    errors=[
                        ApiError(
                            status=413,
                            title="Response too large",
                            detail=(
                                f"The API response is {raw_size:,} bytes which exceeds the "
                                f"{_MCP_RESPONSE_SIZE_LIMIT:,} byte limit. "
                                f"Please narrow your query: use more specific filters, "
                                f"reduce page_size, or set extended=false to exclude "
                                f"policySettings and defaultPolicyConfig."
                            ),
                        )
                    ]
                ),
                False,
            )
        if response.status != 200:
            if context:
                await context.error(data)
            # REQ-1 / REQ-4: mapped errors array, else real status and body start
            return _upstream_error_response(response.status, data, body_text), False
        if not (isinstance(data, dict) and isinstance(data.get("data"), list)):
            # REQ-8, DEC-5: a 200 without a `data` list is an upstream error
            return _upstream_error_response(200, data, body_text), False
        response = data["data"]
        pagination_data = get_pagination_data(data["meta"])
        links = data["links"] if "links" in data else {}
        full_data += [mapper_func(r) for r in response]
        return CWAFResponse(data=full_data, meta=pagination_data, links=links), True
    except Exception as e:
        # REQ-3: full trace stays in the log; tool output names type and message only
        logger.exception("Error invoking %s with params %s", url, params)
        return (
            CWAFErrorResponse(
                errors=[
                    ApiError(
                        status=500,
                        title="internal error",
                        detail=f"{type(e).__name__}: {e}"[:_UPSTREAM_DETAIL_MAX_CHARS],
                    )
                ]
            ),
            False,
        )


_UPSTREAM_DETAIL_MAX_CHARS = 500  # DEC-1


def _body_excerpt(body_text: str) -> str:
    """Return the start of an upstream body, capped at 500 characters (DEC-1)."""
    return (body_text or "")[:_UPSTREAM_DETAIL_MAX_CHARS]


def _upstream_error(status: int, detail: str) -> CWAFErrorResponse:
    """Build the single 'Upstream error' response (REQ-1, REQ-2)."""
    return CWAFErrorResponse(
        errors=[
            ApiError(
                status=status,
                title="Upstream error",
                detail=detail[:_UPSTREAM_DETAIL_MAX_CHARS],
            )
        ]
    )


def _extract_upstream_errors(data) -> Optional[list]:
    """Return the upstream `errors` (or `body.errors`) list, or None if absent (REQ-4).

    An empty list counts as absent, so no error response has zero errors (REQ-9, DEC-6).
    """
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("errors"), list):
        return data["errors"] or None
    body = data.get("body")
    if isinstance(body, dict) and isinstance(body.get("errors"), list):
        return body["errors"] or None
    return None


def _upstream_error_response(status: int, data, body_text: str) -> CWAFErrorResponse:
    """Build the error for a non-200 response or a 200 without a `data` list.

    `errors` array -> each error mapped (REQ-4, REQ-8); 200 with a non-zero MY `res`
    -> one error with code=res (REQ-8); otherwise the real status and body start (REQ-1).
    """
    errors = _extract_upstream_errors(data)
    if errors is not None:
        return CWAFErrorResponse(
            errors=[get_api_error_from_response(r) for r in errors]
        )
    if status == 200 and isinstance(data, dict) and data.get("res"):
        detail = str(data.get("res_message") or "")
        debug_info = data.get("debug_info")
        reason = debug_info.get("reason") if isinstance(debug_info, dict) else None
        if reason:
            detail = f"{detail}: {reason}" if detail else str(reason)
        return CWAFErrorResponse(
            errors=[
                ApiError(
                    status=200,
                    title="Upstream error",
                    code=data["res"],
                    detail=detail[:_UPSTREAM_DETAIL_MAX_CHARS],
                )
            ]
        )
    return _upstream_error(status, _body_excerpt(body_text))


def get_pagination_data(pagination_data):
    """Get pagination data from response metadata."""
    return Meta(
        page=pagination_data["page"] if "page" in pagination_data else None,
        size=pagination_data["size"] if "size" in pagination_data else None,
        totalElements=(
            pagination_data["totalElements"]
            if "totalElements" in pagination_data
            else None
        ),
        totalPages=(
            pagination_data["totalPages"] if "totalPages" in pagination_data else None
        ),
    )


def get_rules_from_response(r: dict) -> Rule:
    """Convert response dictionary to Rule object."""
    return Rule(
        rule_id=r["rule"]["rule_id"],
        site_id=r["site_id"],
        account_id=r["account_id"],
        name=r["rule"]["name"],
        action=r["rule"]["action"],
        enabled=r["rule"]["enabled"],
        filter=r["rule"]["filter"] if "filter" in r["rule"] else None,
        dc_id=r["rule"]["dcId"] if "dcId" in r["rule"] else None,
        overrideWafRule=(
            r["rule"]["overrideWafRule"] if "overrideWafRule" in r["rule"] else None
        ),
        overrideWafAction=(
            r["rule"]["overrideWafAction"] if "overrideWafAction" in r["rule"] else None
        ),
        rate_interval=(
            r["rule"]["rateInterval"] if "rateInterval" in r["rule"] else None
        ),
        rate_context=r["rule"]["rateContext"] if "rateContext" in r["rule"] else None,
        to_url=r["rule"]["to"] if "to" in r["rule"] else None,
        from_url=r["rule"]["from"] if "from" in r["rule"] else None,
        response_code=(
            r["rule"]["responseCode"] if "responseCode" in r["rule"] else None
        ),
        port_forwarding_value=(
            r["rule"]["portForwardingValue"]
            if "portForwardingValue" in r["rule"]
            else None
        ),
        port_forwarding_context=(
            r["rule"]["portForwardingContext"]
            if "portForwardingContext" in r["rule"]
            else None
        ),
        multiple_deletions=(
            r["rule"]["multipleDeletions"] if "multipleDeletions" in r["rule"] else None
        ),
        rewrite_existing=(
            r["rule"]["rewriteExisting"] if "rewriteExisting" in r["rule"] else None
        ),
        add_missing=r["rule"]["addMissing"] if "addMissing" in r["rule"] else None,
        rewrite_name=r["rule"]["rewriteName"] if "rewriteName" in r["rule"] else None,
        # REQ-12 / REQ-13 / DEC-5: missing or wrongly typed keys leave the field None
        sendNotifications=_value_if_type(r["rule"].get("sendNotifications"), bool),
        blockDurationDetails=_block_duration_details_or_none(
            r["rule"].get("blockDurationDetails")
        ),
        error_response_data=_value_if_type(r["rule"].get("errorResponseData"), str),
        error_response_format=_value_if_type(r["rule"].get("errorResponseFormat"), str),
    )


def _value_if_type(value, expected_type: type):
    """Return value if it is of expected_type, else None (REQ-13)."""
    return value if isinstance(value, expected_type) else None


def _block_duration_details_or_none(
    value,
) -> Optional[SecurityRuleBlockDurationDetails]:
    """Return value as SecurityRuleBlockDurationDetails, or None if invalid or empty.

    Empty means no known sub-field has a value, e.g. {} or only unknown keys
    (REQ-13, F6).
    """
    if not isinstance(value, dict):
        return None
    try:
        details = SecurityRuleBlockDurationDetails.model_validate(value)
    except ValidationError:
        return None
    return details if details.model_dump(exclude_none=True) else None


def get_site_domain_from_response(r: dict) -> SiteDomain:
    """Convert response dictionary to SiteDomain object."""
    return SiteDomain(
        id=r["id"],
        name=r["domain"],
        status=r["status"],
        site_id=r["siteId"],
        creation_date=(
            datetime.fromtimestamp(r["creationDate"] / 1000, tz=timezone.utc)
        ).strftime("%Y-%m-%d %H:%M:%S"),
        aRecords=r["arecords"] if "arecords" in r else None,
        cname=r["cname"],
    )


def get_api_error_from_response(r: dict) -> ApiError:
    """Convert response dictionary to APiError object."""
    return ApiError(
        code=(r["code"] if "code" in r else None),
        message=r["message"] if "message" in r else None,
        status=(r["status"] if "status" in r else None),
        title=(r["title"] if "title" in r else None),
        detail=(r["detail"] if "detail" in r else None),
    )


def get_policy_from_response(r: dict) -> Policy:
    """Convert response dictionary to Site object."""
    return Policy(
        id=r["id"],
        policyType=r["policyType"],
        name=r["name"],
        accountId=r["accountId"],
        enabled=r["enabled"],
        description=r["description"],
        lastModified=r["lastModified"],
        lastModifiedBy=r["lastModifiedBy"],
        policySettings=(
            get_policy_settings_from_response(r["policySettings"])
            if "policySettings" in r and r["policySettings"] is not None
            else None
        ),
        defaultPolicyConfig=(
            get_default_policy_config_from_response(r["defaultPolicyConfig"])
            if "defaultPolicyConfig" in r and r["defaultPolicyConfig"] is not None
            else None
        ),
        assetsIds=r["assetsIds"],
        subaccountIds=r["subaccountIds"],
    )


def get_policy_settings_from_response(policy_settings: list) -> list[PolicySettings]:
    """Convert response dictionary to PolicySettings object."""
    return [
        PolicySettings(
            id=r["id"],
            policyId=r["policyId"],
            settingsAction=r["settingsAction"],
            policySettingType=r["policySettingType"],
            data=r["data"] if "data" in r else None,
            policyDataExceptions=(
                r["policyDataExceptions"] if "policyDataExceptions" in r else None
            ),
        )
        for r in policy_settings
    ]


def get_default_policy_config_from_response(policy_config: list) -> list[PolicyConfig]:
    """Convert response dictionary to PolicyConfig object."""
    return [
        PolicyConfig(
            id=r["id"],
            policyId=r["policyId"],
            accountId=r["accountId"],
            assetType=r["assetType"],
        )
        for r in policy_config
    ]


async def invoke_analytics_get_request(
    url: str,
    params: dict,
    context: Optional[Context] = None,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """Invoke an HTTP GET request to the Attack Analytics API (non-paginated)."""

    MCP_HEADER_NAME = os.environ.get("MCP_HEADER_NAME", "x-mcp-imperva")
    MCP_HEADER_VALUE = os.environ.get("MCP_HEADER_VALUE", "cwaf-external-mcp")
    HEADERS = {
        "Content-Type": "application/json",
        MCP_HEADER_NAME: MCP_HEADER_VALUE,
    }
    HEADERS.update(context_manager.get_headers())

    try:
        logger.info("calling %s, with params %s", url, params)
        response = await get_async_client().get(url, headers=HEADERS, params=params)
        data = await response.json(content_type=None)
        logger.info("response from %s: %s", url, data)
        if response.status != 200:
            if context:
                await context.error(data)
            error_detail = data.get("message", str(data)) if isinstance(data, dict) else str(data)
            return CWAFErrorResponse(
                errors=[
                    ApiError(
                        status=response.status,
                        title="Attack Analytics API error",
                        detail=error_detail,
                    )
                ]
            )
        return AttackAnalyticsResponse(data=data)
    except Exception:
        logger.exception("Error invoking %s with params %s", url, params)
        return CWAFErrorResponse(
            errors=[
                ApiError(
                    status=500,
                    title="internal error",
                    detail="",
                )
            ]
        )


async def get_incidents_api(
    account_id: Union[int, str],
    context: Optional[Context] = None,
    from_timestamp: Optional[Union[int, str]] = None,
    to_timestamp: Optional[Union[int, str]] = None,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve a list of Attack Analytics incidents for an account.

    :param account_id: Account ID (required).
    :param from_timestamp: Earliest time boundary in milliseconds since epoch (optional).
    :param to_timestamp: Latest time boundary in milliseconds since epoch (optional).
    """
    logger.info("Fetching incidents for account %s", account_id)

    try:
        account_id_n = _to_int(account_id)
        from_ts_n = _to_int(from_timestamp)
        to_ts_n = _to_int(to_timestamp)
    except Exception as e:
        logger.error("Error parsing parameters for get_incidents_api: %s", e, exc_info=True)
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="Invalid tool arguments")]
        )

    if not account_id_n:
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="account_id is required")]
        )

    # Auto-convert seconds to milliseconds if timestamp looks like seconds (< 1e11)
    if from_ts_n and from_ts_n < 100_000_000_000:
        from_ts_n *= 1000
    if to_ts_n and to_ts_n < 100_000_000_000:
        to_ts_n *= 1000

    params = {"caid": account_id_n}
    if from_ts_n:
        params["from_timestamp"] = from_ts_n
    if to_ts_n:
        params["to_timestamp"] = to_ts_n

    url = BASE_ANALYTICS_URL + "/v1/incidents"
    return await invoke_analytics_get_request(url, params, context)


async def get_incident_sample_events_api(
    account_id: Union[int, str],
    incident_id: str,
    context: Optional[Context] = None,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve a sampling of events for a specific incident.

    :param account_id: Account ID (required).
    :param incident_id: The incident UUID (required).
    """
    logger.info("Fetching sample events for incident %s", incident_id)

    try:
        account_id_n = _to_int(account_id)
    except Exception as e:
        logger.error("Error parsing parameters for get_incident_sample_events_api: %s", e, exc_info=True)
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="Invalid tool arguments")]
        )

    if not account_id_n:
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="account_id is required")]
        )
    if not incident_id:
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="incident_id is required")]
        )

    params = {"caid": account_id_n}
    url = BASE_ANALYTICS_URL + f"/v1/incidents/{incident_id}/sample-events"
    return await invoke_analytics_get_request(url, params, context)


async def get_incident_stats_api(
    account_id: Union[int, str],
    incident_id: str,
    context: Optional[Context] = None,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve full details/statistics for a specific incident.

    :param account_id: Account ID (required).
    :param incident_id: The incident UUID (required).
    """
    logger.info("Fetching stats for incident %s", incident_id)

    try:
        account_id_n = _to_int(account_id)
    except Exception as e:
        logger.error("Error parsing parameters for get_incident_stats_api: %s", e, exc_info=True)
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="Invalid tool arguments")]
        )

    if not account_id_n:
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="account_id is required")]
        )
    if not incident_id:
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="incident_id is required")]
        )

    params = {"caid": account_id_n}
    url = BASE_ANALYTICS_URL + f"/v1/incidents/{incident_id}/stats"
    return await invoke_analytics_get_request(url, params, context)


async def get_insights_api(
    account_id: Union[int, str],
    context: Optional[Context] = None,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve the list of insights (recommended actions) for an account.

    :param account_id: Account ID (required).
    """
    logger.info("Fetching insights for account %s", account_id)

    try:
        account_id_n = _to_int(account_id)
    except Exception as e:
        logger.error("Error parsing parameters for get_insights_api: %s", e, exc_info=True)
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="Invalid tool arguments")]
        )

    if not account_id_n:
        return CWAFErrorResponse(
            errors=[ApiError(status=400, title="Bad Request", detail="account_id is required")]
        )

    params = {"caid": account_id_n}
    url = BASE_ANALYTICS_URL + "/v1/insights"
    return await invoke_analytics_get_request(url, params, context)


def get_site_from_response(r: dict) -> Site:
    """Convert response dictionary to Site object."""
    return Site(
        id=r["id"],
        name=r["name"],
        isDefaultSite=r["isDefaultSite"] if "isDefaultSite" in r else None,
        accountId=r["accountId"],
        refId=r["refId"] if "refId" in r else None,
        cloud=r["cloud"] if "cloud" in r else None,
        active=r["active"],
        cnames=r["cname"] if "cname" in r else None,
        siteStatus=r["siteStatus"] if "siteStatus" in r else None,
        creationTime=(
            datetime.fromtimestamp(r["creationTime"] / 1000, tz=timezone.utc)
        ).strftime("%Y-%m-%d %H:%M:%S"),
        attributes=r["attributes"] if "attributes" in r else None,
        type=r["type"],
        deploymentKeys=r["deploymentKeys"] if "deploymentKeys" in r else None,
    )
