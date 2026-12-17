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

"""MCP server Tools"""

import os
import sys
import threading
from typing import Optional, Union, List

from dotenv import load_dotenv
from fastmcp import FastMCP, Context
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from prometheus_client import start_http_server

from cwaf_external_mcp.auth.auth_factory import create_auth_from_config
from cwaf_external_mcp.httpclient.connection_pool_metrics import (
    poll_connection_pool_metrics,
)
from cwaf_external_mcp.mcp_tools.cwaf_tools import (
    get_account_sites,
    get_site_domains_api,
    get_polices_of_account_by_filter_api,
    get_rules_api,
    get_incidents_api,
    get_incident_sample_events_api,
    get_incident_stats_api,
    get_insights_api,
)
from cwaf_external_mcp.model.attack_analytics_dto import AttackAnalyticsResponse
from cwaf_external_mcp.model.cwaf_error_response import CWAFErrorResponse
from cwaf_external_mcp.model.cwaf_response import CWAFResponse
from cwaf_external_mcp.utilities.logging import get_logger

load_dotenv()

logger = get_logger(__name__)

if os.environ.get("PROMETHEUS_CLIENT_ENABLED", "false").lower() == "true":
    start_http_server(
        int(os.environ.get("PROMETHEUS_PORT", "9050")),
        addr=os.environ.get("HTTP_HOST", "127.0.0.1"),
    )

SERVER_PORT = int(os.environ.get("SERVER_PORT", "8050"))


# Create an MCP server
cwaf_mcp = FastMCP(name="Cloud WAF Tools")

MY_routes = ["get_rules_of_account_tool"]


@cwaf_mcp.custom_route("/health", methods=["GET"])
async def health_check(request: Request) -> PlainTextResponse:
    """Health check endpoint to verify the server is running."""
    return PlainTextResponse("OK")


