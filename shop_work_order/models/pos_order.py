# Part of the shop_work_order module. See work-orders-module-spec.md.
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    _inherit = 'pos.order'

    # Stored fields sent from the POS (spec 5.6, 10.3).
    wo_requested = fields.Boolean(string='Work order requested', copy=False)
    wo_pickup_datetime = fields.Datetime(string='Work order pickup time', copy=False)
    wo_urgent = fields.Boolean(string='Work order urgent', copy=False)
    wo_note = fields.Text(string='Work order note', copy=False)
    wo_lead_ref = fields.Integer(string='Follow-up card ID', copy=False)  # Integer, not Many2one (10.3)
    wo_delivery_processed = fields.Boolean(string='Delivery receipt processed', default=False, copy=False)
    # Computed, not stored: computed in one batch (spec 5.6).
    wo_name = fields.Char(string='Work order number', compute='_compute_wo_batch')
    wo_count = fields.Integer(string='Work orders', compute='_compute_wo_batch')

    def _compute_wo_batch(self):
        rows = self.env['shop.work.order'].sudo().search_read(
            [('pos_order_id', 'in', self.ids)], ['pos_order_id', 'name'], order='id',
        )
        names, counts = {}, {}
        for row in rows:
            order_id = row['pos_order_id'][0]
            names.setdefault(order_id, row['name'])
            counts[order_id] = counts.get(order_id, 0) + 1
        for order in self:
            order.wo_name = names.get(order.id, False)
            order.wo_count = counts.get(order.id, 0)

    # ----- helpers --------------------------------------------------------

    @api.model
    def _wo_delivery_product_id(self):
        value = self.env['ir.config_parameter'].sudo().get_param('shop_work_order.delivery_product_id')
        return int(value) if value and value.isdigit() else False

    def _wo_discount_product(self):
        """The global discount product exists only when pos_discount is installed (spec 9.3)."""
        if 'discount_product_id' in self.config_id._fields:
            return self.config_id.discount_product_id
        return self.env['product.product']

    def _wo_existing(self):
        return self.env['shop.work.order'].sudo().search([('pos_order_id', '=', self.id)], limit=1)

    def _wo_pay_later_amount(self):
        return sum(self.payment_ids.filtered(
            lambda p: p.payment_method_id.type == 'pay_later',
        ).mapped('amount'))

    def _wo_safe(self, method):
        """Run one work-order step in a savepoint. Errors are logged and never block the order (spec 10.2)."""
        try:
            with self.env.cr.savepoint():
                return method()
        except Exception:
            _logger.exception("Work order step failed for POS order %s", self.name)
            return False

    # ----- creation (spec 9.3, 10.2) --------------------------------------

    def _wo_default_lines(self):
        """Lines that become items: quantity above 0, minus tip, discount, combo parents and delivery (spec 9.3)."""
        self.ensure_one()
        excluded = {
            self.config_id.tip_product_id.id,
            self._wo_delivery_product_id(),
            self._wo_discount_product().id,
        }
        return self.lines.filtered(lambda line: (
            line.qty > 0
            and not line.combo_line_ids
            and line.product_id.id not in excluded
        ))

    def _wo_create_items(self, work_order, lines):
        Item = self.env['shop.work.item'].sudo()
        for line in lines:
            Item.create({
                'work_order_id': work_order.id,
                'name': line.product_id.name,
                'qty': line.qty,
                'product_id': line.product_id.id,
                'pos_line_ids': [(6, 0, line.ids)],
            })

    def _wo_create_from_order(self):
        """Create the work order for this confirmed POS order (spec 7.1, 10.2)."""
        self.ensure_one()
        work_order = self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner_id.id,
            'pickup_datetime': self.wo_pickup_datetime,
            'urgent': self.wo_urgent,
            'note': self.wo_note,
            'pos_order_id': self.id,
            'source_display': self.name,
            'pay_later_amount': self._wo_pay_later_amount(),
            'company_id': self.company_id.id,
        })
        self._wo_create_items(work_order, self._wo_default_lines())
        if self.wo_lead_ref:
            lead = self.env['crm.lead'].sudo().browse(self.wo_lead_ref).exists()
            if lead:
                work_order._wo_apply_conversion(lead)
        return work_order

    def _process_saved_order(self, draft):
        res = super()._process_saved_order(draft)
        if draft:
            return res
        for order in self:
            if order.state not in ('paid', 'done', 'invoiced'):
                continue
            if order.refunded_order_id:
                order._wo_safe(order._wo_handle_refund)
                order._wo_safe(order._wo_handle_delivery_refund)
                continue
            if order.wo_requested and not order._wo_existing():
                order._wo_safe(order._wo_create_from_order)
            if order._wo_has_delivery_line():
                order._wo_safe(order._wo_handle_delivery)
        return res

    def _wo_has_delivery_line(self):
        """True for a delivery receipt. Receipts sold before the delivery product was chosen in the settings
        do not count: on the first day the shop has many of them, delivered long ago."""
        self.ensure_one()
        setting = self.env['ir.config_parameter'].sudo().search([('key', '=', 'shop_work_order.delivery_product_id')])
        product_id = self._wo_delivery_product_id()
        if not product_id or self.date_order < setting.write_date:
            return False
        return bool(self.lines.filtered(lambda line: line.product_id.id == product_id and line.qty > 0))

    # ----- refunds (spec 9.4, criterion 31) -------------------------------

    def _wo_handle_refund(self):
        """A fully refunded order cancels its work order unless it is done (spec 9.4)."""
        self.ensure_one()
        original = self.refunded_order_id
        if not original:
            return
        original.invalidate_recordset(['has_refundable_lines'])
        original.lines.invalidate_recordset(['refunded_qty'])
        if original.has_refundable_lines:
            return
        work_orders = self.env['shop.work.order'].sudo().search([
            ('pos_order_id', '=', original.id),
            ('state', 'not in', ['done', 'cancel']),
        ])
        for work_order in work_orders:
            work_order.action_cancel()
            work_order.message_post(body=_("Cancelled: the order was fully refunded."))
