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

    def _wo_balances(self, company):
        """{customer id: what they owe the shop now}, in the currency of the company; 0 when it is nothing, or when the
        shop owes them. Odoo's own figure, the one Settle Due shows, when that module is installed; otherwise the same
        sum: the open receivables, and what was put on the account in sessions that are still open.

        All customers in one go: Odoo's own function takes one at a time, and every till reads the list of the orders
        every 20 seconds."""
        partners = self.sudo().with_company(company)
        owed = dict.fromkeys(partners.ids, 0.0)
        if hasattr(partners, 'get_total_due'):
            # Odoo keeps this amount for the whole request, also after a payment.
            (partners.parent_id | partners).invalidate_recordset(['total_due'])
            for partner in partners:
                owed[partner.id] = (partner.parent_id or partner).total_due
        else:
            books = dict.fromkeys(partners.commercial_partner_id, 0.0)
            for partner, amount in self.env['account.move.line'].sudo()._read_group([
                ('partner_id.commercial_partner_id', 'in', partners.commercial_partner_id.ids),
                ('account_id.account_type', '=', 'asset_receivable'),
                ('parent_state', '=', 'posted'),
                ('reconciled', '=', False),
                ('company_id', 'child_of', company.id),
            ], ['partner_id'], ['amount_residual:sum']):
                books[partner.commercial_partner_id] += amount
            for partner in partners:
                owed[partner.id] = books[partner.commercial_partner_id]

        today = fields.Date.context_today(self)
        for receipt, method, amount in self.env['pos.payment'].sudo()._read_group([
            ('pos_order_id', 'any', [
                ('partner_id', 'in', partners.ids),
                ('company_id', 'child_of', company.id),
                ('state', '=', 'paid'),
                ('session_id.state', '!=', 'closed'),
            ]),
        ], ['pos_order_id', 'payment_method_id'], ['amount:sum']):
            if method.type == 'pay_later':
                owed[receipt.partner_id.id] += receipt.currency_id._convert(
                    amount, company.currency_id, company, today)
        return {partner_id: amount if company.currency_id.compare_amounts(amount, 0) > 0 else 0.0
                for partner_id, amount in owed.items()}