@cwaf_mcp.tool()
async def get_rules_of_account_tool(
    context: Context,
    account_id: Optional[Union[int, str]],
    site_ids: Optional[Union[List[int], str]] = None,
    sub_accounts_ids: Optional[Union[List[int], str]] = None,
    rules_ids: Optional[Union[List[int], str]] = None,
    categories: Optional[Union[List[str], str]] = None,
    names: Optional[Union[List[str], str]] = None,
    page_num: Optional[Union[int, str]] = None,
    page_size: Optional[Union[int, str]] = None,
    fields: Optional[Union[List[str], str]] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    Fetches the custom rules details associated with the sites under the given account.
    The supported type of rules are:
        rate rules, security rules, forward rules, redirect rules, rewrite rules

    Parameters:
        account_id (int): Unique identifier of the account to fetch rules for. Unlike the other tools in this server,
                this endpoint requires account_id to be passed explicitly, even when the account in context is the
                main account associated with the used API_ID. Leaving it empty/null for the main account causes a
                server error (e.g. ERROR_3015 / HTTP 500) on this endpoint specifically; always resolve and pass the
                numeric account_id. (Optional in schema, but effectively required in practice)
        site_ids (list of numbers): list of sites IDs, only rules assigned to sites with those IDs will retrieve, if it exists (Optional)
        rules_ids (list of numbers): list of rules IDs, only rules with those IDs will retrieve, if it exists (Optional)
        sub_accounts_ids (list of numbers): list of subaccounts IDs, only rules assigned to sites under those subaccounts will retrieve, if it exists. (Optional)
        names (list of strings): list of rules names, only rules with those names will retrieve, if it exists. (Optional)
        categories (list of strings): list of rules categories, only rules with those types will retrieve, if it exists. possible values are "WafOverride","WafOverride","RewriteResponse","SimplifiedRedirect","Security","Rates","Rewrite","Redirect". (Optional)
        page_num (int) Optional: The page number to fetch. Defaults to 0.
        page_size (int) Optional: The number of items per page. Defaults to 100
        fields (list of strings or comma-separated string) Optional: return only these keys of each rule (rule_id is always included).
                Valid names are the rule keys listed under Rule below (use "to"/"from" for redirect rules). An unknown name returns a 400 error.
                Overview example: ["name","site_id","action","enabled","filter"]. Omit to get every field.
        For large accounts, use fields and/or a smaller page_size to keep the response small.

    Returns:
        On success: CWAFResponse: an object with the following properties:
            data: a list of Rules objects, if there are no rules associated with the site, an empty list will be returned:
                  For each rule type, a different set of properties is available; fields that don't apply to a rule's type
                  (or have no value) are omitted from the output:
                Rule:{
                    rule_id: int --> The unique identifier for the rule.
                    site_id: int --> The unique identifier for the site that this rule assigned to.
                    account_id: int --> The unique identifier for the account that the site that this rule assigned to belongs.
                    name: str --> The name of the rule.
                    action: str --> The action to be taken when the rule matches (e.g., "ALLOW", "BLOCK", "REDIRECT", for security rules, and "rewrite url", "rewrite header" ... for delivery rule).
                    enabled: bool = True  --> Indicates whether the rule is currently enabled. Defaults to True.
                    filter: str --> Optional filter expression for the rule. This is used to match specific conditions. (can exists on all rule types)
                    dc_id: int --> The ID of the data center where the rule is applied. (only exists on ForwardRule)
                    overrideWafRule: str --> The WAF rule to override. (only exists on OverrideWafRule)
                    overrideWafAction: str --> The action to take when overriding the WAF rule. (only exists on OverrideWafRule)
                    rate_interval: int --> The time interval for rate limiting in seconds. (only exists on RatesRule)
                    rate_context:str --> The context for the rate limiting rule. (only exists on RatesRule)
                    to: str --> The URL to redirect to. (only exists on RedirectRule)
                    from: str --> The URL to redirect from. (only exists on RedirectRule)
                    response_code: int --> The HTTP response code to return for the redirect. (only exists on RedirectRule)
                    port_forwarding_value: str --> The port forwarding value for the rule. (only exists on RewritePortRule)
                    port_forwarding_context: str --> The context for the port forwarding rule. (only exists on RewritePortRule)
                    multiple_deletions: bool --> Indicates whether multiple deletions are allowed for the rewrite rule. (only exists on RewriteRule)
                    rewrite_existing: bool --> Indicates whether existing rules should be rewritten. (only exists on RewriteRule)
                    add_missing: bool --> Indicates whether missing rules should be added. (only exists on RewriteRule)
                    rewrite_name: bool --> The name of the rewrite rule. (only exists on RewriteRule)
                    sendNotifications: bool --> Indicates whether notifications should be sent when the rule is triggered. (only exists on SecurityRule)
                    blockDurationDetails: SecurityRuleBlockDurationDetails --> Details about the block duration for security rules. (only exists on SecurityRule)
                    error_response_data: str --> The data for the custom error response. (only exists on CustomErrorResponseRule)
                    error_response_format: str --> The format of the custom error response. (only exists on CustomErrorResponseRule)
                }
                SecurityRuleBlockDurationDetails object is used to define the block duration for security rules:
                        SecurityRuleBlockDurationDetails:{
                                blockRandomizedDurationMaxValue: int --> The maximum value for randomized block duration in seconds.
                                blockRandomizedDurationMinValue: int --> The minimum value for randomized block duration in seconds.
                                blockFixedDurationValue: int --> The fixed value for block duration in seconds.
                                blockDurationPeriodType: str --> The type of block duration period ("randomized" or "fixed").
                        }
            meta: Meta object containing pagination information:
                Meta:{
                    size: int --> The number of items per page.
                    page: int --> The current page number.
                    totalElements: int --> The total number of elements across all pages. (only available when all_pages is True)
                    totalPages: int --> The total number of pages available. (only available when all_pages is True)
                }

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] = None --> A detailed description of the error, if available.
                source: Optional[str] = None --> The source of the error, if applicable.
            }
            Note: detail may contain the start of Imperva's response (up to 500 characters) or the exception type and message;
            status may be 200 when Imperva answered an error with HTTP 200 or with a body that was not valid JSON (treat any ApiError as a failure).
    """
    return await get_rules_api(
        account_id=account_id,
        site_ids=site_ids,
        sub_accounts_ids=sub_accounts_ids,
        rules_ids=rules_ids,
        categories=categories,
        names=names,
        page_num=page_num,
        page_size=page_size,
        fields=fields,
        context=context,
    )


@cwaf_mcp.tool()
async def get_polices_of_account_by_filter_tool(
    context: Context,
    account_id: Optional[Union[int, str]],
    site_ids: Optional[Union[List[int], str]] = None,
    sub_accounts_ids: Optional[Union[List[int], str]] = None,
    policies_ids: Optional[Union[List[int], str]] = None,
    policy_types: Optional[Union[List[str], str]] = None,
    extended: Union[bool, str] = True,
    names: Optional[Union[List[str], str]] = None,
    page_num: Optional[Union[int, str]] = None,
    page_size: Optional[Union[int, str]] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    Fetches all policies of a given account.

    Parameters:
        account_id (int): Unique identifier of the sub-account, if the account in context is the main account associated to the used API_ID this field MUST be empty (Optional)
        site_ids (list of numbers): list of sites IDs, only policies assigned to sites with those IDs will retrieve, if it exists (Optional)
        policies_ids (list of numbers): list of policies IDs, only policies with those IDs will retrieve, if it exists (Optional)
        sub_accounts_ids (list of numbers): list of subaccounts IDs, only policies allowed by those subaccounts will retrieve, if it exists. (Optional)
        names (list of strings): list of policies names, only policies with those names will retrieve, if it exists. (Optional)
        policy_types (list of strings): list of policy types, only policies with those types will retrieve, if it exists. possible values are "WAF_RULES", "ACL", "WHITELIST". (Optional)
        extended (bool): whether to retrieve the full policy details, or only the basic information (without the policySettings and defaultPolicyConfig fields). Defaults to True. (Optional)
        page_num (int) Optional: The page number to fetch. Default to 0.
        page_size (int) Optional: The number of items per page. Defaults to 20, max 100.

    Returns:
        On success: CWAFResponse: an object with the following properties:
        data: a list of Policy objects (described below), if there are no rules associated with the site, an empty list will be returned
        meta: Meta object containing pagination information:
            Meta:{
                size: int --> The number of items per page.
                page: int --> The current page number.
                totalElements: int --> The total number of elements across all pages.
                totalPages: int --> The total number of pages available.
            }
        links: dict --> An object containing pagination links (if applicable).
            Policy: {
                id: int --> The unique identifier for the policy.
                name: str --> The policy name.
                description: str --> A brief description of the policy.
                enabled: bool --> Indicates whether the policy is currently enabled.
                accountId: int --> The unique identifier of the account to which the policy belongs.
                policyType: str --> The type of the policy, possible values are "WAF_RULES", "ACL", "WHITELIST"
                lastModifiedBy: str --> The user who last modified the policy.
                lastModified: int --> The timestamp of the last modification in milliseconds since epoch.
                defaultPolicyConfig: list of PolicyConfig objects --> if this is not the default policy this will be an empty list.
                policySettings: List of PolicySetting objects --> The settings of the policy. (will be different for each policy type, for example, ACL policies will have a list of ACL rules, WAF policies will have a list of WAF rules, etc.)
                assetsIds: List of int --> The list of site IDs to which the policy is attached. (if the assetsIds parameter was given in the request, this list will contain only the site IDs that match the given site_ids).
                subaccountIds: List of int --> The list of subaccount IDs that can use this policy. (if all subaccounts can use this policy, this list will contain only the '*' value).
            }
            PolicyConfig: {
                id: int --> The unique identifier for the policy configuration. (you can ignore it)
                policyId: str --> The unique identifier of the default policy.
                accountId: int --> The unique identifier of the account to which the policy belongs.
                assetType: str --> the asset type, will always be 'WEBSITE' for now.
            }
            PolicySetting: {
                id: int --> The unique identifier for the policy setting.
                policyId: int --> The unique identifier of the policy to which the setting belongs.
                settingsAction: str --> The action to be taken for the setting, possible values are "ALLOW", "BLOCK", "MASK", "IGNORE", "BLOCK_IP", "BLOCK_USER", "ALERT".
                policySettingType: str --> The type of the policy setting.
                                           possible values for "WAF_RULES" are: [
                                                "REMOTE_FILE_INCLUSION" --> Detect attempts to manipulate the application into downloading and sometimes also executing a file from a remote location,
                                                "ILLEGAL_RESOURCE_ACCESS" --> Detect attempts to access Vulnerable or Administrative pages, or view or execute System Files. This is commonly done using URL guessing, Directory Traversal, or Command Injection techniques,
                                                "CROSS_SITE_SCRIPTING" --> Detect attempts to run malicious code on your website visitor's browsers,
                                                "SQL_INJECTION" --> Detect attempts to manipulate the logic of SQL statements executed by the web application against the database,
                                                "RESP_DATA_LEAK --> is Sensitive Information Leakage, Scans responses to detect sensitive information (credit card details) that is being served to end users
                                           ]
                                           possible values for "ACL" and "WHITELIST" are: ["IP","URL","GEO"].
                data: list of PolicySettingData objects --> The data associated with the policy setting, this will be different for each policy type, for example, ACL policies will have a list URLs, WHITELIST policies will have a list of IPs.
                                                            PolicySettingData is not available for "WAF_RULES" policy type.
                policyDataExceptions: list of PolicyDataException objects --> The exceptions for the policy setting, this will be different for each policy type, for example, ACL policies will have a list of URLs, WHITELIST policies will have a list of IPs.
            }
            PolicySettingData: {
                urls: list of UrlsDto --> The URLs associated with the policy setting. available only for "ACL" policy type.
                ips: list of str --> The IPs associated with the policy setting.
                geo: GeoDto --> The geographical location associated with the policy setting. available only for "ACL" policy type.
            }
            UrlsDto: {
                UrlPattern: str --> The URL pattern associated with the policy setting. possible values are "CONTAINS", "NOT_SUFFIX", "NOT_PREFIX","SUFFIX","PREFIX","NOT_CONTAINS","NOT_EQUALS","EQUALS"
                url: str --> The URL associated with the policy setting.
            }
            GeoDto: {
                continents : list of str --> The continents associated with the policy setting.
                countries: list of str --> The countries associated with the policy setting.
            }
            policyDataExceptions: {
                id: int --> The unique identifier for the policy data exception.
                policySettingId: int --> The unique identifier of the policy setting to which the exception belongs.
                data: list of ExceptionData objects --> The Filter/s of the exception.
                comment : str --> A comment describing the exception.
                lastModified: str --> The date (UTC) of the last modification since field.
                lastModifiedBy : str --> The user who last modified the exception.
                exceptionAssetMapping - list of ExceptionAssetMapping objects --> The asset mapping of the exception.
            }
            ExceptionData: {
                ExceptionType: str --> The type of the exception, possible values are "USER_AGENT", "HTTP_PARAM", "SITE_ID","URL_CONTAINS","CLIENT_ID","URL_NOT_SUFFIX","URL_NOT_PREFIX",
                                       "URL_SUFFIX","URL_PREFIX","URL_NOT_CONTAINS","URL_NOT_EQUALS","URL","IP","GEO"
                values: list of str --> Values of the exception vary based on the exceptionType parameter.
            }
            ExceptionAssetMapping: {
                id: int --> The unique identifier for the exception asset mapping.
                policyDataExceptionsId: int --> The unique identifier of the policy data exception to which the asset mapping belongs.
                assetId: int --> The unique identifier of the asset to which the exception applies. (e.g., site ID)
                assetType: str --> The type of the asset, currently only "WEBSITE" is supported.
            }

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] = None --> A detailed description of the error, if available.
                source: Optional[str] = None --> The source of the error, if applicable.
            }
            Note: detail may contain the start of Imperva's response (up to 500 characters) or the exception type and message;
            status may be 200 when Imperva answered an error with HTTP 200 or with a body that was not valid JSON (treat any ApiError as a failure).
    """
    return await get_polices_of_account_by_filter_api(
        account_id=account_id,
        site_ids=site_ids,
        sub_accounts_ids=sub_accounts_ids,
        policies_ids=policies_ids,
        policy_types=policy_types,
        extended=extended,
        names=names,
        page_num=page_num,
        page_size=page_size,
        context=context,
    )


