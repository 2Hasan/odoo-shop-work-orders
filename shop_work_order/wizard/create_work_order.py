# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ShopWorkCreateWizard(models.TransientModel):
    """Create a work order from a confirmed sales order or a customer invoice (spec 7.10)."""
    _name = 'shop.work.create.wizard'
    _description = 'Create a work order from a sale or an invoice'

    sale_order_id = fields.Many2one('sale.order', string='Sales order', readonly=True)
    invoice_id = fields.Many2one('account.move', string='Invoice', readonly=True)
    pickup_datetime = fields.Datetime(string='Pickup Time', required=True)
    urgent = fields.Boolean(string='Urgent')
    note = fields.Text(string='Note for workshop')

    @api.onchange('pickup_datetime')
    def _onchange_pickup_datetime(self):
        return self.env['shop.work.shop.hours']._onchange_warning(self.pickup_datetime)

    def action_create(self):
        self.ensure_one()
        source = self.sale_order_id or self.invoice_id
        if not source:
            raise UserError(_("Choose a sales order or an invoice."))
        domain = ([('sale_order_id', '=', self.sale_order_id.id)] if self.sale_order_id
                  else [('invoice_id', '=', self.invoice_id.id)])
        # The till may have made it, from the receipt of this invoice.
        if self.env['shop.work.order'].search_count(domain) or any(
                receipt._wo_in_use() for receipt in self.invoice_id.sudo().pos_order_ids):
            raise UserError(_("This sale or invoice already has a work order."))
        order = self.env['shop.work.order'].create({
            'partner_id': source.partner_id.id,
            'pickup_datetime': self.pickup_datetime,
            'urgent': self.urgent,
            'note': self.note,
            'sale_order_id': self.sale_order_id.id or False,
            'invoice_id': self.invoice_id.id or False,
            'source_display': source.name,
            'company_id': source.company_id.id,
        })
        self._create_items(order)
        return {
            'type': 'ir.actions.act_window',
            'name': _("Work Order"),
            'res_model': 'shop.work.order',
            'res_id': order.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _create_items(self, order):
        """One item for each product line, as from a POS order (spec 9.3). Discounts have a negative price."""
        if self.sale_order_id:
            lines, quantity, source = self.sale_order_id.order_line, 'product_uom_qty', 'sale_line_ids'
            lines = lines.filtered(lambda line: not line.display_type and not line.is_downpayment)
        else:
            lines, quantity, source = self.invoice_id.invoice_line_ids, 'quantity', 'invoice_line_ids'
            lines = lines.filtered(lambda line: line.display_type == 'product')
        lines = lines.filtered(lambda line: line[quantity] > 0 and line.price_unit >= 0)
        delivery = self.env['pos.order']._wo_delivery_product_id()
        for line in lines:
            if delivery and line.product_id.id == delivery:
                order.sudo().is_delivery = True
                continue
            self.env['shop.work.item'].sudo().create({
                'work_order_id': order.id,
                'name': line.product_id.name or line.name,
                'qty': line[quantity],
                'product_id': line.product_id.id,
                source: [(6, 0, line.ids)],
            })

    @staticmethod
    def _open_for(field_name, source):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Create Work Order"),
            'res_model': 'shop.work.create.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_%s' % field_name: source.id},
        }
