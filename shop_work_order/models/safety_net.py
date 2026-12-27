# Part of the shop_work_order module. See work-orders-module-spec.md.
import logging
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class PosOrderSafetyNet(models.Model):
    _inherit = 'pos.order'

    @api.model
    def _cron_safety_net(self):
        """Every 10 minutes: create what a failed hook missed (spec 9.10). Each item runs in its own savepoint."""
        since = fields.Datetime.now() - timedelta(days=7)
        orders = self.sudo().search([
            ('date_order', '>=', since),
            ('state', 'in', ['paid', 'done', 'invoiced']),
        ])
        for order in orders:
            if order.refunded_order_id:
                continue
            # 1. Requested work orders: created only when no work order exists in any state.
            if order.wo_requested and not order._wo_existing():
                order._wo_safe(order._wo_create_from_order)
            # 2. Follow-up conversions that were never linked to their card.
            work_order = order._wo_existing()
            if work_order and order.wo_lead_ref and not work_order.lead_id:
                lead = self.env['crm.lead'].sudo().browse(order.wo_lead_ref).exists()
                if lead:
                    order._wo_safe(lambda wo=work_order, lead=lead: wo._wo_apply_conversion(lead))
            # 3. Delivery receipts that were never processed.
            if order._wo_has_delivery_line() and not order.wo_delivery_processed:
                order._wo_safe(order._wo_handle_delivery)
        # 4. Orders left stuck in the workshop.
        self.env['shop.work.order']._repair_stuck()
        return True