@cwaf_mcp.tool()
async def get_domains_by_filters_tool(
    context: Context,
    account_id: Optional[Union[int, str]],
    domain_ids: Optional[Union[List[int], str]] = None,
    site_ids: Optional[Union[List[int], str]] = None,
    names: Optional[Union[List[str], str]] = None,
    page_num: Optional[Union[int, str]] = None,
    page_size: Optional[Union[int, str]] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    Fetches the domains associated with a specific site under a given account.
    To get a single domain details provide the domain ID, or the domain name.
    Use the most effective filter according to the context, for example, if you have the domain ID use it; if you have the domain name use it.
    If you get an empty list, it means that the domain does not exist, or you do not have access to it, avoid getting all domains and filter on your side.
    Terminology: CloudWAF site can have multiple domains; Domains that do not match the site name are sometimes referred to as CNAME reuse domains, alternative domains, or vanity domains.

    Parameters:
        account_id (int): Unique identifier of the sub-account, if the account in context is the main account associated to the used API_ID this field MUST be empty (Optional)
        site_ids: (list of numbers) list of sites IDs.
        domain_ids: (list of numbers) list of domain IDs.
        names: (list of strings) list of domain names.
        page_num (number) Optional: The page number to fetch. Defaults to 0.
        page_size (number) Optional: The number of items per page. Defaults to 10, valid values are 10,25,50,100.

    Returns:
        On success: CWAFResponse: an object with the following properties:
            data: a list of SiteDomain objects, if there are no domains associated with the site, an empty list will be returned:
                SiteDomain:{
                    name: str --> The domain name.
                    id: int --> The unique identifier for the domain.
                    status: str --> The current status of the domain. Possible values include "UNKNOWN", "NOT_CONFIGURED", and "CONFIGURED".
                    creation_date: str --> The date (UTC) when the domain was created.
                    aRecords: str --> The A records associated with the domain, only applicable for Apex domains.
                    cname: str --> The CNAME record of Imperva that this domain should use (only applicable for sub-domain, Note: this is not the domain of the site)
                }
            meta: Meta object containing pagination information:
                Meta:{
                    size: int --> The number of items per page. [max: 500, default: 20]
                    page: int --> The current page number.
                    totalElements: int --> The total number of elements across all pages.
                    totalPages: int --> The total number of pages available.
                }
            links: dict --> Additional links related to the response, if any.
                   available links:
                    - self: The URL to the current resource.
                    - first: The URL to the first page of results.
                    - last: The URL to the last page of results.
                    - next: The URL to the next page of results, if available.
                    - prev: The URL to the previous page of results, if available.

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: str --> A detailed description of the error, if available.
                source: str --> The source of the error, if applicable.
            }
            Note: detail may contain the start of Imperva's response (up to 500 characters) or the exception type and message;
            status may be 200 when Imperva answered an error with HTTP 200 or with a body that was not valid JSON (treat any ApiError as a failure).
    """
    return await get_site_domains_api(
        account_id=account_id,
        site_ids=site_ids,
        domain_ids=domain_ids,
        names=names,
        page_num=page_num,
        page_size=page_size,
        context=context,
    )


@cwaf_mcp.tool()
async def get_sites_details_of_a_given_account_tool(
    context: Context,
    account_id: Optional[Union[int, str]],
    site_ids: Optional[Union[List[int], str]] = None,
    names: Optional[Union[List[str], str]] = None,
    sub_account_ids: Optional[Union[List[int], str]] = None,
    page_num: Optional[Union[int, str]] = None,
    page_size: Optional[Union[int, str]] = None,
) -> CWAFResponse | CWAFErrorResponse:
    """
    Fetches the list of sites for a given account.
    To get a single site details provide the site Id or the site name.
    Use the most effective filter according to the context, for example, if you have the site ID use it; if you have the site name use it;
    If you get an empty list, it means that the site does not exist, or you do not have access to it, avoid getting all sites and filter on your side.
    Terminology: The site name is not always the domain name, to get the list of domains use the domains_get_domains_of_specific_site_tool.

    Parameters:
        account_id (int): Unique identifier of the sub-account, if the account in context is the main account associated to the used API_ID this field MUST be empty (Optional)
        names (list of strings): list of sites names, only sites with those names will retrieve, if exists. (Optional)
        site_ids (list of numbers): list of external sites IDs, only sites with those IDs will retrieve, if exists (Optional)
        sub_account_ids (list of numbers): list of sub-account IDs. Adds the sites of these sub-accounts to the sites of the caller's own account
            (it is not an "only these sub-accounts" filter). To list only one sub-account's sites, set account_id to that sub-account instead.
            Imperva may ignore sub_account_ids when the API key lacks permission to manage sub-accounts. (Optional)
        page_num (int) Optional: The page number to fetch. Defaults to 0.
        page_size (int) Optional: The number of items per page. Defaults to 10, valid values are 10,25,50,100.

    Returns:
        On success: CWAFResponse: an object with the following properties:
            data: a list of Site objects:
                Site:{
                    name: str --> The site name. (the site name is not always the domain name, to get the list of domains use the appropriate tool)
                    id: int --> The unique identifier for the site.
                    accountId: int --> The unique identifier of the account to which the site belongs.
                    type: str --> The type of the site (e.g., "CWAF" or "LOACL").
                    refId: Optional[str] = None --> An optional external reference identifier for the site.
                    active: bool --> Indicates whether the site is currently active.
                    cnames: str --> The CNAME record customer required to put on the domains of the site to pass traffic to Imperva CWAF. (Note: this is not the domain of the site)
                    attributes: Optional[dict[str, str]] = None --> Optional key-value pairs for storing additional site-specific metadata.
                    creationTime: str --> The timestamp in milliseconds since epoch, indicating when the site was created.
                    siteStatus: Optional[str] = None --> The current status of the site, such as "CONFIGURED", "NOT_CONFIGURED", "PARTIALLY_CONFIGURED.
                }
            meta: Meta object containing pagination information:
                Meta:{
                    size: int --> The number of items per page. [supported values are 10,25,50,100]
                    page: int --> The current page number.
                    totalElements: int --> The total number of elements across all pages.
                    totalPages: int --> The total number of pages available.
                }
            links: dict --> Additional links related to the response, if any.
                   available links:
                    - self: The URL to the current resource.
                    - first: The URL to the first page of results.
                    - last: The URL to the last page of results.
                    - next: The URL to the next page of results, if available.
                    - prev: The URL to the previous page of results, if available.

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] = None --> A detailed description of the error, if available.
                source: Optional[str] = None --> The source of the error, if applicable.
            }
            Note: detail may contain the start of Imperva's response (up to 500 characters) or the exception type and message;
            status may be 200 when Imperva answered an error with HTTP 200 or with a body that was not valid JSON (treat any ApiError as a failure).
    """
    return await get_account_sites(
        account_id=account_id,
        names=names,
        external_site_ids=site_ids,
        sub_account_ids=sub_account_ids,
        page_num=page_num,
        page_size=page_size,
        context=context,
    )


@cwaf_mcp.tool()
async def get_incidents_tool(
    context: Context,
    account_id: Union[int, str],
    from_timestamp: Optional[Union[int, str]] = None,
    to_timestamp: Optional[Union[int, str]] = None,
    days_back: Optional[int] = None,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve a list of Attack Analytics incidents for an account during a specified time period.

    Parameters:
        account_id (int): Unique identifier of the account to operate on. (Required)
        days_back (int): Optional. Number of days to look back from now. Use this instead of
            from_timestamp/to_timestamp when the user asks for "last N days" or "last N hours".
            Example: days_back=7 returns incidents from the last 7 days.
            days_back=30 returns incidents from the last 30 days.
        from_timestamp (int): Optional. Earliest time boundary, specified as number of milliseconds
            since midnight 1970 (UNIX time * 1000). Ignored if days_back is provided.
            If omitted, returns all available incidents.
        to_timestamp (int): Optional. Latest time boundary, specified as number of milliseconds
            since midnight 1970 (UNIX time * 1000). Ignored if days_back is provided.

    Returns:
        On success: AttackAnalyticsResponse with data containing a list of Incident objects:
            Incident:{
                id: str --> Unique incident identifier (UUID).
                main_sentence: str --> Short description of the attack.
                secondary_sentence: str --> Secondary sentence with more details.
                false_positive: bool --> Whether the incident is a false positive.
                events_count: int --> Number of HTTP events that participated in the attack.
                events_blocked_percent: int --> Percentage of events blocked by Imperva.
                first_event_time: int --> Timestamp (ms) of first event in the attack.
                last_event_time: int --> Timestamp (ms) of last event in the attack.
                severity: str --> Attack severity: CRITICAL, MAJOR, MINOR, or CUSTOM.
                severity_explanation: str --> Explanation of the severity rating.
                dominant_attack_country: CountryDominance --> Country that sent more than 50% of attacks.
                dominant_attack_ip: IpDominance --> IP that sent more than 50% of attacks.
                dominant_attacked_host: ShinyObject --> Host attacked by more than 50% of events.
                dominant_attack_tool: ToolDominance --> Tool used in more than 50% of attacks.
                dominant_attack_violation: str --> Violation in more than 50% of attacks.
                only_custom_rule_based: bool --> True if all events were from user-defined rules.
                how_common: str --> Whether this incident was spotted on other Imperva customers.
                incident_type: str --> "REGULAR" or "DDOS".
                ddos_data: DdosData --> Additional information for DDoS incidents.
            }

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] --> A detailed description of the error, if available.
            }
    """
    import time as _time
    if days_back is not None:
        now_ms = int(_time.time() * 1000)
        from_timestamp = now_ms - days_back * 86400 * 1000
        to_timestamp = now_ms

    return await get_incidents_api(
        account_id=account_id,
        from_timestamp=from_timestamp,
        to_timestamp=to_timestamp,
        context=context,
    )


