# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo import _, api, models

OFFLINE_AFTER = timedelta(minutes=5)


class ShopWorkAlerts(models.AbstractModel):
    """Alerts for the 'Needs Action' list (spec 8). Computed on the server (decision D10)."""
    _name = 'shop.work.alerts'
    _description = 'Shop Work Order alerts'

    @api.model
    def _compute(self, now=None):
        self = self.sudo()  # POS users see alerts for the whole shop (decision D9)
        now = now or self.env['shop.work.order']._now()
        config = self.env['shop.work.config']
        hours = self.env['shop.work.shop.hours']
        approval_risk = timedelta(hours=config._param('approval_risk_hours'))
        design_overdue = timedelta(hours=config._param('design_overdue_hours'))
        delivery_soon = timedelta(hours=config._param('delivery_soon_hours'))
        confirm_after = timedelta(hours=config._param('confirm_delivered_hours'))
        not_picked_after = timedelta(days=config._param('not_picked_up_days'))

        # 0 in the settings turns the alert off (the check of 24/12/2026).
        def is_near(moment, limit):
            """The moment comes within this time."""
            return bool(limit and moment) and timedelta(0) <= moment - now <= limit

        def is_past(moment, limit):
            """This much time has passed since the moment."""
            return bool(limit and moment) and moment + limit <= now

        alerts = []

        def add(key, priority, text, pickup=False, **refs):
            alerts.append(dict(key=key, priority=priority, text=text, pickup=pickup, **refs))

        companies = self.env.companies.ids  # sudo() skips the company rules
        orders = self.env['shop.work.order'].search([
            ('state', 'not in', ['done', 'cancel']), ('company_id', 'in', companies)])
        for order in orders:
            pickup = order.pickup_datetime
            ref = {'order_id': order.id, 'subject': order.name, 'partner': order.partner_id.name or False}
            if order.has_problem:
                add('problem', 1, _("Problem in workshop"), pickup, **ref)
            if pickup and pickup < now and order.state != 'ready':
                add('late', 1, _("Late"), pickup, **ref)
            if (order.is_delivery and order.state == 'ready' and not order.delivery_out_at
                    and order.delivery_datetime and order.delivery_datetime < now):
                add('delivery_late', 1, _("Delivery late"), pickup, **ref)
            if order.state == 'approval' and order.approved_at:
                # The customer has answered: the order waits for us (the check of 24/12/2026).
                add('approved_not_sent', 2 if is_near(pickup, approval_risk) else 3,
                    _("Customer approved — send to the workshop"), pickup, **ref)
            elif order.state == 'approval':
                if is_near(pickup, approval_risk):
                    add('approval_risk', 2,
                        _("Contact the customer: approve today or the pickup time will be delayed"), pickup, **ref)
                if order.approval_followup_at and order.approval_followup_at <= now:
                    add('approval_followup', 3, _("Approval follow-up due"), pickup, **ref)
            if order.state == 'design' and is_near(pickup, design_overdue):
                add('design_overdue', 2, _("Design overdue"), pickup, **ref)
            if (order.is_delivery and order.state == 'ready' and not order.delivery_out_at
                    and is_near(order.delivery_datetime, delivery_soon)):
                add('arrange_delivery', 2, _("Arrange the delivery"), pickup, **ref)
            if order.state == 'design' and order.pre_approved_from_id:
                add('previously_approved', 3, _("Previously approved — review and send"), pickup, **ref)
            if order.state == 'ready' and not order.location_id:
                add('set_location', 3, _("Set location"), pickup, **ref)
            if order.state == 'ready' and order.location_id and not order.is_delivery and not order.contacted_at:
                add('contact_customer', 3, _("Contact the customer"), pickup, **ref)
            if order.state == 'ready' and order.location_id and order.is_delivery and not order.delivery_datetime:
                add('agree_delivery_time', 3, _("Agree on delivery time with the customer"), pickup, **ref)
            if order.state == 'ready' and not order.delivered_at and is_past(order.delivery_out_at, confirm_after):
                add('confirm_delivered', 3, _("Confirm the order was delivered"), pickup, **ref)
            if order.state == 'ready' and not order.is_delivery and is_past(order.ready_at, not_picked_after):
                add('not_picked_up', 4, _("Not picked up"), pickup, **ref)
            if not order.partner_id and not order.is_sample:
                add('no_customer', 4, _("No customer"), pickup, **ref)

        # Device alerts exist only during shop hours (spec 11).
        if hours._is_open(now):
            for device in self.env['shop.work.device'].search([('active', '=', True)]):
                if not device.last_seen or now - device.last_seen > OFFLINE_AFTER:
                    add('station_offline', 1, _("Station offline"), device_id=device.id, subject=device.name)
                if not device.audio_ok:
                    add('station_audio', 2, _("Station sound disabled"), device_id=device.id, subject=device.name)

        # Follow-up cards whose time has come (spec 5.5, 8).
        leads = self.env['crm.lead'].sudo().search([
            ('type', '=', 'opportunity'),
            ('stage_id.is_won', '=', False),
            ('next_followup_at', '!=', False),
            ('company_id', 'in', [False, *companies]),
        ])
        for lead in leads:
            if lead.next_followup_at > now:
                continue
            ref = {'lead_id': lead.id, 'subject': lead.name, 'partner': lead.partner_id.name or False}
            if lead.waiting_on == 'us':
                add('followup_waiting_us', 3, _("Follow-up due"), **ref)
            elif lead.waiting_on == 'customer':
                add('followup_waiting_customer', 4, _("Follow-up due"), **ref)

        # A delivery receipt waiting for the employee to say which order it belongs to (spec 7.1, 8).
        for link in self.env['shop.work.delivery.link'].sudo().search([('state', '=', 'pending')]):
            add('select_delivery_order', 2, _("Select which order this delivery is for"),
                delivery_link_id=link.id, pos_order_id=link.pos_order_id.id,
                subject=link.pos_order_id.name, partner=link.partner_id.name or False)

        alerts.sort(key=lambda a: (a['priority'], a['pickup'] or datetime.max))
        return alerts
