# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import _, api, fields, models


class ShopWorkDeliveryLink(models.Model):
    """A delivery receipt waiting for the employee to say which order it belongs to (spec 5.4, 7.1)."""
    _name = 'shop.work.delivery.link'
    _description = 'Delivery receipt link'
    _order = 'id desc'
    _sql_constraints = [
        ('pos_order_unique', 'unique(pos_order_id)', 'A delivery receipt has one link.'),
    ]

    pos_order_id = fields.Many2one('pos.order', string='Delivery receipt', required=True,
                                   ondelete='cascade', index=True)
    partner_id = fields.Many2one('res.partner', string='Customer')
    state = fields.Selection([('pending', 'Pending'), ('done', 'Done')], default='pending',
                             required=True, index=True)
    work_order_ids = fields.Many2many('shop.work.order', 'shop_work_delivery_link_order_rel',
                                      'link_id', 'order_id', string='Delivered orders')


class PosOrderDelivery(models.Model):
    _inherit = 'pos.order'

    @api.model
    def _wo_open_orders_for_delivery(self):
        """The customer's open orders that a delivery can attach to (spec 7.1)."""
        self.ensure_one()
        if not self.partner_id:
            return self.env['shop.work.order'].sudo()
        return self.env['shop.work.order'].sudo().search([
            ('partner_id', '=', self.partner_id.id),
            ('state', 'not in', ['done', 'cancel']),
            ('is_delivery', '=', False),
            ('is_sample', '=', False),
        ])

    def _wo_defer_delivery(self):
        """Keep the receipt in Needs Action until the employee answers (spec 7.1)."""
        self.ensure_one()
        Link = self.env['shop.work.delivery.link'].sudo()
        link = Link.search([('pos_order_id', '=', self.id)], limit=1)
        if not link:
            link = Link.create({
                'pos_order_id': self.id,
                'partner_id': self.partner_id.id,
                'state': 'pending',
            })
        self.wo_delivery_processed = True
        return link

    def _wo_create_delivery_only(self):
        """A 'Delivery Only' order in ready, with no pickup time (spec 7.1, 9.12)."""
        self.ensure_one()
        work_order = self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner_id.id,
            'pos_order_id': self.id,
            'source_display': self.name,
            'is_delivery': True,
            'delivery_only': True,
            'state': 'ready',
            'ready_at': fields.Datetime.now(),
            'company_id': self.company_id.id,
        })
        self._wo_create_items(work_order, self._wo_default_lines())
        self.wo_delivery_processed = True
        return work_order

    def _wo_handle_delivery(self):
        """A receipt with the delivery product (spec 7.1, 9.12). Runs from the hook and the cron."""
        self.ensure_one()
        if self.wo_requested:
            # The order was created as a delivery order by the hook (criterion 37).
            work_order = self._wo_existing()
            if work_order:
                work_order.is_delivery = True
            self.wo_delivery_processed = True
            return
        if self._wo_open_orders_for_delivery():
            self._wo_defer_delivery()
        else:
            self._wo_create_delivery_only()

    def _wo_handle_delivery_refund(self):
        """Fully refunded delivery receipt: linked orders revert to pickup (rule 12, decision D8)."""
        self.ensure_one()
        original = self.refunded_order_id
        if not original:
            return
        original.invalidate_recordset(['has_refundable_lines'])
        if original.has_refundable_lines:
            return
        link = self.env['shop.work.delivery.link'].sudo().search(
            [('pos_order_id', '=', original.id), ('state', '=', 'done')], limit=1)
        for work_order in link.work_order_ids.filtered(
                lambda w: w.state not in ('done', 'cancel') and not w.delivery_only):
            if work_order.delivery_out_at:
                work_order.message_post(body=_(
                    "The delivery receipt was refunded, but this order is already out for delivery."))
            else:
                work_order.is_delivery = False
                work_order.message_post(body=_(
                    "The delivery receipt was refunded, so this order reverted to pickup."))