@cwaf_mcp.tool()
async def get_incident_sample_events_tool(
    context: Context,
    account_id: Union[int, str],
    incident_id: str,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve a sampling of events that participated in a specific incident.

    Parameters:
        account_id (int): Unique identifier of the account to operate on. (Required)
        incident_id (str): The incident identifier (UUID). (Required)

    Returns:
        On success: AttackAnalyticsResponse with data containing an Event object:
            Event:{
                event_id: int --> Id of the event.
                method: str --> HTTP method (e.g. GET, POST).
                host: str --> The host that this request was sent to.
                query_string: str --> Query string arguments sent with the request.
                url_path: str --> Path that this request accessed.
                response_code: str --> HTTP response code.
                session_id: str --> Id of the request session.
                main_client_ip: str --> IP address identified as the request source.
                country_code: list[str] --> Two-digit country codes the request was sent from.
                client_application: str --> Application identified by Imperva as the sender.
                declared_client_application: str --> Application declared as the sender.
                destination_ip: str --> IP address the event was sent to.
                referrer: str --> Referrer URI of the request.
                is_event_blocked: bool --> Whether this event was blocked by Imperva WAF.
                violations: list[Violation] --> Violations associated with this request.
                headers: list[dict] --> HTTP headers in this request.
                cookies: list[Cookie] --> Cookies passed in the request.
                reporter: str --> Imperva WAF system that reported this request.
                creation_time: str --> Time when this event occurred (ms since epoch).
            }

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] --> A detailed description of the error, if available.
            }
    """
    return await get_incident_sample_events_api(
        account_id=account_id,
        incident_id=incident_id,
        context=context,
    )


@cwaf_mcp.tool()
async def get_incident_stats_tool(
    context: Context,
    account_id: Union[int, str],
    incident_id: str,
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve full details and statistics for a specific incident.

    Parameters:
        account_id (int): Unique identifier of the account to operate on. (Required)
        incident_id (str): The incident identifier (UUID). (Required)

    Returns:
        On success: AttackAnalyticsResponse with data containing an IncidentStats object:
            IncidentStats:{
                id: str --> Unique incident identifier.
                events_count: int --> Number of HTTP events in the attack.
                blocked_events_timeseries: list --> Timeseries of blocked event counts.
                alerted_events_timeseries: list --> Timeseries of alerted event counts.
                attack_ips: list --> IP addresses that participated in the attack.
                attack_agents: list --> User-agents that participated in the attack.
                attack_tools: list --> Tools used in the attack.
                attack_tool_types: list --> Tool types used in the attack.
                violations_blocked: list --> Blocked violations identified in the incident.
                violations_alerted: list --> Alerted violations identified in the incident.
                attack_urls: list --> URLs attacked during this incident.
                attacked_hosts: list --> Hosts attacked during this incident.
                attack_class_c: list --> Class C subnets that participated in the attack.
                attack_geolocations: list --> Geographical areas that events came from.
                waf_origins_of_alerts: list --> WAF servers that alerted events.
                waf_origins_of_blocks: list --> WAF servers that blocked events.
                waf_origins_entities: list --> WAF servers that events came through.
                rules_list: list --> Rules that triggered this incident.
                associated_cve: list[str] --> Known CVEs associated with this incident.
            }

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] --> A detailed description of the error, if available.
            }
    """
    return await get_incident_stats_api(
        account_id=account_id,
        incident_id=incident_id,
        context=context,
    )


