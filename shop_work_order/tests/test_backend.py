# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.shop_work_order import uninstall_hook


@tagged('post_install', '-at_install')
class TestBackend(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.manager = self.env['res.users'].create({
            'name': 'Shop manager', 'login': 'shop_manager_wo',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_manager').id])],
        })
        self.pos_user = self.env['res.users'].create({
            'name': 'Counter staff', 'login': 'counter_staff_backend',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_user').id])],
        })

    def test_views_load(self):
        """Every view of the module's models can be built without error (spec 7.10)."""
        for model in ('shop.work.order', 'shop.work.station', 'shop.work.route',
                      'shop.work.device', 'shop.work.location', 'res.config.settings'):
            views = self.env[model].get_views([(False, 'form'), (False, 'list')])
            self.assertIn('form', views['views'], model)

    def test_manager_access(self):
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id,
                                                    'pickup_datetime': datetime(2026, 12, 20, 12, 0)})
        visible = self.env['shop.work.order'].with_user(self.manager).browse(order.id)
        self.assertEqual(visible.name, order.name)

    def test_pos_user_cannot_edit_settings(self):
        station = self.env.ref('shop_work_order.station_printing')
        with self.assertRaises(AccessError):
            station.with_user(self.pos_user).write({'beep_count': 5})

    def test_urgent_is_red_while_somebody_has_to_hurry(self):
        """The shop's request of 29/12/2026: the red mark goes when the order is ready, or it would stay on for days while
        the order waits on the shelf. A delivery is hurried until it is with the customer."""
        def red(**values):
            order = self.env['shop.work.order'].create({
                'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 20, 12, 0), **values})
            marks = {bool(order.urgent_label), self.env['shop.work.pos']._card(order)['pressing']}
            self.assertEqual(len(marks), 1, 'the office and the till do not agree: %s' % values)
            return marks.pop()

        for state in ('design', 'approval', 'workshop'):
            self.assertTrue(red(state=state, urgent=True), state)
            self.assertFalse(red(state=state), state)
        self.assertFalse(red(state='ready', urgent=True))
        self.assertTrue(red(state='ready', urgent=True, is_delivery=True))
        self.assertFalse(red(state='ready', is_delivery=True))
        for state in ('done', 'cancel'):
            self.assertFalse(red(state=state, urgent=True, is_delivery=True), state)

    def test_kanban_columns_follow_the_work(self):
        """The columns are in the order of the stages, with the empty ones; finished stages only when asked for."""
        WorkOrder = self.env['shop.work.order']
        orders = WorkOrder.create([
            {'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 20, 12, 0), 'state': state}
            for state in ('workshop', 'design')
        ])
        groups = WorkOrder.web_read_group([('id', 'in', orders.ids)], ['state'], ['state'])['groups']
        self.assertEqual([group['state'] for group in groups], ['design', 'approval', 'workshop', 'ready'])

    def test_todays_list_categories(self):
        """Today's List shows late orders, overdue follow-ups, cards without a time and offline devices."""
        now = datetime(2026, 12, 20, 12, 0)
        self.env['shop.work.order'].create({
            'partner_id': self.partner.id, 'pickup_datetime': now - timedelta(hours=1), 'state': 'design',
        })
        lead = self.env['crm.lead']._wo_create(self.partner, 'Call back', now - timedelta(days=1), 'customer')
        self.env['crm.lead'].create({'name': 'Open card', 'type': 'opportunity', 'waiting_on': 'customer'})
        self.env['shop.work.device'].create({'name': 'Printing laptop', 'last_seen': None})
        lines = self.env['shop.work.todays.list']._get_lines(now)
        categories = {line['category'] for line in lines}
        self.assertIn('late_orders', categories)
        self.assertIn('overdue_followups', categories)
        self.assertIn('cards_without_time', categories)
        self.assertIn('offline_devices', categories)
        self.assertTrue(lead)

    def test_duration_stored(self):
        """Report field: hours between Ready and Done for a station."""
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id,
                                                    'pickup_datetime': datetime(2026, 12, 20, 12, 0)})
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sticker'})
        step = self.env['shop.work.step'].create({
            'item_id': item.id, 'station_id': self.env.ref('shop_work_order.station_printing').id,
            'ready_at': datetime(2026, 12, 20, 9, 0), 'done_at': datetime(2026, 12, 20, 10, 30),
        })
        self.assertAlmostEqual(step.duration_hours, 1.5)

    def test_was_late_set_when_ready_after_pickup(self):
        order = self.env['shop.work.order'].create({
            'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'ready_at': datetime(2026, 12, 20, 13, 0),
        })
        self.assertTrue(order.was_late)
        on_time = self.env['shop.work.order'].create({
            'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'ready_at': datetime(2026, 12, 20, 11, 0),
        })
        self.assertFalse(on_time.was_late)

    def test_create_from_confirmed_sale_order(self):
        """Criterion 32, sales order."""
        product = self.env['product.product'].create({'name': 'Banner', 'list_price': 50.0})
        sale = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 1})],
        })
        sale.action_confirm()
        wizard = self.env['shop.work.create.wizard'].create({
            'sale_order_id': sale.id, 'pickup_datetime': datetime(2026, 12, 21, 12, 0),
        })
        action = wizard.action_create()
        order = self.env['shop.work.order'].browse(action['res_id'])
        self.assertEqual(order.sale_order_id, sale)

    def test_create_from_customer_invoice(self):
        """Criterion 32, invoice."""
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'invoice_line_ids': [(0, 0, {'name': 'Banner', 'quantity': 1, 'price_unit': 50.0})],
        })
        wizard = self.env['shop.work.create.wizard'].create({
            'invoice_id': invoice.id, 'pickup_datetime': datetime(2026, 12, 21, 12, 0),
        })
        action = wizard.action_create()
        self.assertEqual(self.env['shop.work.order'].browse(action['res_id']).invoice_id, invoice)

    def test_items_come_from_the_sales_lines(self):
        """The workshop sees what was sold. Sections, discounts and the delivery product are not items."""
        banner, sign, delivery = self.env['product.product'].create([
            {'name': 'Banner', 'list_price': 50.0}, {'name': 'Sign', 'list_price': 20.0}, {'name': 'Delivery', 'type': 'service'}])
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.delivery_product_id', str(delivery.id))
        sale = self.env['sale.order'].create({'partner_id': self.partner.id, 'order_line': [
            (0, 0, {'display_type': 'line_section', 'name': 'Shop front'}),
            (0, 0, {'product_id': banner.id, 'product_uom_qty': 3}),
            (0, 0, {'product_id': sign.id, 'product_uom_qty': 1}),
            (0, 0, {'product_id': sign.id, 'product_uom_qty': 1, 'price_unit': -5.0, 'name': 'Discount'}),
            (0, 0, {'product_id': delivery.id, 'product_uom_qty': 1}),
        ]})
        sale.action_confirm()
        values = {'pickup_datetime': datetime(2026, 12, 21, 12, 0)}
        Wizard = self.env['shop.work.create.wizard']
        order = self.env['shop.work.order'].browse(
            Wizard.create(dict(values, sale_order_id=sale.id)).action_create()['res_id'])
        self.assertEqual([(i.name, i.qty, i.product_id) for i in order.item_ids], [('Banner', 3, banner), ('Sign', 1, sign)])
        self.assertEqual(order.item_ids.sale_line_ids, sale.order_line[1:3])
        self.assertTrue(order.is_delivery)

        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id, 'invoice_line_ids': [
                (0, 0, {'display_type': 'line_note', 'name': 'Thank you'}),
                (0, 0, {'product_id': banner.id, 'quantity': 2}),
                (0, 0, {'name': 'Hand-written line', 'quantity': 4, 'price_unit': 1.0}),
            ]})
        order = self.env['shop.work.order'].browse(
            Wizard.create(dict(values, invoice_id=invoice.id)).action_create()['res_id'])
        self.assertEqual([(i.name, i.qty) for i in order.item_ids], [('Banner', 2), ('Hand-written line', 4)])
        self.assertEqual(len(order.item_ids.invoice_line_ids), 2)
        self.assertFalse(order.is_delivery)

    def test_uninstall_removes_the_settings(self):
        """A later install must not start with the old delivery product and act on the receipts since then."""
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.delivery_product_id', '1')
        uninstall_hook(self.env)
        self.assertFalse(self.env['ir.config_parameter'].sudo().search([('key', '=like', 'shop_work_order.%')]))

    def test_only_one_per_source(self):
        product = self.env['product.product'].create({'name': 'Banner', 'list_price': 50.0})
        sale = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'order_line': [(0, 0, {'product_id': product.id, 'product_uom_qty': 1})],
        })
        sale.action_confirm()
        values = {'sale_order_id': sale.id, 'pickup_datetime': datetime(2026, 12, 21, 12, 0)}
        self.env['shop.work.create.wizard'].create(values).action_create()
        with self.assertRaises(UserError):
            self.env['shop.work.create.wizard'].create(values).action_create()

    def test_lost_reasons_report_is_not_empty(self):
        """CRM archives a lost card, so the report must read archived records (spec 7.10)."""
        lead = self.env['crm.lead']._wo_create(self.partner, 'Too expensive', datetime(2026, 12, 21, 10, 0), 'customer')
        lead.action_set_lost(lost_reason_id=self.env.ref('shop_work_order.lost_reason_price_high').id)
        action = self.env['ir.actions.act_window']._for_xml_id('shop_work_order.action_shop_work_report_lost')
        context = safe_eval(action['context'])
        found = self.env['crm.lead'].with_context(**context).search(safe_eval(action['domain']))
        self.assertIn(lead, found)

    def test_device_shows_its_link(self):
        """Spec 14: the manager copies this link to the laptop."""
        device = self.env['shop.work.device'].create({'name': 'Printing laptop'})
        self.assertTrue(device.url.startswith('http'))
        self.assertTrue(device.url.endswith('/work/station/' + device.token))
