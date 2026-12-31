# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """The hours are not loaded again by an upgrade, so that nobody's changes are lost: Friday is closed here."""
    api.Environment(cr, SUPERUSER_ID, {})['shop.work.shop.hours']._close_on_friday()