@cwaf_mcp.tool()
async def get_insights_tool(
    context: Context,
    account_id: Union[int, str],
) -> AttackAnalyticsResponse | CWAFErrorResponse:
    """
    Retrieve the list of insights for an account — recommended actions based on attacks
    that have targeted the account's sites and applications.

    Parameters:
        account_id (int): Unique identifier of the account to operate on. (Required)

    Returns:
        On success: AttackAnalyticsResponse with data containing a list of InsightsDataApi objects:
            InsightsDataApi:{
                insights: list[InsightSummaryVOApi] --> List of insight summaries.
            }
            InsightSummaryVOApi:{
                type: str --> Type of insight.
                mainSentence: str --> Main description of the insight.
                secondarySentence: str --> Secondary description with more details.
                moreInfo: str --> Additional information.
                recommendation: str --> Recommended action to take.
                vulnerableSites: list[Insight] --> Sites affected by this insight.
                timestamp: str --> Timestamp of when the insight was generated.
                additionalDetails: dict --> Extra details specific to this insight type.
            }

        On failure: a list of ApiError objects:
            ApiError:{
                status: int --> The HTTP status code of the error.
                title: str --> A brief title describing the error.
                detail: Optional[str] --> A detailed description of the error, if available.
            }
    """
    return await get_insights_api(
        account_id=account_id,
        context=context,
    )


