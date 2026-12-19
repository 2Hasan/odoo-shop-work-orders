# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo import _, api, fields, models


class ShopWorkTodaysList(models.AbstractModel):
    """Today's List for the manager (spec 7.10). Lines are rebuilt each time the list opens."""
    _name = 'shop.work.todays.list'
    _description = "Shop Work Order Today's List"

    @api.model
    def _get_lines(self, now=None):
        self = self.sudo()
        now = now or self.env['shop.work.order']._now()
        lines = []

        def add(category, record):
            lines.append({
                'category': category,
                'reference': record.display_name,
                'partner_id': record.partner_id.id if 'partner_id' in record else False,
                'res_model': record._name,
                'res_id': record.id,
            })

        for order in self.env['shop.work.order'].search([('state', 'not in', ['ready', 'done', 'cancel'])]):
            if order.pickup_datetime and order.pickup_datetime < now:
                add('late_orders', order)

        leads = self.env['crm.lead'].search([
            ('type', '=', 'opportunity'), ('stage_id.is_won', '=', False), ('waiting_on', '!=', False),
        ])
        for lead in leads:
            if not lead.next_followup_at:
                add('cards_without_time', lead)
            elif lead.next_followup_at < now:
                add('overdue_followups', lead)

        day_start = datetime.combine(fields.Date.to_date(now), datetime.min.time())
        categ_ids = set(self.env['shop.work.config']._reminder_categ_ids().ids)
        if categ_ids:
            orders = self.env['pos.order'].search([
                ('date_order', '>=', day_start),
                ('date_order', '<', day_start + timedelta(days=1)),
                ('state', 'in', ['paid', 'done', 'invoiced']),
            ])
            for order in orders:
                has_reminder = any(
                    set(line.product_id.pos_categ_ids.ids) & set(categ_ids) for line in order.lines)
                if has_reminder and not order._wo_existing():
                    add('reminder_no_work_order', order)

        for device in self.env['shop.work.device'].search([('active', '=', True)]):
            if not device.last_seen or now - device.last_seen > timedelta(minutes=5):
                if self.env['shop.work.shop.hours']._is_open(now):
                    add('offline_devices', device)
        return lines


class ShopWorkTodaysLine(models.TransientModel):
    _name = 'shop.work.todays.line'
    _description = "Today's List line"
    _order = 'category, id'

    category = fields.Selection([
        ('late_orders', 'Late work order'),
        ('overdue_followups', 'Overdue follow-up'),
        ('cards_without_time', 'Open follow-up with no next time'),
        ('reminder_no_work_order', 'Reminder product sold without a work order'),
        ('offline_devices', 'Device offline'),
    ], string='Problem', required=True)
    reference = fields.Char()
    partner_id = fields.Many2one('res.partner', string='Customer')
    res_model = fields.Char()
    res_id = fields.Integer()

    def action_open_record(self):
        """A click on a line opens the order, follow-up or device itself."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    @api.model
    def action_open_todays_list(self):
        self.search([]).unlink()
        for line in self.env['shop.work.todays.list']._get_lines():
            self.create(line)
        return {
            'type': 'ir.actions.act_window',
            'name': _("Today's List"),
            'res_model': 'shop.work.todays.line',
            'view_mode': 'list',
            'target': 'current',
        }
