# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import api, fields, models

SYMBOLS = {
    'done': '✅',
    'ready': '⏳',
    'problem': '⚠️',
    'waiting': '·',
    'paused': '⏸',
    'cancel': '✖',
}


class ShopWorkItem(models.Model):
    _name = 'shop.work.item'
    _description = 'Work order item'
    _order = 'sequence, id'

    work_order_id = fields.Many2one('shop.work.order', string='Work order', required=True,
                                    ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Description', required=True)
    qty = fields.Float(string='Quantity', default=1.0, digits=(16, 2))
    product_id = fields.Many2one('product.product', string='Product', ondelete='set null')
    file_path = fields.Char(string='File path')
    # A picture of the design for the workshop, beside the path (the shop's request of 19/12/2026).
    # Made smaller on upload; deleted when the order is finished (shop.work.order._drop_previews).
    preview_image = fields.Image(string='Preview', max_width=1920, max_height=1920, copy=False)
    preview_image_256 = fields.Image(string='Preview (small)', related='preview_image', max_width=256,
                                     max_height=256, store=True)
    # Handed over before the rest of the order (the shop's request of 19/12/2026), or with it.
    picked_up_at = fields.Datetime(string='Picked up at', copy=False)
    picked_up_by = fields.Many2one('res.users', string='Picked up by', copy=False, ondelete='set null')
    pos_line_ids = fields.Many2many('pos.order.line', 'shop_work_item_pos_line_rel',
                                    'item_id', 'line_id', string='POS lines', copy=False)
    sale_line_ids = fields.Many2many('sale.order.line', 'shop_work_item_sale_line_rel',
                                     'item_id', 'line_id', string='Sales lines', copy=False)
    invoice_line_ids = fields.Many2many('account.move.line', 'shop_work_item_invoice_line_rel',
                                        'item_id', 'line_id', string='Invoice lines', copy=False)
    # What the cashier wrote with Odoo's Customer Note button (the shop's request of 28/12/2026). Read from the
    # receipt, not stored: the orders made before that show it too.
    customer_note = fields.Text(compute='_compute_customer_note', compute_sudo=True)
    step_ids = fields.One2many('shop.work.step', 'item_id', string='Steps')
    progress = fields.Char(compute='_compute_progress')

    @api.depends('pos_line_ids.customer_note', 'pos_line_ids.combo_parent_id.customer_note')
    def _compute_customer_note(self):
        """A combo is not made itself, so its note is with each product in it."""
        for item in self:
            lines = item.pos_line_ids
            item.customer_note = (lines.combo_parent_id | lines)._wo_customer_notes()

    @api.depends('step_ids.state', 'step_ids.station_id', 'step_ids.route', 'step_ids.group', 'step_ids.sequence')
    def _compute_progress(self):
        for item in self:
            routes = {}
            for step in item.step_ids.sorted(lambda s: (s.route, s.group, s.sequence, s.id)):
                routes.setdefault(step.route, []).append('%s %s' % (step.station_id.name, SYMBOLS.get(step.state, '')))
            item.progress = ' | '.join(', '.join(steps) for steps in routes.values())

    # ----- file path (spec 7.4, criterion 16) -----------------------------

    @api.model
    def clean_file_path(self, value):
        """Strip whitespace and one pair of outer double quotes."""
        if not value:
            return value
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        return value.strip()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('file_path'):
                vals['file_path'] = self.clean_file_path(vals['file_path'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('file_path'):
            vals = dict(vals, file_path=self.clean_file_path(vals['file_path']))
        return super().write(vals)

    def _from_receipt(self):
        """Sold on a receipt, an order or an invoice: its name and quantity stay as sold."""
        self.ensure_one()
        return bool(self.pos_line_ids or self.sale_line_ids or self.invoice_line_ids)

    # ----- readiness (spec 6.1) -------------------------------------------

    def _lowest_open_groups(self):
        """Per route, the lowest group that still has unfinished steps: {route: group}."""
        self.ensure_one()
        lowest = {}
        for step in self.step_ids.filtered(lambda s: s.state not in ('done', 'cancel')):
            lowest[step.route] = min(lowest.get(step.route, step.group), step.group)
        return lowest

    def _steps_to_open(self):
        """Steps that wait although every earlier group of their route is finished."""
        steps = self.env['shop.work.step']
        for item in self:
            lowest = item._lowest_open_groups()
            steps |= item.step_ids.filtered(
                lambda s, lowest=lowest: s.state == 'waiting' and s.group == lowest[s.route])
        return steps

    def _apply_readiness(self, now):
        """In each route the lowest open group becomes ready; the rest wait. Done and cancelled steps are
        untouched. Routes do not wait for each other."""
        self.ensure_one()
        lowest = self._lowest_open_groups()
        for step in self.step_ids.filtered(lambda s: s.state not in ('done', 'cancel')):
            if step.group == lowest[step.route]:
                if step.state != 'ready':
                    step.write({'state': 'ready', 'ready_at': now})
            elif step.state != 'waiting':
                step.write({'state': 'waiting'})