# Run the server
def main():
    """Main method."""
    auth_strategy = create_auth_from_config()
    middlewares = list(auth_strategy.get_middlewares())
    for middleware in middlewares:
        cwaf_mcp.add_middleware(middleware)
    if os.environ.get("PROMETHEUS_CLIENT_ENABLED", "false").lower() == "true":
        threading.Thread(target=poll_connection_pool_metrics, daemon=True).start()
    if os.environ.get("STDIO", "true").lower() == "true":
        logger.info("Running server with stdio transport")
        cwaf_mcp.run(transport="stdio")
    else:
        if (
            os.environ.get("AUTH_MODE", "api_key") == "api_key" or not middlewares
        ) and os.environ.get("ALLOW_UNAUTHENTICATED_HTTP", "false").lower() != "true":
            logger.error(
                "Refusing to start streamable-http transport with no real inbound "
                "authentication: the default AUTH_MODE=api_key only attaches this "
                "server's own outbound Imperva credentials and never verifies the "
                "calling MCP client, and an AUTH_MODE=plugin AuthStrategy that "
                "returns no middlewares provides no real inbound verification "
                "either — either way, every tool would be reachable by any "
                "unauthenticated network caller. Set AUTH_MODE=plugin with a real "
                "caller-verifying AuthStrategy (one that returns at least one "
                "middleware), or set ALLOW_UNAUTHENTICATED_HTTP=true to explicitly "
                "accept this risk."
            )
            sys.exit(1)
        logger.info("Running server with streamable-http transport")
        cwaf_mcp.run(
            transport="streamable-http",
            host=os.environ.get("HTTP_HOST", "127.0.0.1"),
            port=SERVER_PORT,
            uvicorn_config={
                "http": "h11",
                "h11_max_incomplete_event_size": 65536,
                "root_path": os.environ.get("BASE_PATH", "/mcp"),
            },
        )


if __name__ == "__main__":
    main()
