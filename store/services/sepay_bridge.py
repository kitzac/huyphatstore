import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from store.services.sepay import process_sepay_webhook


logger = logging.getLogger(__name__)
REQUEST_TIMEOUT_SECONDS = 15


class BridgeProtocolError(Exception):
    pass


def _bridge_configuration():
    pull_url = getattr(settings, "SEPAY_BRIDGE_PULL_URL", "").strip()
    acknowledge_url = getattr(settings, "SEPAY_BRIDGE_ACK_URL", "").strip()
    token = getattr(settings, "SEPAY_BRIDGE_TOKEN", "").strip()
    if not pull_url or not acknowledge_url or not token:
        raise ImproperlyConfigured(
            "Configure SEPAY_BRIDGE_PULL_URL, SEPAY_BRIDGE_ACK_URL, and "
            "SEPAY_BRIDGE_TOKEN before polling the SePay bridge."
        )
    return pull_url, acknowledge_url, token


def _request_json(url, token, payload=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "X-Bridge-Token": token,
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers)
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            response_body = response.read()
    except HTTPError as error:
        if error.code == 401:
            raise BridgeProtocolError(
                "Bridge endpoint returned HTTP 401. Check that the local "
                "SEPAY_BRIDGE_TOKEN matches the x10 BRIDGE_TOKEN and that PHP "
                "can read the Authorization header."
            ) from error
        raise BridgeProtocolError(
            f"Bridge endpoint returned HTTP {error.code}."
        ) from error
    except URLError as error:
        raise BridgeProtocolError(f"Could not reach bridge endpoint: {error.reason}.") from error

    try:
        return json.loads(response_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise BridgeProtocolError("Bridge endpoint returned invalid JSON.") from error


def poll_sepay_bridge_once():
    pull_url, acknowledge_url, token = _bridge_configuration()
    transactions = _request_json(pull_url, token)
    if not isinstance(transactions, list):
        raise BridgeProtocolError("Bridge pull endpoint must return a JSON array.")

    counts = {"processed": 0, "duplicate": 0, "ignored": 0, "invalid": 0}
    for bridge_transaction in transactions:
        if not isinstance(bridge_transaction, dict):
            raise BridgeProtocolError("Bridge returned a transaction that is not an object.")

        bridge_id = bridge_transaction.get("id")
        if isinstance(bridge_id, bool) or not isinstance(bridge_id, int) or bridge_id <= 0:
            raise BridgeProtocolError("Bridge transaction is missing a valid internal id.")

        payload = {
            "id": bridge_transaction.get("sepay_id"),
            "transferType": "in",
            "transferAmount": bridge_transaction.get("transfer_amount"),
            "content": bridge_transaction.get("transfer_content", ""),
            "description": bridge_transaction.get("reference_code", ""),
        }
        result = process_sepay_webhook(payload)
        if result not in counts:
            raise BridgeProtocolError(
                f"Payment processor returned an unsupported result: {result!r}."
            )
        if result in {"ignored", "invalid"}:
            logger.warning(
                "SePay bridge row %s was %s and will be acknowledged; "
                "the payment was not marked paid.",
                bridge_id,
                result,
            )

        acknowledgement = _request_json(
            acknowledge_url,
            token,
            payload={"id": bridge_id},
        )
        if not isinstance(acknowledgement, dict) or acknowledgement.get("success") is not True:
            raise BridgeProtocolError(
                f"Bridge did not confirm acknowledgement for row {bridge_id}."
            )
        counts[result] += 1

    return counts
