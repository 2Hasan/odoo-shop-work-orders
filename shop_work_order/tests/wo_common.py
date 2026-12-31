# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo.addons.point_of_sale.tests.common import TestPoSCommon


def open_every_day(env):
    """For tests that use the real date: on a Thursday, "Tomorrow 10 AM" is a Friday, and the shop is closed (the
    shop's request of 31/12/2026)."""
    env.ref('shop_work_order.shop_hours_calendar').attendance_ids = [(5, 0, 0)] + [
        (0, 0, {'name': 'Every day', 'dayofweek': str(day), 'hour_from': 10, 'hour_to': 22}) for day in range(7)]


class WorkOrderPosCommon(TestPoSCommon):
    """Shared POS helpers for the work-order tests (spec 0.2: TestPoSCommon, create_ui_order_data, _create_orders)."""

    def setUp(self):
        super().setUp()
        self.config = self.basic_config  # the base class expects self.config in setUp (common.py:619)
        self.open_new_session()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.sticker = self.env['product.product'].create({
            'name': 'Sticker', 'list_price': 10.0, 'available_in_pos': True, 'taxes_id': False,
        })
        self.card = self.env['product.product'].create({
            'name': 'Card', 'list_price': 5.0, 'available_in_pos': True, 'taxes_id': False,
        })
        self.partner = self.env['res.partner'].create({'name': '0551234567', 'phone': '0551234567'})
        self.printing = self.env.ref('shop_work_order.station_printing')
        self.co2 = self.env.ref('shop_work_order.station_co2')
        self.gluing = self.env.ref('shop_work_order.station_gluing')

    def _wo_order_data(self, lines=None, customer=True, payments=None, **wo_values):
        """UI order data for a work-order POS sale. payments: [(payment method, amount)], cash by default."""
        data = self.create_ui_order_data(
            [(self.sticker, 2)] if lines is None else lines,
            customer=self.partner if customer else False,
            payments=payments,
        )
        values = {
            'wo_requested': True,
            'wo_pickup_datetime': '2026-12-20 12:00:00',
            'wo_urgent': False,
            'wo_note': 'Test note',
        }
        values.update(wo_values)
        data.update(values)
        return data

    def _sync(self, data):
        result = self.env['pos.order'].sync_from_ui([data])['pos.order']
        return self.env['pos.order'].browse([row['id'] for row in result])

    def _wo_for(self, order):
        return self.env['shop.work.order'].search([('pos_order_id', '=', order.id)])
