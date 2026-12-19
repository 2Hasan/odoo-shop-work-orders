# Part of the shop_work_order module. See work-orders-module-spec.md.
from . import models
from . import controllers
from . import wizard


def uninstall_hook(env):
    """Odoo keeps configuration parameters. A later install must not start with the old delivery product."""
    env['ir.config_parameter'].sudo().search([('key', '=like', 'shop_work_order.%')]).unlink()
