"""Common workbook columns and seller-page verification links."""
import re

BASE_HEADERS=('FSN','SIZE','VERTICAL')
HEADERS=BASE_HEADERS+('TEST URL',)


def test_url(fsn):
    if not re.fullmatch('[A-Z0-9]{16}',str(fsn)):
        raise ValueError('Cannot create a test URL without a valid FSN.')
    return f'https://seller.flipkart.com/index.html#dashboard/listings/product/na?fsn={fsn}&marketPlaceFilter=FLIPKART'


def check_headers(headers):
    headers=tuple(headers)
    # A-D belong to this tool; E onward belong to the user's other workflows.
    if headers[:3]!=BASE_HEADERS or (len(headers)>3 and headers[3] not in (None,'',HEADERS[3])):
        raise ValueError('Common Excel columns must be FSN, SIZE, VERTICAL, and optional TEST URL.')
