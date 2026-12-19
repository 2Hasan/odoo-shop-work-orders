# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestPosFields(WorkOrderPosCommon):

    def test_wo_fields_are_loaded_to_pos(self):
        # pos.load.mixin returns [] for pos.order, so every field is loaded (spec 10.3).
        self.assertEqual(self.env['pos.order']._load_pos_data_fields(self.config.id), [])

    def test_wo_lead_ref_is_integer(self):
        self.assertEqual(self.env['pos.order']._fields['wo_lead_ref'].type, 'integer')

    def test_no_m2o_to_crm_or_shop_models(self):
        bad = [
            name for name, field in self.env['pos.order']._fields.items()
            if field.type in ('many2one', 'one2many', 'many2many')
            and (field.comodel_name == 'crm.lead' or (field.comodel_name or '').startswith('shop.work'))
        ]
        self.assertEqual(bad, [])

    def test_wo_name_and_count_batch(self):
        with_wo = self._sync(self._wo_order_data())
        without_wo = self._sync(self._wo_order_data(wo_requested=False))
        orders = with_wo | without_wo
        orders.invalidate_recordset(['wo_name', 'wo_count'])
        self.assertEqual(with_wo.wo_count, 1)
        self.assertRegex(with_wo.wo_name, r'^WO-\d{5}$')
        self.assertEqual(without_wo.wo_count, 0)
        self.assertFalse(without_wo.wo_name)
