# Part of the shop_work_order module. See work-orders-module-spec.md.
"""The receipt box and the work ticket on every Odoo 18 build the shop may run.

The shop's server runs build 18.0+e-20250606, older than the development build, and two things differ there
(found on 20/12/2026, the time was missing from the receipt and the ticket printed blank):
- its receipt has no empty "pos-receipt-order-data" div, so the first one is inside the invoice QR-code block;
- its printer hides the whole page and shows again only what is inside ".pos-receipt".
"""
import copy

from lxml import etree

from odoo.tests import TransactionCase, tagged
from odoo.tools.misc import file_path
from odoo.tools.template_inheritance import apply_inheritance_specs

# The parts of the 18.0+e-20250606 receipt that matter here, in their order: the first "pos-receipt-order-data"
# is shown only with the invoice QR code, which the shop does not use.
RECEIPT_20250606 = """
<t t-name="point_of_sale.OrderReceipt">
    <div class="pos-receipt">
        <div class="before-footer"/>
        <div t-if="props.data.pos_qr_code">
            <div class="pos-receipt-order-data mb-2">Need an invoice for your purchase ?</div>
        </div>
        <div class="pos-receipt-order-data">
            <p>Powered by Odoo</p>
        </div>
    </div>
</t>
"""


def _template(path, name):
    tree = etree.parse(file_path(path))
    found = tree.xpath('//t[@t-name=$name or @t-inherit=$name]', name=name)
    return found[0]


# The only condition the box may sit in: Odoo's receipt without prices leaves out the whole lower part.
NORMAL_RECEIPT = {'!props.basic_receipt'}


def _with_our_receipt(receipt):
    extension = _template('shop_work_order/static/src/pos/receipt/receipt_patch.xml', 'point_of_sale.OrderReceipt')
    return apply_inheritance_specs(copy.deepcopy(receipt), list(copy.deepcopy(extension)))


def _last_element(node):
    return [child for child in node if isinstance(child.tag, str)][-1]  # past comments


INSTALLED_RECEIPT = ('point_of_sale/static/src/app/screens/receipt_screen/receipt/order_receipt.xml',
                     'point_of_sale.OrderReceipt')


@tagged('post_install', '-at_install')
class TestReceiptTemplates(TransactionCase):

    def _assert_box_on_normal_receipt(self, receipt):
        """Apply our receipt extension to a receipt: the box is there and nothing hides it on a normal receipt."""
        result = _with_our_receipt(receipt)
        boxes = result.xpath("//div[hasclass('wo-receipt')]")
        self.assertEqual(len(boxes), 1)
        conditions = {node.get('t-if') for node in boxes[0].iterancestors() if node.get('t-if')}
        self.assertLessEqual(conditions, NORMAL_RECEIPT)

    def test_receipt_box_on_the_installed_build(self):
        self._assert_box_on_normal_receipt(_template(*INSTALLED_RECEIPT))

    def test_receipt_box_on_the_shop_build(self):
        # Inside the QR-code block the pickup time never showed on the shop's receipts.
        self._assert_box_on_normal_receipt(etree.fromstring(RECEIPT_20250606))

    # Everything the customer owes the shop (the shop's request of 31/12/2026).

    def _assert_debt_on_normal_receipt(self, receipt):
        """Once, for every sale and not only those with a work order, above the box with the pickup time. A gift
        receipt has no amounts."""
        result = _with_our_receipt(receipt)
        rows = result.xpath("//div[hasclass('wo-receipt-due')]")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].get('t-if'), 'props.data.wo_customer_due')
        around = {node.get('t-if') for node in rows[0].iterancestors() if node.get('t-if')}
        self.assertLessEqual(around, NORMAL_RECEIPT)
        self.assertTrue(rows[0].xpath("following::div[hasclass('wo-receipt')]"))

    def test_receipt_debt_on_the_installed_build(self):
        receipt = _template(*INSTALLED_RECEIPT)
        self._assert_debt_on_normal_receipt(receipt)
        row = _with_our_receipt(receipt).xpath("//div[hasclass('wo-receipt-due')]")[0]
        self.assertIn('!props.basic_receipt', [node.get('t-if') for node in row.iterancestors()])

    def test_receipt_debt_on_the_shop_build(self):
        self._assert_debt_on_normal_receipt(etree.fromstring(RECEIPT_20250606))

    def test_ticket_is_printed_as_a_receipt(self):
        # On 18.0+e-20250606 the browser print shows only ".render-container .pos-receipt *": anything else is blank paper.
        ticket = _template('shop_work_order/static/src/pos/ticket/work_ticket.xml', 'shop_work_order.WorkTicket')
        root = ticket.xpath('./*')[0]  # the first element, past the comment
        self.assertIn('pos-receipt', root.get('class', '').split())

    # The shop's request of 21/12/2026: the printer cuts right under the last line; about 2 cm more paper is wanted
    # after every receipt and ticket. The feed is the last thing printed, under no condition.

    def _assert_ends_with_paper_feed(self, receipt):
        root = receipt.xpath("//div[hasclass('pos-receipt')]")
        self.assertEqual(len(root), 1)
        last = _last_element(root[0])
        self.assertIn('wo-paper-feed', last.get('class', '').split())
        self.assertFalse(last.get('t-if'))

    def test_receipt_paper_feed_on_the_installed_build(self):
        self._assert_ends_with_paper_feed(_with_our_receipt(_template(*INSTALLED_RECEIPT)))

    def test_receipt_paper_feed_on_the_shop_build(self):
        self._assert_ends_with_paper_feed(_with_our_receipt(etree.fromstring(RECEIPT_20250606)))

    def test_ticket_paper_feed(self):
        self._assert_ends_with_paper_feed(
            _template('shop_work_order/static/src/pos/ticket/work_ticket.xml', 'shop_work_order.WorkTicket'))
