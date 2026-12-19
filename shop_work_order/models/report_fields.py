# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import api, fields, models


class ShopWorkStepReport(models.Model):
    _inherit = 'shop.work.step'

    duration_hours = fields.Float(
        string='Hours at station', compute='_compute_duration_hours', store=True,
        digits=(16, 2), aggregator='avg',
    )

    @api.depends('ready_at', 'done_at')
    def _compute_duration_hours(self):
        for step in self:
            if step.ready_at and step.done_at:
                step.duration_hours = (step.done_at - step.ready_at).total_seconds() / 3600.0
            else:
                step.duration_hours = 0.0


class ShopWorkOrderReport(models.Model):
    _inherit = 'shop.work.order'

    was_late = fields.Boolean(
        string='Ready after pickup time', compute='_compute_was_late', store=True,
    )

    @api.depends('ready_at', 'pickup_datetime')
    def _compute_was_late(self):
        for order in self:
            order.was_late = bool(
                order.ready_at and order.pickup_datetime and order.ready_at > order.pickup_datetime)
