# Part of the shop_work_order module. See work-orders-module-spec.md.
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import formatLang
from odoo.osv.expression import NEGATIVE_TERM_OPERATORS

_logger = logging.getLogger(__name__)

ORDER_STATES = [
    ('design', 'Awaiting Design'),
    ('approval', 'Awaiting Customer Approval'),
    ('workshop', 'In Workshop'),
    ('ready', 'Ready'),
    ('done', 'Done'),
    ('cancel', 'Cancelled'),
]


class ShopWorkOrder(models.Model):
    _name = 'shop.work.order'
    _description = 'Shop work order'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'urgent desc, pickup_datetime, id'

    name = fields.Char(string='Number', readonly=True, copy=False)
    partner_id = fields.Many2one('res.partner', string='Customer', index=True, tracking=True)
    phone = fields.Char(compute='_compute_phone', search='_search_phone', string='Phone')
    pickup_datetime = fields.Datetime(string='Pickup Time', tracking=True)
    urgent = fields.Boolean(string='Urgent', tracking=True)
    note = fields.Text(string='Note for workshop')
    state = fields.Selection(ORDER_STATES, string='Status', default='design', required=True,
                             tracking=True, index=True, group_expand='_group_expand_state')
    is_sample = fields.Boolean(string='Sample', copy=False)
    lead_id = fields.Many2one('crm.lead', string='Follow-up card', index=True,
                              ondelete='set null', copy=False)
    pre_approved_from_id = fields.Many2one('shop.work.order', string='Previously approved from',
                                           ondelete='set null', copy=False)
    approval_followup_at = fields.Datetime(string='Approval follow-up at', copy=False)
    revision_count = fields.Integer(string='Changes requested', default=0, copy=False)
    # The last change request, shown to the designer while the order is back in design (the shop's
    # request of 19/12/2026). Every request is also in the chatter.
    change_request = fields.Text(string='Last change request', copy=False)
    change_request_at = fields.Datetime(string='Change requested at', copy=False)
    change_request_user_id = fields.Many2one('res.users', string='Change requested by', copy=False,
                                             ondelete='set null')
    file_path = fields.Char(string='File path')
    ticket_version = fields.Integer(string='Ticket version', default=0, copy=False)
    location_id = fields.Many2one('shop.work.location', string='Location', ondelete='set null')
    contacted_at = fields.Datetime(string='Contacted at', copy=False)
    sent_at = fields.Datetime(string='Sent to workshop at', copy=False)
    approved_at = fields.Datetime(string='Approved at', copy=False)
    ready_at = fields.Datetime(string='Ready at', copy=False)
    done_at = fields.Datetime(string='Done at', copy=False)
    is_delivery = fields.Boolean(string='Delivery', default=False)
    delivery_only = fields.Boolean(string='Delivery only', default=False, copy=False)
    delivery_datetime = fields.Datetime(string='Agreed delivery time', copy=False)
    delivery_out_at = fields.Datetime(string='Out for delivery at', copy=False)
    delivered_at = fields.Datetime(string='Delivered at', copy=False)
    delivery_return_count = fields.Integer(string='Returned', default=0, copy=False)
    pos_order_id = fields.Many2one('pos.order', string='POS order', index=True,
                                   ondelete='set null', copy=False)
    sale_order_id = fields.Many2one('sale.order', string='Sales order', index=True,
                                    ondelete='set null', copy=False)
    invoice_id = fields.Many2one('account.move', string='Invoice', index=True,
                                 ondelete='set null', copy=False)
    source_display = fields.Char(string='Source', copy=False)
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    pay_later_amount = fields.Monetary(string='Put on account', currency_field='currency_id', copy=False)
    amount_due = fields.Monetary(string='Amount due', currency_field='currency_id', compute='_compute_amount_due')
    item_ids = fields.One2many('shop.work.item', 'work_order_id', string='Items')
    step_ids = fields.One2many('shop.work.step', 'work_order_id', string='Steps')
    has_problem = fields.Boolean(compute='_compute_has_problem', store=True)
    urgency = fields.Selection(
        [('late', 'Late'), ('soon', 'Due soon'), ('today', 'Today'), ('later', 'Later')],
        compute='_compute_urgency',
    )
    user_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user,
                              tracking=True)
    company_id = fields.Many2one('res.company', string='Company', required=True,
                                 default=lambda self: self.env.company)

    # ----- time -----------------------------------------------------------

    @api.model
    def _now(self):
        """Current time, overridable in tests with the 'wo_now' context key (decision D5)."""
        return self.env.context.get('wo_now') or fields.Datetime.now()

    def _local_date(self, dt):
        return self.env['shop.work.pos']._shop_local(dt).date()

    def _urgency(self, now):
        self.ensure_one()
        if not self.pickup_datetime or self.state in ('ready', 'done', 'cancel'):
            return 'later'
        if self.pickup_datetime < now:
            return 'late'
        due_soon = self.env['shop.work.config']._param('due_soon_hours')
        if due_soon and self.pickup_datetime - now <= timedelta(hours=due_soon):
            return 'soon'
        if self._local_date(self.pickup_datetime) == self._local_date(now):
            return 'today'
        return 'later'

    @api.depends('state', 'pickup_datetime')
    def _compute_urgency(self):
        now = self._now()
        for order in self:
            order.urgency = order._urgency(now)

    @api.model
    def _group_expand_state(self, states, domain):
        """Columns in the order of the work, empty ones included. Finished stages only when they have orders."""
        return [state for state, _label in ORDER_STATES if state in states or state not in ('done', 'cancel')]

    # ----- computed ------------------------------------------------------

    @api.depends('partner_id.phone', 'partner_id.mobile', 'partner_id.name')
    def _compute_phone(self):
        for order in self:
            partner = order.partner_id
            digits = ''.join(ch for ch in (partner.name or '') if ch.isdigit())
            order.phone = partner.phone or partner.mobile or digits or False

    def _search_phone(self, operator, value):
        """By the customer's number, with or without the country code, as in the POS (spec 7.3)."""
        Pos = self.env['shop.work.pos']
        text = value if isinstance(value, str) else ''
        # Text with letters is a name, even when it also has digits.
        digits = '' if any(ch.isalpha() for ch in text) else Pos._normalize_phone(text)
        partners = Pos._partners_by_digits(digits, partial='like' in operator) if digits else self.env['res.partner']
        return [('partner_id', 'not in' if operator in NEGATIVE_TERM_OPERATORS else 'in', partners.ids)]

    @api.depends('step_ids.state')
    def _compute_has_problem(self):
        for order in self:
            order.has_problem = any(step.state == 'problem' for step in order.step_ids)

    @api.depends('pay_later_amount', 'partner_id', 'company_id')
    def _compute_amount_due(self):
        """What the customer still owes for this order: what the receipt put on their account, until it is paid.
        A payment does not say which receipt it is for, so this is never more than what they owe now."""
        balances = {}
        for order in self:
            amount = order.pay_later_amount
            if amount:
                customer = (order.partner_id, order.company_id)
                if customer not in balances:
                    balances[customer] = order._customer_balance()
                amount = min(amount, balances[customer])
            order.amount_due = amount

    # ----- constraints ----------------------------------------------------

    @api.constrains('pickup_datetime', 'delivery_only')
    def _check_pickup_required(self):
        for order in self:
            if not order.pickup_datetime and not order.delivery_only:
                raise ValidationError(_("A pickup time is required, except on delivery-only orders."))

    @api.constrains('pos_order_id', 'sale_order_id', 'invoice_id')
    def _check_single_source(self):
        for order in self:
            sources = [order.pos_order_id, order.sale_order_id, order.invoice_id]
            if sum(bool(source) for source in sources) > 1:
                raise ValidationError(_("A work order can have only one source."))

    # ----- create and delete ----------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        cleaner = self.env['shop.work.item']
        for vals in vals_list:
            if not vals.get('name'):
                vals['name'] = self.env['ir.sequence'].next_by_code('shop.work.order') or 'New'
            if vals.get('file_path'):
                vals['file_path'] = cleaner.clean_file_path(vals['file_path'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('file_path'):
            vals = dict(vals, file_path=self.env['shop.work.item'].clean_file_path(vals['file_path']))
        result = super().write(vals)
        if vals.get('state') in ('done', 'cancel'):
            self._drop_previews()
        return result

    def _drop_previews(self):
        """The pictures of the designs are not needed once the order is finished (the shop's request of
        19/12/2026). Their attachments are deleted now; Odoo removes the files at its next daily cleanup."""
        self.item_ids.sudo().write({'preview_image': False})
        self.step_ids.sudo().write({'preview_image': False})
        # The small copies follow on the next save of the two models: do it now, so nothing is left behind
        # for whatever reads the attachments in the same request.
        for model in ('shop.work.item', 'shop.work.step'):
            self.env[model].flush_model(['preview_image_256'])

    def unlink(self):
        for order in self:
            if order.pos_order_id or order.sale_order_id or order.invoice_id or order.lead_id:
                raise UserError(_(
                    "A work order linked to an order or a follow-up card cannot be deleted. "
                    "Cancel it instead."
                ))
        return super().unlink()

    # ----- send to workshop (spec 6.1) ------------------------------------

    def _check_ready_to_send(self):
        self.ensure_one()
        if not self.item_ids:
            raise UserError(_("Add at least one item before sending to the workshop."))
        if not self.step_ids:
            raise UserError(_("Choose at least one station."))
        for item in self.item_ids:
            # A sold item with no station is not workshop work, such as a design fee: it cannot be deleted
            # (the shop's request of 19/12/2026), so it is left out instead.
            if not item.step_ids and not item._from_receipt():
                raise UserError(_("Item “%s” has no steps.") % item.name)
            for step in item.step_ids.filtered(lambda s: s.station_id.requires_file):
                if not step._path():
                    raise UserError(_(
                        "Item “%(item)s” needs a file path for station “%(station)s”.",
                        item=item.name, station=step.station_id.name,
                    ))

    def action_send_to_workshop(self):
        for order in self:
            order._check_ready_to_send()
            now = order._now()
            order.write({
                'state': 'workshop',
                'sent_at': now,
                'ticket_version': order.ticket_version + 1,
                # Back from Ready and changed: it gets a new place, and the customer is told again.
                'ready_at': False,
                'location_id': False,
                'contacted_at': False,
                'delivery_out_at': False,
            })
            for item in order.item_ids:
                item._apply_readiness(now)
            order._complete_if_done(now)
        return True

    def _complete_if_done(self, now):
        """Every step is finished: the order is ready. After the last Done, after a send that leaves nothing to
        do, and by the 10-minute job."""
        for order in self:
            if order.state == 'workshop' and order.step_ids and all(s.state == 'done' for s in order.step_ids):
                order.write({'state': 'ready', 'ready_at': now})

    def _lock_row(self):
        """Refuse a second change of the same order at the same moment. Each request reads the database as it was
        when the request began, so two laptops finishing the last two steps both saw the other step open, and the
        order stayed in the workshop. PostgreSQL refuses the second write of a row, and Odoo runs that request
        again from the beginning, with what the first one saved (the check of 24/12/2026)."""
        self.env.cr.execute(
            'UPDATE shop_work_order SET write_date = write_date WHERE id = ANY(%s)', (self.ids,))

    @api.model
    def _repair_stuck(self):
        """Free the orders that two laptops left stuck in the workshop (see _lock_row): a finished order becomes
        ready, and a group whose turn has come opens. A step with a problem is left to the employee."""
        now = self._now()
        for order in self.sudo().search([('state', '=', 'workshop')]):
            overdue = order.item_ids._steps_to_open()
            if not overdue and not (order.step_ids and all(s.state == 'done' for s in order.step_ids)):
                continue
            try:
                with self.env.cr.savepoint():
                    order._lock_row()
                    overdue.write({'state': 'ready', 'ready_at': now})
                    order._complete_if_done(now)
            except Exception:
                _logger.exception("Could not free work order %s", order.name)

    def action_return_to_design(self):
        for order in self:
            if order.state not in ('workshop', 'ready'):
                raise UserError(_("Only an order in the workshop, or ready, can go back to design."))
            order.write({'state': 'design'})
            order.step_ids.filtered(lambda s: s.state not in ('done', 'cancel')).write({'state': 'paused'})
        return True

    def action_cancel(self):
        for order in self:
            if order.state in ('done', 'cancel'):
                raise UserError(_("This order is already finished or cancelled."))
            order.step_ids.filtered(lambda s: s.state != 'done').write({'state': 'cancel'})
            order.write({'state': 'cancel'})
        return True

    # ----- design and approval (spec 7.4) ---------------------------------

    def action_sent_to_customer(self, followup_at=None):
        for order in self:
            if order.state != 'design':
                raise UserError(_("Only an order awaiting design can be sent to the customer."))
            order.write({
                'state': 'approval',
                'sent_at': order._now(),
                'approval_followup_at': followup_at,
                'approved_at': False,  # an approval from before was for another design
            })
        return True

    def action_customer_approved(self):
        for order in self:
            if order.state != 'approval':
                raise UserError(_("The order is not awaiting customer approval."))
            order.approved_at = order._now()
        return True

    def action_changes_requested(self, note=''):
        for order in self:
            if order.state != 'approval':
                raise UserError(_("The order is not awaiting customer approval."))
            # The new design needs a new approval before it can be sent to the workshop.
            order.write({
                'state': 'design',
                'revision_count': order.revision_count + 1,
                'approved_at': False,
                'change_request': note or False,
                'change_request_at': order._now(),
                'change_request_user_id': self.env.user.id,
            })
            # A note, as one written in the backend: the designer reads it among the order's notes.
            order.message_post(body=_("Changes requested: %s") % (note or ''),
                               message_type='comment', subtype_xmlid='mail.mt_note')
        return True

    def action_set_approval_followup(self, followup_at):
        self.write({'approval_followup_at': followup_at})
        return True

    @api.model
    def _approved_before(self):
        """Orders whose design can be used again: approved by the customer, or made in the workshop."""
        return ['|', ('approved_at', '!=', False), ('ticket_version', '>', 0)]

    def action_previously_approved(self, source_order):
        self.ensure_one()
        if self.state != 'design':
            raise UserError(_("Only an order awaiting design can reuse a previous approval."))
        if not source_order.filtered_domain(self._approved_before()):
            raise UserError(_("The customer has not approved that order yet. Choose another one."))
        self.pre_approved_from_id = source_order
        self._copy_proposal_from(source_order)
        return True

    def _copy_proposal_from(self, source):
        """Copy the path and the steps of an approved source as an editable proposal. Idempotent.

        With no items yet, the source's items are copied with their steps. When POS items exist,
        the steps go onto the items with the same product that have no steps yet (spec 9.6). A sample
        made from a follow-up card has hand-typed items without a product, so those are the fallback.
        """
        self.ensure_one()
        if not self.file_path:
            self.file_path = source.file_path
        if self.item_ids:
            remaining = source.item_ids
            untyped = source.item_ids.filtered(lambda i: not i.product_id)
            for item in self.item_ids.filtered(lambda i: not i.step_ids):
                match = remaining.filtered(lambda i, product=item.product_id: i.product_id == product)[:1]
                match = match or (remaining & untyped)[:1] or untyped[:1]
                if match:
                    remaining -= match
                    if not item.file_path:
                        item.file_path = match.file_path
                    self._copy_steps(item, match)
            return
        for src_item in source.item_ids:
            item = self.env['shop.work.item'].create({
                'work_order_id': self.id,
                'sequence': src_item.sequence,
                'name': src_item.name,
                'qty': src_item.qty,
                'product_id': src_item.product_id.id,
                'file_path': src_item.file_path,
            })
            self._copy_steps(item, src_item)

    def _copy_steps(self, item, src_item):
        for src_step in src_item.step_ids:
            self.env['shop.work.step'].create({
                'item_id': item.id,
                'station_id': src_step.station_id.id,
                'route': src_step.route,
                'group': src_step.group,
                'sequence': src_step.sequence,
                'file_path': src_step.file_path,
            })

    # ----- follow-up conversion (spec 9.6) --------------------------------

    def _wo_apply_conversion(self, lead):
        """Link the order to its follow-up card, win the card, and reuse an approved sample. Idempotent."""
        self.ensure_one()
        if self.lead_id == lead:
            return
        self.lead_id = lead
        lead.action_set_won()
        lead.converted = True
        sample = lead.work_order_ids.filtered(
            lambda o: o.is_sample and o.state in ('ready', 'done') and o != self,
        )[:1]
        if sample:
            self.pre_approved_from_id = sample
            self._copy_proposal_from(sample)

    # ----- ready, pickup and delivery (spec 7.4, 9.12) --------------------

    def action_set_location(self, location):
        for order in self:
            if order.state != 'ready':
                raise UserError(_("Set the location once the order is ready."))
            order.location_id = location
        return True

    def action_contacted(self):
        self.ensure_one()
        if self.is_delivery:
            raise UserError(_("Delivery orders agree the delivery time instead."))
        if self.state != 'ready' or not self.location_id:
            raise UserError(_("Set the location before contacting the customer."))
        self.contacted_at = self._now()
        return True

    def action_picked_up(self):
        self.ensure_one()
        if self.state != 'ready' or not self.location_id:
            raise UserError(_("Set the location before marking the order as picked up."))
        self._check_paid()
        now = self._now()
        # Whatever was not taken before goes now, and the order is closed (the shop's request of 19/12/2026).
        self.item_ids.filtered(lambda i: not i.picked_up_at).write({
            'picked_up_at': now, 'picked_up_by': self.env.user.id})
        self.write({'state': 'done', 'done_at': now})
        return True

    def action_back_to_ready(self):
        """The way back from Picked Up or Delivered pressed by mistake (the check of 24/12/2026)."""
        for order in self:
            if order.state != 'done':
                raise UserError(_("Only a finished order can go back to Ready."))
            # A part taken before stays taken.
            order.item_ids.filtered(lambda i, done_at=order.done_at: i.picked_up_at == done_at).write({
                'picked_up_at': False, 'picked_up_by': False})
            order.write({'state': 'ready', 'done_at': False, 'delivered_at': False})
            order.message_post(body=_("Back to Ready: the order had not left."),
                               message_type='comment', subtype_xmlid='mail.mt_note')
        return True

    # ----- a part first, and payment before the order leaves (the shop's requests of 19/12/2026) ----------

    def _partial_items(self):
        """Finished items not handed over yet, while other items of the order are still in the workshop. Once
        the whole order is ready there are none: Picked Up hands over the rest."""
        self.ensure_one()
        if self.state != 'workshop':
            return self.env['shop.work.item']
        return self.item_ids.filtered(lambda i: i.step_ids and not i.picked_up_at
                                      and all(s.state == 'done' for s in i.step_ids))

    def action_partial_pickup(self, item_ids):
        """Hand over finished items now; the rest stays in the workshop. No payment is asked: the last pickup
        asks for it."""
        self.ensure_one()
        items = self.item_ids.filtered(lambda i: i.id in (item_ids or []))
        if not items or items - self._partial_items():
            raise UserError(_("Only finished items of an order still in the workshop can be picked up apart."))
        items.write({'picked_up_at': self._now(), 'picked_up_by': self.env.user.id})
        self.message_post(body=_("Picked up: %s", ', '.join('%s × %g' % (item.name, item.qty) for item in items)),
                          message_type='comment', subtype_xmlid='mail.mt_note')
        return True

    def _customer_owes(self):
        """What the customer must pay before the order leaves; 0 for a customer who pays on account."""
        self.ensure_one()
        partner = self.partner_id
        if partner.wo_pays_on_account or partner.commercial_partner_id.wo_pays_on_account:
            return 0.0
        return self._customer_balance()

    def _customer_balance(self):
        """What the customer owes the shop now, in the company's currency. Odoo's own figure, the one Settle Due
        shows, when that module is installed; otherwise the same sum: the open receivables of the customer and
        what was put on the customer's account in sessions still open."""
        self.ensure_one()
        partner = self.partner_id
        if not partner:
            return 0.0
        currency = self.company_id.currency_id
        if hasattr(partner, 'get_total_due'):
            owed = partner.sudo().with_company(self.company_id).get_total_due(currency.id)
        else:
            receivable = self.env['account.move.line'].sudo().search([
                ('partner_id', 'child_of', partner.commercial_partner_id.id),
                ('account_id.account_type', '=', 'asset_receivable'),
                ('parent_state', '=', 'posted'),
                ('reconciled', '=', False),
            ])
            on_account = self.env['pos.payment'].sudo().search([
                ('pos_order_id.partner_id', '=', partner.id),
                ('pos_order_id.state', '=', 'paid'),
                ('pos_order_id.session_id.state', '!=', 'closed'),
            ]).filtered(lambda p: p.payment_method_id.type == 'pay_later')
            owed = sum(receivable.mapped('amount_residual')) + sum(on_account.mapped('amount'))
        return owed if currency.compare_amounts(owed, 0) > 0 else 0.0

    def _check_paid(self):
        owed = self._customer_owes()
        if owed:
            raise UserError(_(
                "The customer still owes %s. Take the payment first: customer list, Settle due accounts.",
                formatLang(self.env, owed, currency_obj=self.company_id.currency_id),
            ))

    def action_schedule_delivery(self, delivery_datetime):
        self.ensure_one()
        if not self.is_delivery:
            raise UserError(_("This order is not a delivery."))
        if self.state != 'ready' or not self.location_id:
            raise UserError(_("Set the location before scheduling the delivery."))
        self.delivery_datetime = delivery_datetime
        return True

    def action_out_for_delivery(self):
        self.ensure_one()
        if not self.is_delivery:
            raise UserError(_("This order is not a delivery."))
        if not self.delivery_datetime:
            raise UserError(_("Schedule the delivery first."))
        self._check_paid()  # a delivery is paid before it leaves, not to the driver
        self.delivery_out_at = self._now()
        return True

    def action_delivered(self):
        self.ensure_one()
        if not self.delivery_out_at or self.delivered_at:
            raise UserError(_("The order is not out for delivery."))
        now = self._now()
        self.write({'delivered_at': now, 'state': 'done', 'done_at': now})
        return True

    def action_returned(self):
        self.ensure_one()
        if not self.delivery_out_at or self.delivered_at:
            raise UserError(_("The order is not out for delivery."))
        self.write({
            'delivery_out_at': False,
            'delivery_datetime': False,
            'delivery_return_count': self.delivery_return_count + 1,
        })
        return True
