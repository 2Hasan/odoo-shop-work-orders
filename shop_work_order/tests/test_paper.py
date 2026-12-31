# Part of the shop_work_order module. See work-orders-module-spec.md.
"""Where a receipt and a work ticket come out on the paper, when the browser prints them."""
import base64
import io
from unittest import mock

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import ChromeBrowser
from odoo.tools.pdf import PdfFileReader, generic

from .test_pos_tours import PosTourCommon

MM = 72 / 25.4  # one millimetre in the points of a PDF file


def _blank_beside(pdf):
    """The blank paper on the left and on the right of the boxes on the first page, in mm. The box around the pickup
    time is as wide as the receipt."""
    reader = PdfFileReader(io.BytesIO(pdf))
    page = reader.pages[0]
    scale, shift, saved, box, edges = 1, 0, [], [], []
    for numbers, operator in generic.ContentStream(page['/Contents'].get_object(), reader).operations:
        if operator == b'q':
            saved.append((scale, shift))
        elif operator == b'Q':
            scale, shift = saved.pop()
        elif operator == b'cm':
            scale, shift = scale * float(numbers[0]), shift + scale * float(numbers[4])
        elif operator == b're':
            box += [shift + scale * float(numbers[0]), shift + scale * float(numbers[0] + numbers[2])]
        elif operator in (b'f', b'S'):
            edges += box
            box = []
        elif operator == b'n':  # not drawn: it says only where the next things may be drawn
            box = []
    return min(edges) / MM, (float(page['/MediaBox'][2]) - max(edges)) / MM


@tagged('post_install', '-at_install')
class TestPaper(PosTourCommon):
    """The shop's request of 29/12/2026: in the middle. Odoo put them 10 px from one side, and Chrome added blank paper
    on both: on the shop's roll the price at the end of the line was cut."""

    def _print_after(self, tour):
        """What the browser prints at the end of the tour, on rolls of three widths. The shop's has pages of 72 mm."""
        papers = {}
        finish_tour = ChromeBrowser._wait_code_ok

        def print_papers(browser, *args, **kwargs):
            finish_tour(browser, *args, **kwargs)
            for name in ('receipt', 'ticket'):
                browser._websocket_request('Runtime.evaluate', params={
                    'expression': 'document.querySelector(".render-container").replaceChildren(woPapers.%s)' % name})
                for width in (58, 72, 80):
                    # No margins here: these are the ones the browser's print window starts with.
                    papers[name, width] = base64.b64decode(browser._websocket_request('Page.printToPDF', params={
                        'paperWidth': width / 25.4, 'paperHeight': 297 / 25.4})['data'])

        with mock.patch.object(ChromeBrowser, '_wait_code_ok', print_papers):
            self.start_pos_tour(tour)
        return papers

    def _check_the_middle(self, tour):
        order = self._open_order()
        order.write({'state': 'workshop', 'sent_at': fields.Datetime.now(), 'urgent': True})
        item = self.env['shop.work.item'].create({
            'work_order_id': order.id, 'name': 'Door sign', 'file_path': 'Z:\\jobs\\%s.pdf' % ('door_sign_' * 7)})
        self.env['shop.work.step'].create({
            'item_id': item.id, 'station_id': self.env.ref('shop_work_order.station_printing').id})
        papers = self._print_after(tour)
        self.assertEqual(len(papers), 6)
        for (name, width), pdf in papers.items():
            with self.subTest(paper=name, width=width):
                left, right = _blank_beside(pdf)
                self.assertAlmostEqual(left, right, delta=1, msg='as much blank paper on both sides')
                self.assertGreater(min(left, right), 1, 'nothing at the edge, where the printer cuts it off')

    def test_the_middle_of_the_paper(self):
        self._check_the_middle('shop_work_order_paper')

    def test_the_middle_of_the_paper_in_arabic(self):
        self._till_in_arabic()
        self._check_the_middle('shop_work_order_paper_ar')
