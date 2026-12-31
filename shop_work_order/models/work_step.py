# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

STEP_STATES = [
    ('waiting', 'Waiting'),
    ('ready', 'Ready'),
    ('done', 'Done'),
    ('problem', 'Problem'),
    ('paused', 'Paused'),
    ('cancel', 'Cancelled'),
]
REASON_LENGTH = 500  # letters: the station page takes no more either


class ShopWorkStep(models.Model):
    _name = 'shop.work.step'
    _description = 'Work order step'
    _order = 'route, group, sequence, id'

    item_id = fields.Many2one('shop.work.item', string='Item', required=True,
                              ondelete='cascade', index=True)
    work_order_id = fields.Many2one(related='item_id.work_order_id', store=True, index=True)
    station_id = fields.Many2one('shop.work.station', string='Station', required=True,
                                 ondelete='restrict')
    route = fields.Integer(default=1, required=True,
                           help="An item can have several routes. Each runs on its own: a step waits only for the "
                                "earlier groups of its own route.")
    group = fields.Integer(default=1, required=True,
                           help="Steps with the same group number in a route run in parallel.")
    file_path = fields.Char(string='File path',
                            help="The file of this step only. Without it the step uses the item's path, "
                                 "then the order's.")
    # A picture of the design for the workshop, beside the path (the shop's request of 19/12/2026).
    # Made smaller on upload; deleted when the order is finished (shop.work.order._drop_previews).
    preview_image = fields.Image(string='Preview', max_width=1920, max_height=1920, copy=False)
    preview_image_256 = fields.Image(string='Preview (small)', related='preview_image', max_width=256,
                                     max_height=256, store=True)
    sequence = fields.Integer(default=10)
    state = fields.Selection(STEP_STATES, default='waiting', required=True, index=True)
    ready_at = fields.Datetime(copy=False)
    done_at = fields.Datetime(copy=False)
    done_device_id = fields.Many2one('shop.work.device', string='Done on device',
                                     ondelete='set null', copy=False)
    problem_reason = fields.Text(copy=False)
    problem_at = fields.Datetime(copy=False)
    unlocked_step_ids = fields.Many2many(
        'shop.work.step', 'shop_work_step_unlock_rel', 'step_id', 'unlocked_id',
        string='Unlocked by this step', copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        cleaner = self.env['shop.work.item']
        for vals in vals_list:
            if vals.get('file_path'):
                vals['file_path'] = cleaner.clean_file_path(vals['file_path'])
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('file_path'):
            vals = dict(vals, file_path=self.env['shop.work.item'].clean_file_path(vals['file_path']))
        return super().write(vals)

    def _route_steps(self):
        """The steps of this step's own route: other routes of the item do not wait for it."""
        self.ensure_one()
        return self.item_id.step_ids.filtered(lambda s: s.route == self.route)

    def _path(self):
        """The file this step works from: its own, else the item's, else the order's."""
        self.ensure_one()
        return self.file_path or self.item_id.file_path or self.item_id.work_order_id.file_path or False

    def _preview_owner(self):
        """The record whose picture this step shows: its own, else its item's, else none."""
        self.ensure_one()
        for record in (self, self.item_id):
            if record.with_context(bin_size=True).preview_image:
                return record
        return self.browse()

    def unlink(self):
        if any(step.state == 'done' for step in self):
            raise UserError(_("A finished step cannot be deleted."))
        return super().unlink()

    # ----- actions (spec 6.1, 6.2) -----------------------------------------

    def _now(self):
        return self.env['shop.work.order']._now()

    def _lock_item(self):
        """Lock the item row before reading group state (spec 6.2), and the order for its other items."""
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM shop_work_item WHERE id = %s FOR UPDATE', (self.item_id.id,))
        self.work_order_id._lock_row()
        self.invalidate_recordset()

    def _unlock_next_group(self, now):
        """When this step's group is complete, the next open group becomes ready."""
        self.ensure_one()
        route = self._route_steps()
        if any(s.state not in ('done', 'cancel') for s in route if s.group == self.group):
            return
        open_steps = route.filtered(lambda s: s.state not in ('done', 'cancel'))
        if not open_steps:
            return
        next_group = min(open_steps.mapped('group'))
        unlocked = open_steps.filtered(lambda s: s.group == next_group and s.state != 'ready')
        if unlocked:
            unlocked.write({'state': 'ready', 'ready_at': now})
        self.unlocked_step_ids = [(6, 0, unlocked.ids)]

    def action_done(self, device=None):
        for step in self:
            step._lock_item()
            if step.state == 'done':
                continue
            if step.state != 'ready':
                raise UserError(_("This step is not ready yet."))
            now = step._now()
            step.write({
                'state': 'done',
                'done_at': now,
                'done_device_id': device.id if device else False,
            })
            step._unlock_next_group(now)
            step.work_order_id._complete_if_done(now)
        return True

    def _has_left(self):
        """The work of this step is with the customer: the whole order, or this item before the rest."""
        self.ensure_one()
        return self.work_order_id.state == 'done' or bool(self.item_id.picked_up_at)

    def action_undo(self):
        for step in self:
            step._lock_item()
            if step.state != 'done':
                raise UserError(_("Only a finished step can be undone."))
            if step._has_left():
                raise UserError(_("The customer has already taken it, so this step cannot be undone."))
            now = step._now()
            if not step.done_at or now - step.done_at > timedelta(seconds=60):
                raise UserError(_("Undo is only possible within 60 seconds."))
            if any(s.state in ('done', 'problem') for s in step.unlocked_step_ids):
                raise UserError(_("The next step has already started, so this step cannot be undone."))
            step.unlocked_step_ids.write({'state': 'waiting', 'ready_at': False})
            step.write({
                'state': 'ready',
                'done_at': False,
                'done_device_id': False,
                'unlocked_step_ids': [(5, 0, 0)],
            })
            order = step.item_id.work_order_id
            if order.state == 'ready':
                order.write({'state': 'workshop', 'ready_at': False})
        return True

    def action_problem(self, reason=''):
        """reason: one of the page's reasons, or what the worker wrote (the shop's request of 28/12/2026)."""
        if any(step.state not in ('ready', 'problem') for step in self):
            raise UserError(_("This step is not ready yet."))
        reason = reason.strip()[:REASON_LENGTH] if isinstance(reason, str) else ''
        self.write({'state': 'problem', 'problem_reason': reason, 'problem_at': self._now()})
        return True

    def action_retry(self):
        self.filtered(lambda s: s.state == 'problem').write({
            'state': 'ready', 'problem_reason': False, 'problem_at': False,
        })
        return True
