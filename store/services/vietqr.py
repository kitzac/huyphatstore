from urllib.parse import urlencode


BANK_CODE = "OCB"
ACCOUNT_NUMBER = "0016100024418008"
ACCOUNT_NAME = "HUYNH GIA HUY"
TRANSFER_PREFIX = "HUYPHATSTORE"
VIETQR_IMAGE_ENDPOINT = "https://img.vietqr.io/image"


def get_transfer_description(order_id):
    return f"{TRANSFER_PREFIX} {order_id}"


def get_vietqr_image_url(order):
    parameters = urlencode(
        {
            "amount": int(order.total_amount),
            "addInfo": get_transfer_description(order.id),
            "accountName": ACCOUNT_NAME,
        }
    )
    return (
        f"{VIETQR_IMAGE_ENDPOINT}/{BANK_CODE}-{ACCOUNT_NUMBER}-qr_only.png"
        f"?{parameters}"
    )
