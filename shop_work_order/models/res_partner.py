# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # The shop's request of 19/12/2026: an order is handed over or sent out only when the customer owes nothing,
    # except for customers such as companies who pay later on their account.
    wo_pays_on_account = fields.Boolean(
        string='Pays on account',
        help="Work orders of this customer are picked up or sent for delivery even when the customer still owes "
             "the shop. Without it, the amount due is paid first (customer list, Settle due accounts).",
    )
