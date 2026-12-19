# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import models

from ..wizard.create_work_order import ShopWorkCreateWizard


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_create_work_order(self):
        self.ensure_one()
        return ShopWorkCreateWizard._open_for('sale_order_id', self)


class AccountMove(models.Model):
    _inherit = 'account.move'

    def action_create_work_order(self):
        self.ensure_one()
        return ShopWorkCreateWizard._open_for('invoice_id', self)
